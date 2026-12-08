#!/usr/bin/env python3
"""
Full-Universe NSE Stock Scanner — BUY/SELL signals with auto-calculated
targets and stop-losses across three horizons: Intraday, Swing, Long-term.

Standard-library Python only.  Uses Yahoo Finance v8 chart API.

Usage:
    python india_scanner_pro.py intraday
    python india_scanner_pro.py intraday --symbols RELIANCE,TCS
    python india_scanner_pro.py swing
    python india_scanner_pro.py swing --symbols RELIANCE,TCS
    python india_scanner_pro.py longterm
    python india_scanner_pro.py all
    python india_scanner_pro.py all --limit 100
    python india_scanner_pro.py all --json
    python india_scanner_pro.py all --min-score 60
    python india_scanner_pro.py all --out trader/signals.json
"""

import argparse
import json
import math
import os
import sys
import time
import urllib.error
import urllib.request

# ── Imports from sibling modules (with graceful fallback) ────────────────────

try:
    from india_market import nse_symbol, strip_suffix
except ImportError:
    def nse_symbol(sym):
        s = sym.strip().upper()
        if s.endswith(".NS") or s.endswith(".BO"):
            return s
        return s + ".NS"

    def strip_suffix(sym):
        s = sym.strip().upper()
        if s.endswith(".NS") or s.endswith(".BO"):
            return s[:-3]
        return s

try:
    from india_indicators import (
        rsi as _ext_rsi,
        ema as _ext_ema,
        sma as _ext_sma,
        atr as _ext_atr,
        supertrend as _ext_supertrend,
        macd as _ext_macd,
        bollinger_bands as _ext_bollinger_bands,
        ema_crossover as _ext_ema_crossover,
        golden_death_cross as _ext_golden_death_cross,
        volume_surge as _ext_volume_surge,
        composite_signal as _ext_composite_signal,
        fibonacci_levels as _ext_fibonacci_levels,
        vwap as _ext_vwap,
        adx as _ext_adx,
    )
    _HAS_INDICATORS = True
except ImportError:
    _HAS_INDICATORS = False

# ── Constants ────────────────────────────────────────────────────────────────

UA = "Mozilla/5.0 (compatible; day-trader-skill-india/1.0)"
YAHOO_HOSTS = (
    "https://query2.finance.yahoo.com",
    "https://query1.finance.yahoo.com",
)
PAUSE = 0.3
SPARK_MAX = 20
DEFAULT_UNIVERSE = "trader/universe.txt"

# ── Inline fallback indicator implementations ────────────────────────────────
# Used when india_indicators.py is not yet available.


def _fb_rsi(closes, period=14):
    """Wilder RSI."""
    if len(closes) < period + 1:
        return 50.0
    gains = [max(0.0, closes[i] - closes[i - 1]) for i in range(1, len(closes))]
    losses = [max(0.0, closes[i - 1] - closes[i]) for i in range(1, len(closes))]
    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period
    for i in range(period, len(gains)):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period
    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return 100.0 - 100.0 / (1.0 + rs)


def _fb_ema(closes, period):
    """Exponential moving average — returns a list the same length as closes."""
    if not closes:
        return []
    k = 2.0 / (period + 1)
    result = [closes[0]]
    for i in range(1, len(closes)):
        result.append(closes[i] * k + result[-1] * (1 - k))
    return result


def _fb_sma(closes, period):
    """Simple moving average — returns a list the same length as closes.
    First (period-1) entries are partial averages."""
    if not closes:
        return []
    result = []
    running = 0.0
    for i, v in enumerate(closes):
        running += v
        if i >= period:
            running -= closes[i - period]
            result.append(running / period)
        elif i == period - 1:
            result.append(running / period)
        else:
            result.append(running / (i + 1))
    return result


def _fb_atr(highs, lows, closes, period=14):
    """Average True Range — returns a single float (latest value)."""
    if len(closes) < 2:
        return 0.0
    trs = []
    for i in range(1, len(closes)):
        tr = max(
            highs[i] - lows[i],
            abs(highs[i] - closes[i - 1]),
            abs(lows[i] - closes[i - 1]),
        )
        trs.append(tr)
    if not trs:
        return 0.0
    if len(trs) <= period:
        return sum(trs) / len(trs)
    atr_val = sum(trs[:period]) / period
    for i in range(period, len(trs)):
        atr_val = (atr_val * (period - 1) + trs[i]) / period
    return atr_val


def _fb_supertrend(highs, lows, closes, period=10, multiplier=3):
    """Supertrend indicator.  Returns dict with 'value', 'direction', 'signal'."""
    n = len(closes)
    if n < period + 1:
        return {"value": closes[-1] if closes else 0, "direction": 0, "signal": "NEUTRAL"}

    atr_val = _fb_atr(highs, lows, closes, period)

    hl2 = (highs[-1] + lows[-1]) / 2.0
    upper = hl2 + multiplier * atr_val
    lower = hl2 - multiplier * atr_val

    direction = 1 if closes[-1] > upper else (-1 if closes[-1] < lower else 0)

    if direction == 0:
        prev_close = closes[-2] if n >= 2 else closes[-1]
        mid = (highs[-1] + lows[-1]) / 2.0
        direction = 1 if prev_close > mid else -1

    st_value = lower if direction == 1 else upper
    signal = "BUY" if direction == 1 else "SELL"

    return {"value": round(st_value, 2), "direction": direction, "signal": signal}


def _fb_macd(closes, fast=12, slow=26, signal_period=9):
    """MACD indicator."""
    if len(closes) < slow + signal_period:
        return {
            "macd_line": 0, "signal_line": 0, "histogram": 0, "signal": "NEUTRAL",
        }
    fast_ema = _fb_ema(closes, fast)
    slow_ema = _fb_ema(closes, slow)
    macd_line = [f - s for f, s in zip(fast_ema, slow_ema)]
    signal_line = _fb_ema(macd_line, signal_period)
    hist = macd_line[-1] - signal_line[-1]
    prev_hist = macd_line[-2] - signal_line[-2] if len(macd_line) >= 2 else 0

    if hist > 0 and prev_hist <= 0:
        sig = "BUY"
    elif hist < 0 and prev_hist >= 0:
        sig = "SELL"
    elif hist > 0:
        sig = "BULLISH"
    elif hist < 0:
        sig = "BEARISH"
    else:
        sig = "NEUTRAL"

    return {
        "macd_line": round(macd_line[-1], 4),
        "signal_line": round(signal_line[-1], 4),
        "histogram": round(hist, 4),
        "signal": sig,
    }


def _fb_bollinger_bands(closes, period=20, num_std=2):
    """Bollinger Bands."""
    if len(closes) < period:
        mid = closes[-1] if closes else 0
        return {
            "upper": mid, "middle": mid, "lower": mid,
            "bandwidth": 0, "squeeze": False,
        }
    window = closes[-period:]
    mid = sum(window) / period
    variance = sum((x - mid) ** 2 for x in window) / period
    std = math.sqrt(variance)
    upper = mid + num_std * std
    lower = mid - num_std * std
    bw = (upper - lower) / mid * 100 if mid else 0

    prev_window = closes[-(period + 5):-5] if len(closes) >= period + 5 else window
    prev_mid = sum(prev_window) / len(prev_window)
    prev_var = sum((x - prev_mid) ** 2 for x in prev_window) / len(prev_window)
    prev_std = math.sqrt(prev_var)
    prev_bw = (2 * num_std * prev_std) / prev_mid * 100 if prev_mid else 0

    squeeze = bw < prev_bw * 0.75

    return {
        "upper": round(upper, 2),
        "middle": round(mid, 2),
        "lower": round(lower, 2),
        "bandwidth": round(bw, 2),
        "squeeze": squeeze,
    }


def _fb_ema_crossover(closes, fast=9, slow=21):
    """EMA crossover signal."""
    fast_ema = _fb_ema(closes, fast)
    slow_ema = _fb_ema(closes, slow)
    if len(fast_ema) < 2 or len(slow_ema) < 2:
        return {"signal": "NEUTRAL", "fast_ema": 0, "slow_ema": 0}

    curr_diff = fast_ema[-1] - slow_ema[-1]
    prev_diff = fast_ema[-2] - slow_ema[-2]

    if curr_diff > 0 and prev_diff <= 0:
        sig = "BUY"
    elif curr_diff < 0 and prev_diff >= 0:
        sig = "SELL"
    elif curr_diff > 0:
        sig = "BULLISH"
    elif curr_diff < 0:
        sig = "BEARISH"
    else:
        sig = "NEUTRAL"

    return {
        "signal": sig,
        "fast_ema": round(fast_ema[-1], 2),
        "slow_ema": round(slow_ema[-1], 2),
    }


def _fb_golden_death_cross(closes):
    """Golden / Death cross (SMA 50 vs 200)."""
    sma50 = _fb_sma(closes, 50)
    sma200 = _fb_sma(closes, 200)
    if len(sma50) < 2 or len(sma200) < 2:
        return {"signal": "NEUTRAL", "sma50": 0, "sma200": 0}

    curr = sma50[-1] - sma200[-1]
    prev = sma50[-2] - sma200[-2]

    if curr > 0 and prev <= 0:
        sig = "GOLDEN_CROSS"
    elif curr < 0 and prev >= 0:
        sig = "DEATH_CROSS"
    elif curr > 0:
        sig = "BULLISH"
    elif curr < 0:
        sig = "BEARISH"
    else:
        sig = "NEUTRAL"

    return {
        "signal": sig,
        "sma50": round(sma50[-1], 2),
        "sma200": round(sma200[-1], 2),
    }


def _fb_volume_surge(volumes, threshold=2.0, lookback=20):
    """Check if latest volume is a surge above the average."""
    if not volumes or len(volumes) < 2:
        return {"is_surge": False, "ratio": 0.0}
    recent = volumes[-lookback - 1:-1] if len(volumes) > lookback else volumes[:-1]
    if not recent:
        return {"is_surge": False, "ratio": 0.0}
    avg_vol = sum(recent) / len(recent) if recent else 1
    ratio = volumes[-1] / avg_vol if avg_vol else 0
    return {"is_surge": ratio >= threshold, "ratio": round(ratio, 2)}


def _fb_fibonacci_levels(high, low):
    """Fibonacci retracement and extension levels."""
    if high is None or low is None or high == low:
        return None
    diff = high - low
    return {
        "0.0": round(high, 2),
        "0.236": round(high - 0.236 * diff, 2),
        "0.382": round(high - 0.382 * diff, 2),
        "0.5": round(high - 0.5 * diff, 2),
        "0.618": round(high - 0.618 * diff, 2),
        "0.786": round(high - 0.786 * diff, 2),
        "1.0": round(low, 2),
        "ext_up_1.272": round(low + 1.272 * diff, 2),
        "ext_up_1.618": round(low + 1.618 * diff, 2),
        "ext_down_1.272": round(high - 1.272 * diff, 2),
        "ext_down_1.618": round(high - 1.618 * diff, 2),
    }


def _fb_vwap(highs, lows, closes, volumes):
    """Volume-weighted average price — returns list of cumulative VWAP values."""
    if not closes:
        return []
    result = []
    cum_vol = 0.0
    cum_tp_vol = 0.0
    for h, l, c, v in zip(highs, lows, closes, volumes):
        tp = (h + l + c) / 3.0
        cum_tp_vol += tp * v
        cum_vol += v
        result.append(round(cum_tp_vol / cum_vol, 2) if cum_vol else c)
    return result


def _fb_adx(highs, lows, closes, period=14):
    """Average Directional Index."""
    n = len(closes)
    if n < period + 1:
        return {"adx": 0.0, "trending": False}

    plus_dm, minus_dm, tr_list = [], [], []
    for i in range(1, n):
        up_move = highs[i] - highs[i - 1]
        down_move = lows[i - 1] - lows[i]
        plus_dm.append(max(up_move, 0) if up_move > down_move else 0)
        minus_dm.append(max(down_move, 0) if down_move > up_move else 0)
        tr = max(
            highs[i] - lows[i],
            abs(highs[i] - closes[i - 1]),
            abs(lows[i] - closes[i - 1]),
        )
        tr_list.append(tr)

    smoothed_plus = sum(plus_dm[:period])
    smoothed_minus = sum(minus_dm[:period])
    smoothed_tr = sum(tr_list[:period])

    dx_list = []
    for i in range(period, len(tr_list)):
        smoothed_plus = smoothed_plus - smoothed_plus / period + plus_dm[i]
        smoothed_minus = smoothed_minus - smoothed_minus / period + minus_dm[i]
        smoothed_tr = smoothed_tr - smoothed_tr / period + tr_list[i]

        if smoothed_tr == 0:
            dx_list.append(0)
            continue
        di_plus = 100 * smoothed_plus / smoothed_tr
        di_minus = 100 * smoothed_minus / smoothed_tr
        di_sum = di_plus + di_minus
        dx = 100 * abs(di_plus - di_minus) / di_sum if di_sum else 0
        dx_list.append(dx)

    if not dx_list:
        return {"adx": 0.0, "trending": False}

    if len(dx_list) < period:
        adx_val = sum(dx_list) / len(dx_list)
    else:
        adx_val = sum(dx_list[:period]) / period
        for i in range(period, len(dx_list)):
            adx_val = (adx_val * (period - 1) + dx_list[i]) / period

    return {"adx": round(adx_val, 2), "trending": adx_val >= 25}


def _fb_composite_signal(highs, lows, closes, volumes):
    """Quick composite signal from multiple indicators."""
    bullish = 0
    bearish = 0
    total = 6

    r = _fb_rsi(closes)
    if r > 50:
        bullish += 1
    elif r < 50:
        bearish += 1

    mc = _fb_macd(closes)
    mc_sig = mc["signal"].lower().replace("_", " ")
    if mc_sig in ("buy", "bullish", "bullish cross"):
        bullish += 1
    elif mc_sig in ("sell", "bearish", "bearish cross"):
        bearish += 1

    ec = _fb_ema_crossover(closes)
    ec_sig = ec["signal"].lower().replace("_", " ")
    if ec_sig in ("buy", "bullish", "bullish cross"):
        bullish += 1
    elif ec_sig in ("sell", "bearish", "bearish cross"):
        bearish += 1

    st = _fb_supertrend(highs, lows, closes)
    st_sig = st["signal"].lower()
    if st_sig == "buy":
        bullish += 1
    elif st_sig == "sell":
        bearish += 1

    bb = _fb_bollinger_bands(closes)
    if closes[-1] > bb["middle"]:
        bullish += 1
    elif closes[-1] < bb["middle"]:
        bearish += 1

    vs = _fb_volume_surge(volumes)
    if vs["is_surge"]:
        bullish += 1

    if bullish >= 5:
        overall = "STRONG_BUY"
    elif bullish >= 3:
        overall = "BUY"
    elif bearish >= 5:
        overall = "STRONG_SELL"
    elif bearish >= 3:
        overall = "SELL"
    else:
        overall = "NEUTRAL"

    strength = round(bullish / total * 100)
    return {
        "overall": overall,
        "strength": strength,
        "bullish_count": bullish,
        "bearish_count": bearish,
        "total": total,
    }


# ── Dispatch: use external module or fallback ────────────────────────────────

if _HAS_INDICATORS:
    rsi = _ext_rsi
    ema = _ext_ema
    sma = _ext_sma
    atr = _ext_atr
    supertrend = _ext_supertrend
    macd = _ext_macd
    bollinger_bands = _ext_bollinger_bands
    ema_crossover = _ext_ema_crossover
    golden_death_cross = _ext_golden_death_cross
    volume_surge = _ext_volume_surge
    composite_signal = _ext_composite_signal
    fibonacci_levels = _ext_fibonacci_levels
    vwap_indicator = _ext_vwap
    adx = _ext_adx
else:
    rsi = _fb_rsi
    ema = _fb_ema
    sma = _fb_sma
    atr = _fb_atr
    supertrend = _fb_supertrend
    macd = _fb_macd
    bollinger_bands = _fb_bollinger_bands
    ema_crossover = _fb_ema_crossover
    golden_death_cross = _fb_golden_death_cross
    volume_surge = _fb_volume_surge
    composite_signal = _fb_composite_signal
    fibonacci_levels = _fb_fibonacci_levels
    vwap_indicator = _fb_vwap
    adx = _fb_adx


# ── Yahoo Finance data fetching ──────────────────────────────────────────────

def fetch_chart(symbol, interval="1d", rng="3mo"):
    """Fetch v8 chart JSON.  Tries query2 first, falls back to query1."""
    for host in YAHOO_HOSTS:
        url = (
            "%s/v8/finance/chart/%s?range=%s&interval=%s&includePrePost=false"
            % (host, symbol, rng, interval)
        )
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.loads(r.read())
        except Exception:
            continue
    return None


def fetch_spark(symbols, rng="3mo"):
    """Batch-fetch spark data for up to SPARK_MAX symbols at once."""
    syms = ",".join(symbols[:SPARK_MAX])
    for host in YAHOO_HOSTS:
        url = (
            "%s/v7/finance/spark?symbols=%s&range=%s&interval=1d&includePrePost=false"
            % (host, syms, rng)
        )
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.loads(r.read())
        except Exception:
            continue
    return None


def extract_ohlcv(chart_json):
    """Extract (timestamps, opens, highs, lows, closes, volumes) from chart JSON.

    Drops bars where close is None.  Returns None on failure.
    """
    if not chart_json or "chart" not in chart_json:
        return None
    results = chart_json["chart"].get("result")
    if not results:
        return None
    result = results[0]
    ts = result.get("timestamp")
    if not ts:
        return None
    q = result["indicators"]["quote"][0]
    opens = q.get("open", [])
    highs = q.get("high", [])
    lows = q.get("low", [])
    closes = q.get("close", [])
    volumes = q.get("volume", [])

    length = len(ts)

    def _pad(lst):
        return lst + [None] * (length - len(lst)) if len(lst) < length else lst

    opens, highs, lows, closes, volumes = (
        _pad(opens), _pad(highs), _pad(lows), _pad(closes), _pad(volumes),
    )

    out_ts, out_o, out_h, out_l, out_c, out_v = [], [], [], [], [], []
    for i in range(length):
        if closes[i] is not None:
            out_ts.append(ts[i])
            out_o.append(opens[i] if opens[i] is not None else closes[i])
            out_h.append(highs[i] if highs[i] is not None else closes[i])
            out_l.append(lows[i] if lows[i] is not None else closes[i])
            out_c.append(closes[i])
            out_v.append(volumes[i] if volumes[i] is not None else 0)
    if not out_c:
        return None

    meta = result.get("meta", {})
    return {
        "timestamps": out_ts,
        "opens": out_o,
        "highs": out_h,
        "lows": out_l,
        "closes": out_c,
        "volumes": out_v,
        "price": meta.get("regularMarketPrice"),
        "volume": meta.get("regularMarketVolume", 0),
        "name": meta.get("longName") or meta.get("shortName") or "",
        "currency": meta.get("currency", "INR"),
    }


# ── Swing-high / swing-low helpers ──────────────────────────────────────────

def find_swing_high(highs, window=5):
    """Most recent swing high: the highest high in the last window*3 bars
    that is higher than its immediate neighbors."""
    if not highs or len(highs) < 3:
        return highs[-1] if highs else 0
    search_len = min(len(highs), window * 3)
    segment = highs[-search_len:]
    best = segment[-1]
    for i in range(1, len(segment) - 1):
        if segment[i] >= segment[i - 1] and segment[i] >= segment[i + 1]:
            if segment[i] > best:
                best = segment[i]
    return best


def find_swing_low(lows, window=5):
    """Most recent swing low: the lowest low in the last window*3 bars
    that is lower than its immediate neighbors."""
    if not lows or len(lows) < 3:
        return lows[-1] if lows else 0
    search_len = min(len(lows), window * 3)
    segment = lows[-search_len:]
    best = segment[-1]
    for i in range(1, len(segment) - 1):
        if segment[i] <= segment[i - 1] and segment[i] <= segment[i + 1]:
            if segment[i] < best:
                best = segment[i]
    return best


def _round_number_above(price):
    """Next round number above price (nearest 50 for sub-500, nearest 100 for 500+)."""
    if price < 100:
        step = 10
    elif price < 500:
        step = 50
    elif price < 2000:
        step = 100
    else:
        step = 500
    return math.ceil(price / step) * step


MIN_RR_RATIO = 1.0  # Minimum acceptable Risk:Reward (1:1)


def _risk_reward_str(risk, reward):
    """Format risk:reward ratio as a string like '1:2.3'."""
    if risk <= 0:
        return "n/a"
    ratio = reward / risk
    return "1:%.1f" % ratio


def _enforce_min_rr(entry, sl, t1, t2, t3, is_buy, min_rr=MIN_RR_RATIO):
    """Enforce minimum Risk:Reward ratio on targets.

    If T1 gives less than min_rr, push T1 out to at least 1x risk,
    T2 to 2x risk, T3 to 3x risk.
    Returns (t1, t2, t3, was_adjusted).
    """
    risk = abs(entry - sl)
    if risk <= 0:
        return t1, t2, t3, False

    min_reward = risk * min_rr
    adjusted = False

    if is_buy:
        if (t1 - entry) < min_reward:
            t1 = round(entry + risk * 1.0, 2)
            adjusted = True
        if t2 <= t1:
            t2 = round(entry + risk * 2.0, 2)
            adjusted = True
        if t3 <= t2:
            t3 = round(entry + risk * 3.0, 2)
            adjusted = True
    else:
        if (entry - t1) < min_reward:
            t1 = round(entry - risk * 1.0, 2)
            adjusted = True
        if t2 >= t1:
            t2 = round(entry - risk * 2.0, 2)
            adjusted = True
        if t3 >= t2:
            t3 = round(entry - risk * 3.0, 2)
            adjusted = True

    return t1, t2, t3, adjusted


# ── Sector mapping (best effort from symbol) ────────────────────────────────

_SECTOR_MAP = {
    "RELIANCE": "NIFTY Energy", "ONGC": "NIFTY Energy", "BPCL": "NIFTY Energy",
    "HINDPETRO": "NIFTY Energy", "IOC": "NIFTY Energy", "PETRONET": "NIFTY Energy",
    "IGL": "NIFTY Energy", "MGL": "NIFTY Energy", "GAIL": "NIFTY Energy",
    "HDFCBANK": "NIFTY Bank", "ICICIBANK": "NIFTY Bank", "KOTAKBANK": "NIFTY Bank",
    "AXISBANK": "NIFTY Bank", "SBIN": "NIFTY Bank", "INDUSINDBK": "NIFTY Bank",
    "BANKBARODA": "NIFTY Bank", "PNB": "NIFTY Bank", "CANBK": "NIFTY Bank",
    "TCS": "NIFTY IT", "INFY": "NIFTY IT", "HCLTECH": "NIFTY IT",
    "WIPRO": "NIFTY IT", "TECHM": "NIFTY IT", "LTIM": "NIFTY IT",
    "MPHASIS": "NIFTY IT", "COFORGE": "NIFTY IT", "PERSISTENT": "NIFTY IT",
    "SUNPHARMA": "NIFTY Pharma", "DRREDDY": "NIFTY Pharma", "CIPLA": "NIFTY Pharma",
    "DIVISLAB": "NIFTY Pharma", "LUPIN": "NIFTY Pharma", "BIOCON": "NIFTY Pharma",
    "TATASTEEL": "NIFTY Metal", "JSWSTEEL": "NIFTY Metal", "HINDALCO": "NIFTY Metal",
    "COALINDIA": "NIFTY Metal", "VEDL": "NIFTY Metal", "SAIL": "NIFTY Metal",
    "TATAMOTORS": "NIFTY Auto", "M&M": "NIFTY Auto", "MARUTI": "NIFTY Auto",
    "BAJAJ-AUTO": "NIFTY Auto", "EICHERMOT": "NIFTY Auto", "HEROMOTOCO": "NIFTY Auto",
    "BAJFINANCE": "NIFTY Financial", "BAJAJFINSV": "NIFTY Financial",
    "HDFCLIFE": "NIFTY Financial", "SBILIFE": "NIFTY Financial",
    "ASIANPAINT": "NIFTY FMCG", "HINDUNILVR": "NIFTY FMCG", "ITC": "NIFTY FMCG",
    "NESTLEIND": "NIFTY FMCG", "BRITANNIA": "NIFTY FMCG", "DABUR": "NIFTY FMCG",
    "TATACONSUM": "NIFTY FMCG", "COLPAL": "NIFTY FMCG", "MARICO": "NIFTY FMCG",
    "LT": "NIFTY Infra", "ADANIPORTS": "NIFTY Infra", "ULTRACEMCO": "NIFTY Infra",
    "GRASIM": "NIFTY Infra", "NTPC": "NIFTY Power", "POWERGRID": "NIFTY Power",
    "TATAPOWER": "NIFTY Power", "NHPC": "NIFTY Power", "BEL": "NIFTY Defence",
    "HAL": "NIFTY Defence", "TITAN": "NIFTY Consumer", "TRENT": "NIFTY Consumer",
    "DMART": "NIFTY Consumer", "APOLLOHOSP": "NIFTY Healthcare",
    "MAXHEALTH": "NIFTY Healthcare", "FORTIS": "NIFTY Healthcare",
    "DLF": "NIFTY Realty", "GODREJPROP": "NIFTY Realty",
}


def _get_sector(sym):
    return _SECTOR_MAP.get(sym.upper(), "")


# ── Universe loader ──────────────────────────────────────────────────────────

def load_universe(path=DEFAULT_UNIVERSE):
    """Load trader/universe.txt -> list of (SYMBOL, name) tuples."""
    if not os.path.isfile(path):
        return []
    result = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            parts = line.split("|", 1)
            sym = parts[0].strip()
            name = parts[1].strip() if len(parts) > 1 else ""
            if sym:
                result.append((sym, name))
    return result


def _name_map(universe):
    """Build {SYMBOL: name} dict from universe list."""
    return {sym.upper(): name for sym, name in universe}


# ── Quick spark-based pre-filter ─────────────────────────────────────────────

def quick_filter(yahoo_symbols, min_price=10, min_volume=100000, rng="3mo"):
    """Use Yahoo spark API to filter symbols by price and volume.

    Returns set of yahoo symbols that pass the filter, plus a dict of
    {yahoo_sym: {'price': ..., 'volume': ...}} for those that pass.
    """
    passed = {}
    batches = [yahoo_symbols[i:i + SPARK_MAX]
               for i in range(0, len(yahoo_symbols), SPARK_MAX)]

    for batch in batches:
        resp = fetch_spark(batch, rng=rng)
        time.sleep(PAUSE)
        if not resp:
            continue
        spark = resp.get("spark", {})
        for item in spark.get("result", []):
            sym = item.get("symbol", "")
            r = (item.get("response") or [None])[0]
            if not r:
                continue
            meta = r.get("meta", {})
            price = meta.get("regularMarketPrice")
            vol = meta.get("regularMarketVolume", 0)
            if price is None:
                continue
            if price >= min_price and vol >= min_volume:
                passed[sym] = {"price": price, "volume": vol}

    return passed


# ═════════════════════════════════════════════════════════════════════════════
# SCANNER 1: INTRADAY  (5-min bars, range=1d)
# ═════════════════════════════════════════════════════════════════════════════

def scan_intraday(symbols, min_price=10, min_volume=100000):
    """Intraday scanner using 5-min bars.

    BUY:  Price > VWAP + Supertrend UP + RSI > 50 + Volume surge
    SELL: Price < VWAP + Supertrend DOWN + RSI < 50

    Returns list of result dicts sorted by score descending.
    """
    results = []
    names = _name_map(symbols) if isinstance(symbols[0], tuple) else {}
    sym_list = [s[0] if isinstance(s, tuple) else s for s in symbols]

    for raw_sym in sym_list:
        yahoo_sym = nse_symbol(raw_sym)
        display_sym = strip_suffix(yahoo_sym)
        try:
            chart = fetch_chart(yahoo_sym, interval="5m", rng="1d")
            time.sleep(PAUSE)
        except Exception:
            continue

        data = extract_ohlcv(chart)
        if not data or len(data["closes"]) < 10:
            continue

        price = data["price"] or data["closes"][-1]
        vol = data["volume"] or (data["volumes"][-1] if data["volumes"] else 0)

        if price < min_price or vol < min_volume:
            continue

        h, l, c, v = data["highs"], data["lows"], data["closes"], data["volumes"]

        vwap_vals = vwap_indicator(h, l, c, v)
        vwap_now = vwap_vals[-1] if vwap_vals else price
        st = supertrend(h, l, c)
        rsi_val = rsi(c)
        vs = volume_surge(v)
        atr_val = atr(h, l, c, period=14)
        comp = composite_signal(h, l, c, v)

        reasons = []
        score = 50
        signal = "NEUTRAL"

        above_vwap = price > vwap_now
        st_up = st["direction"] in (1, "up")
        rsi_above = rsi_val > 50
        rsi_below = rsi_val < 50
        has_surge = vs["is_surge"]

        # BUY conditions
        buy_count = sum([above_vwap, st_up, rsi_above, has_surge])
        sell_count = sum([not above_vwap, not st_up, rsi_below])

        if buy_count >= 3:
            signal = "STRONG_BUY" if buy_count == 4 else "BUY"
            score = 60 + buy_count * 10
            if above_vwap:
                reasons.append("Price above VWAP (Rs.%.2f)" % vwap_now)
            if st_up:
                reasons.append("Supertrend bullish (Rs.%.2f)" % st["value"])
            if rsi_above:
                reasons.append("RSI %.1f (above 50)" % rsi_val)
            if has_surge:
                reasons.append("Volume surge %.1fx average" % vs["ratio"])
        elif sell_count >= 3:
            signal = "STRONG_SELL" if sell_count == 3 and rsi_val < 30 else "SELL"
            score = max(10, 40 - sell_count * 10)
            if not above_vwap:
                reasons.append("Price below VWAP (Rs.%.2f)" % vwap_now)
            if not st_up:
                reasons.append("Supertrend bearish (Rs.%.2f)" % st["value"])
            if rsi_below:
                reasons.append("RSI %.1f (below 50)" % rsi_val)
        else:
            continue

        entry = round(price, 2)

        is_buy = signal in ("BUY", "STRONG_BUY")
        if is_buy:
            sl_candidates = [st["value"], vwap_now]
            sl = round(max(v for v in sl_candidates if v < entry) if any(v < entry for v in sl_candidates) else entry - atr_val, 2)
            t1 = round(entry + 1 * atr_val, 2)
            t2 = round(entry + 2 * atr_val, 2)
            t3 = round(entry + 3 * atr_val, 2)
        else:
            sl_candidates = [st["value"], vwap_now]
            sl = round(min(v for v in sl_candidates if v > entry) if any(v > entry for v in sl_candidates) else entry + atr_val, 2)
            t1 = round(entry - 1 * atr_val, 2)
            t2 = round(entry - 2 * atr_val, 2)
            t3 = round(entry - 3 * atr_val, 2)

        # Enforce minimum 1:1 Risk:Reward
        t1, t2, t3, rr_adj = _enforce_min_rr(entry, sl, t1, t2, t3, is_buy)

        risk = abs(entry - sl)
        reward = abs(t1 - entry)
        rr_ratio = reward / risk if risk > 0 else 0
        # Skip signals that still don't meet minimum R:R
        if rr_ratio < MIN_RR_RATIO:
            continue
        risk_pct = round(risk / entry * 100, 2) if entry else 0
        if rr_adj:
            reasons.append("Targets adjusted to meet min 1:1 R:R")

        setup_parts = []
        if above_vwap:
            setup_parts.append("VWAP")
        if st_up:
            setup_parts.append("Supertrend")
        if has_surge:
            setup_parts.append("Vol Surge")
        setup_name = " + ".join(setup_parts) or "Intraday"

        results.append({
            "symbol": display_sym,
            "name": names.get(display_sym, data.get("name", "")),
            "horizon": "intraday",
            "signal": signal,
            "score": min(score, 100),
            "setup": setup_name,
            "entry": entry,
            "sl": sl,
            "target1": t1,
            "target2": t2,
            "target3": t3,
            "risk": round(risk, 2),
            "reward": round(reward, 2),
            "risk_reward": _risk_reward_str(risk, reward),
            "risk_pct": risk_pct,
            "price": round(price, 2),
            "rsi": round(rsi_val, 1),
            "volume_ratio": vs["ratio"],
            "sector": _get_sector(display_sym),
            "reasons": reasons,
        })

    results.sort(key=lambda r: r["score"], reverse=True)
    return results


# ═════════════════════════════════════════════════════════════════════════════
# SCANNER 2: SWING  (daily bars, range=1y, 2-15 day hold)
# Backtest-proven pullback-in-trend strategy (65.9% WR, PF 2.01)
# ═════════════════════════════════════════════════════════════════════════════

def _quality_score(trend_str, pullback, green, macd_ok, rsi_ok, vol_ok,
                   rsi_val, vol_ratio, risk_pct):
    """Compute a 0-100 quality score for ranking signals.

    Higher = more selective, more likely to be profitable.
    """
    pts = 0
    # Trend structure (0-30)
    if trend_str == "strong":
        pts += 30
    elif trend_str == "moderate":
        pts += 20
    elif trend_str == "weak":
        pts += 10

    # Pullback quality (0-20) — closer to EMA 21 = better entry
    if pullback == "tight":
        pts += 20
    elif pullback == "ok":
        pts += 10

    # Confirmation factors (0-40)
    if green:
        pts += 10
    if macd_ok:
        pts += 10
    if rsi_ok:
        pts += 10
    if vol_ok:
        pts += 10

    # Bonuses / Penalties (0-10)
    if 50 <= rsi_val <= 60:
        pts += 5  # Sweet spot RSI
    if vol_ratio >= 1.5:
        pts += 5  # Strong volume confirmation
    if risk_pct > 5:
        pts -= 10  # Too much risk per share

    return max(0, min(100, pts))


def scan_swing(symbols, min_price=10, min_volume=100000):
    """Swing scanner — Backtest-proven pullback-in-trend strategy.

    BUY setup (all required):
      1. UPTREND: Price > SMA 50 (and ideally SMA 50 > SMA 200)
      2. PULLBACK: Price near EMA 21 (within 1.5x ATR) — buying the dip
      3. BOUNCE: Current close > previous close (recovery candle)
      4. MACD: Histogram positive or turning up
      5. RSI: 40-65 (pulled back, not overbought)
      6. VOLUME: At least 80% of average

    SELL setup: mirror in downtrend.

    Stop: Below swing low (or 2.5x ATR max).
    Targets: 1.5x risk (T1), 2.5x risk (T2), 3.5x risk (T3).

    Quality score 0-100 ranks signals — only the best setups shown.
    Backtest: 65.9% win rate, 2.01 profit factor, +32.6% on Rs.1L.
    """
    results = []
    names = _name_map(symbols) if isinstance(symbols[0], tuple) else {}
    sym_list = [s[0] if isinstance(s, tuple) else s for s in symbols]

    for raw_sym in sym_list:
        yahoo_sym = nse_symbol(raw_sym)
        display_sym = strip_suffix(yahoo_sym)
        try:
            chart = fetch_chart(yahoo_sym, interval="1d", rng="1y")
            time.sleep(PAUSE)
        except Exception:
            continue

        data = extract_ohlcv(chart)
        if not data or len(data["closes"]) < 210:
            continue

        price = data["price"] or data["closes"][-1]
        vol = data["volume"] or (data["volumes"][-1] if data["volumes"] else 0)
        if price < min_price or vol < min_volume:
            continue

        h, l, c, v = data["highs"], data["lows"], data["closes"], data["volumes"]
        entry = round(price, 2)
        prev_close = c[-2]

        # ── Indicators ──
        atr_val = atr(h, l, c, period=14)
        if not isinstance(atr_val, (int, float)) or atr_val <= 0:
            continue

        sma50_list = sma(c, 50)
        sma200_list = sma(c, 200)
        ema21_list = ema(c, 21)
        ema9_list = ema(c, 9)

        sma50_val = sma50_list[-1] if sma50_list and sma50_list[-1] else None
        sma200_val = sma200_list[-1] if sma200_list and sma200_list[-1] else None
        ema21_val = ema21_list[-1] if ema21_list else None
        ema9_val = ema9_list[-1] if ema9_list else None

        if not all([sma50_val, sma200_val, ema21_val, ema9_val]):
            continue

        sma50_5ago = sma50_list[-5] if len(sma50_list) >= 5 and sma50_list[-5] else sma50_val

        mc = macd(c)
        mc_hist = mc.get("histogram", 0) or 0
        mc_rising = mc.get("histogram_rising", False)
        rsi_val = rsi(c)
        vs = volume_surge(v)
        bb = bollinger_bands(c)

        green_candle = entry > prev_close
        red_candle = entry < prev_close

        # ── Trend classification ──
        strong_uptrend = entry > sma50_val and sma50_val > sma200_val and sma50_val > sma50_5ago
        moderate_uptrend = entry > sma50_val and (sma50_val > sma200_val or sma50_val > sma50_5ago)
        weak_uptrend = entry > sma50_val

        strong_downtrend = entry < sma50_val and sma50_val < sma200_val and sma50_val < sma50_5ago
        moderate_downtrend = entry < sma50_val and (sma50_val < sma200_val or sma50_val < sma50_5ago)
        weak_downtrend = entry < sma50_val

        # ── Pullback check ──
        dist_to_ema21 = abs(entry - ema21_val)
        tight_pullback = dist_to_ema21 < 0.8 * atr_val
        ok_pullback = dist_to_ema21 < 1.5 * atr_val

        # ── BUY: Pullback in uptrend ──
        if (strong_uptrend or moderate_uptrend) and ok_pullback and entry >= ema21_val * 0.98:
            macd_ok = mc_hist > 0 or mc_rising
            rsi_ok = 40 <= rsi_val <= 65
            vol_ok = vs["ratio"] >= 0.8

            buy_checks = [green_candle, macd_ok, rsi_ok, vol_ok]
            hits = sum(buy_checks)

            if hits < 3:
                continue

            trend_str = "strong" if strong_uptrend else "moderate"
            pb_str = "tight" if tight_pullback else "ok"
            risk_pct_est = 2.5 * atr_val / entry * 100

            q_score = _quality_score(trend_str, pb_str, green_candle, macd_ok,
                                     rsi_ok, vol_ok, rsi_val, vs["ratio"], risk_pct_est)

            signal = "STRONG_BUY" if hits == 4 and trend_str == "strong" else "BUY"

            # Stop: below swing low or 2.5x ATR
            swing_lo = find_swing_low(l)
            sl = round(max(swing_lo - 0.5 * atr_val, entry - 2.5 * atr_val), 2)
            if sl >= entry:
                sl = round(entry - 2.0 * atr_val, 2)

            risk = abs(entry - sl)
            t1 = round(entry + risk * 1.5, 2)
            t2 = round(entry + risk * 2.5, 2)
            t3 = round(entry + risk * 3.5, 2)

            reasons = []
            if strong_uptrend:
                reasons.append("Strong uptrend (Price > SMA 50 > SMA 200, SMA 50 rising)")
            else:
                reasons.append("Uptrend (Price > SMA 50)")
            if tight_pullback:
                reasons.append("Tight pullback to EMA 21 (%.1fx ATR)" % (dist_to_ema21 / atr_val))
            else:
                reasons.append("Pullback near EMA 21 (%.1fx ATR)" % (dist_to_ema21 / atr_val))
            if green_candle:
                reasons.append("Green recovery candle (bounce starting)")
            if macd_ok:
                reasons.append("MACD histogram %s" % ("positive" if mc_hist > 0 else "turning up"))
            if rsi_ok:
                reasons.append("RSI %.1f (pullback zone 40-65)" % rsi_val)
            if vol_ok:
                reasons.append("Volume %.1fx average" % vs["ratio"])
            if bb["squeeze"]:
                reasons.append("Bollinger squeeze — breakout imminent")

            setup_parts = []
            setup_parts.append("Pullback-in-Uptrend")
            if bb["squeeze"]:
                setup_parts.append("BB Squeeze")
            if vs["is_surge"]:
                setup_parts.append("Vol Surge")
            setup_name = " + ".join(setup_parts)

            results.append({
                "symbol": display_sym,
                "name": names.get(display_sym, data.get("name", "")),
                "horizon": "swing",
                "signal": signal,
                "score": q_score,
                "setup": setup_name,
                "entry": entry,
                "sl": sl,
                "target1": t1,
                "target2": t2,
                "target3": t3,
                "risk": round(risk, 2),
                "reward": round(t1 - entry, 2),
                "risk_reward": _risk_reward_str(risk, t1 - entry),
                "risk_pct": round(risk / entry * 100, 2),
                "price": round(price, 2),
                "rsi": round(rsi_val, 1),
                "volume_ratio": vs["ratio"],
                "sector": _get_sector(display_sym),
                "reasons": reasons,
                "trend": trend_str,
                "pullback": pb_str,
                "top_pick": False,
            })

        # ── SELL: Pullback in downtrend ──
        elif (strong_downtrend or moderate_downtrend) and ok_pullback and entry <= ema21_val * 1.02:
            macd_ok = mc_hist < 0 or (not mc_rising and mc_hist < 0)
            rsi_ok = rsi_val < 50
            vol_ok = vs["ratio"] >= 0.8

            sell_checks = [red_candle, macd_ok, rsi_ok, vol_ok]
            hits = sum(sell_checks)

            if hits < 3:
                continue

            trend_str = "strong" if strong_downtrend else "moderate"
            pb_str = "tight" if tight_pullback else "ok"
            risk_pct_est = 2.5 * atr_val / entry * 100

            q_score = _quality_score(trend_str, pb_str, red_candle, macd_ok,
                                     rsi_ok, vol_ok, rsi_val, vs["ratio"], risk_pct_est)

            signal = "STRONG_SELL" if hits == 4 and trend_str == "strong" else "SELL"

            swing_hi = find_swing_high(h)
            sl = round(min(swing_hi + 0.5 * atr_val, entry + 2.5 * atr_val), 2)
            if sl <= entry:
                sl = round(entry + 2.0 * atr_val, 2)

            risk = abs(entry - sl)
            t1 = round(entry - risk * 1.5, 2)
            t2 = round(entry - risk * 2.5, 2)
            t3 = round(entry - risk * 3.5, 2)

            reasons = []
            if strong_downtrend:
                reasons.append("Strong downtrend (Price < SMA 50 < SMA 200, SMA 50 falling)")
            else:
                reasons.append("Downtrend (Price < SMA 50)")
            if tight_pullback:
                reasons.append("Tight pullback to EMA 21 (%.1fx ATR)" % (dist_to_ema21 / atr_val))
            else:
                reasons.append("Pullback near EMA 21 (%.1fx ATR)" % (dist_to_ema21 / atr_val))
            if red_candle:
                reasons.append("Red rejection candle (selling resumed)")
            if macd_ok:
                reasons.append("MACD histogram negative")
            if rsi_ok:
                reasons.append("RSI %.1f (below 50, bearish)" % rsi_val)
            if vol_ok:
                reasons.append("Volume %.1fx average" % vs["ratio"])

            setup_name = "Pullback-in-Downtrend"
            if vs["is_surge"]:
                setup_name += " + Vol Surge"

            results.append({
                "symbol": display_sym,
                "name": names.get(display_sym, data.get("name", "")),
                "horizon": "swing",
                "signal": signal,
                "score": q_score,
                "setup": setup_name,
                "entry": entry,
                "sl": sl,
                "target1": t1,
                "target2": t2,
                "target3": t3,
                "risk": round(risk, 2),
                "reward": round(entry - t1, 2),
                "risk_reward": _risk_reward_str(risk, entry - t1),
                "risk_pct": round(risk / entry * 100, 2),
                "price": round(price, 2),
                "rsi": round(rsi_val, 1),
                "volume_ratio": vs["ratio"],
                "sector": _get_sector(display_sym),
                "reasons": reasons,
                "trend": trend_str,
                "pullback": pb_str,
                "top_pick": False,
            })

    # Sort by quality score (highest first)
    results.sort(key=lambda r: r["score"], reverse=True)

    # Mark top pick
    if results:
        results[0]["top_pick"] = True
        results[0]["reasons"].insert(0, "TOP PICK — Highest quality score across all scanned stocks")

    return results


# ═════════════════════════════════════════════════════════════════════════════
# SCANNER 3: LONG-TERM  (daily bars, range=1y)
# ═════════════════════════════════════════════════════════════════════════════

def scan_longterm(symbols, min_price=10, min_volume=100000):
    """Long-term scanner using daily bars (1-year history).

    BUY:  Golden cross + ADX > 25 + Price > 200 SMA + RSI 50-70
    SELL: Death cross + ADX > 25 + Price < 200 SMA

    Returns list of result dicts sorted by score descending.
    """
    results = []
    names = _name_map(symbols) if isinstance(symbols[0], tuple) else {}
    sym_list = [s[0] if isinstance(s, tuple) else s for s in symbols]

    for raw_sym in sym_list:
        yahoo_sym = nse_symbol(raw_sym)
        display_sym = strip_suffix(yahoo_sym)
        try:
            chart = fetch_chart(yahoo_sym, interval="1d", rng="1y")
            time.sleep(PAUSE)
        except Exception:
            continue

        data = extract_ohlcv(chart)
        if not data or len(data["closes"]) < 200:
            continue

        price = data["price"] or data["closes"][-1]
        vol = data["volume"] or (data["volumes"][-1] if data["volumes"] else 0)

        if price < min_price or vol < min_volume:
            continue

        h, l, c, v = data["highs"], data["lows"], data["closes"], data["volumes"]

        gc = golden_death_cross(c)
        if gc is None:
            gc = {"signal": "none", "sma50": 0, "sma200": 0, "bars_since_cross": 0}
        adx_data = adx(h, l, c)
        rsi_val = rsi(c)
        sma200_list = sma(c, 200)
        sma50_list = sma(c, 50)
        vs = volume_surge(v)
        atr_val = atr(h, l, c, period=14)

        sma200_val = sma200_list[-1] if sma200_list else 0
        sma50_val = sma50_list[-1] if sma50_list else 0

        high_52w = max(h)
        low_52w = min(l)
        near_52w_high = price >= high_52w * 0.95

        reasons = []
        score = 50
        signal = "NEUTRAL"

        gc_bull = gc["signal"].lower().replace("_", " ") in ("golden cross", "golden_cross", "bullish", "bullish cross", "bullish_cross")
        gc_bear = gc["signal"].lower().replace("_", " ") in ("death cross", "death_cross", "bearish", "bearish cross", "bearish_cross")
        adx_trending = adx_data["trending"]
        above_200 = price > sma200_val if sma200_val else False
        below_200 = price < sma200_val if sma200_val else False
        rsi_buy_zone = 50 <= rsi_val <= 70

        # BUY conditions
        buy_hits = sum([gc_bull, adx_trending, above_200, rsi_buy_zone])
        sell_hits = sum([gc_bear, adx_trending, below_200])

        if buy_hits >= 2:
            signal = "STRONG_BUY" if buy_hits >= 4 else "BUY"
            score = 50 + buy_hits * 10
            gc_sig = gc["signal"].lower().replace("_", " ")
            if "cross" in gc_sig:
                reasons.append("Golden cross (SMA 50 crossed above SMA 200)")
                score += 5
            elif gc_bull:
                reasons.append("SMA 50 above SMA 200 (bullish structure)")
            if adx_trending:
                reasons.append("ADX %.1f (strong trend)" % adx_data["adx"])
            if above_200:
                reasons.append("Price above 200 SMA (Rs.%.2f)" % sma200_val)
            if rsi_buy_zone:
                reasons.append("RSI %.1f in buy zone (50-70)" % rsi_val)
            if near_52w_high:
                reasons.append("Within 5%% of 52-week high (Rs.%.2f)" % high_52w)
        elif sell_hits >= 2:
            signal = "STRONG_SELL" if sell_hits == 3 else "SELL"
            score = max(10, 40 - sell_hits * 10)
            gc_sig = gc["signal"].lower().replace("_", " ")
            if "cross" in gc_sig:
                reasons.append("Death cross (SMA 50 crossed below SMA 200)")
            elif gc_bear:
                reasons.append("SMA 50 below SMA 200 (bearish structure)")
            if adx_trending:
                reasons.append("ADX %.1f (strong trend)" % adx_data["adx"])
            if below_200:
                reasons.append("Price below 200 SMA (Rs.%.2f)" % sma200_val)
        else:
            continue

        entry = round(price, 2)

        is_buy = signal in ("BUY", "STRONG_BUY")
        if is_buy:
            # T1: 52-week high, T2: round number above, T3: 15% upside
            raw_t1 = round(high_52w, 2) if high_52w > entry else round(entry * 1.05, 2)
            raw_t2 = float(_round_number_above(high_52w))
            raw_t3 = round(entry * 1.15, 2)
            t1, t2, t3 = sorted([raw_t1, raw_t2, raw_t3])
            if t1 <= entry:
                t1 = round(entry * 1.03, 2)
            if t2 <= t1:
                t2 = round(t1 * 1.03, 2)
            if t3 <= t2:
                t3 = round(t2 * 1.03, 2)
            # SL: 200 SMA or 10% below entry, whichever is tighter
            sl_200 = round(sma200_val, 2) if sma200_val else 0
            sl_10pct = round(entry * 0.90, 2)
            sl = max(sl_200, sl_10pct) if sl_200 < entry else sl_10pct
        else:
            # T1: recent support, T2: 10% downside, T3: 15% downside
            raw_t1 = round(low_52w, 2) if low_52w < entry else round(entry * 0.95, 2)
            raw_t2 = round(entry * 0.90, 2)
            raw_t3 = round(entry * 0.85, 2)
            t1, t2, t3 = sorted([raw_t1, raw_t2, raw_t3], reverse=True)
            if t1 >= entry:
                t1 = round(entry * 0.97, 2)
            if t2 >= t1:
                t2 = round(t1 * 0.97, 2)
            if t3 >= t2:
                t3 = round(t2 * 0.97, 2)
            sl = round(sma200_val, 2) if sma200_val and sma200_val > entry else round(entry * 1.10, 2)

        # Enforce minimum 1:1 Risk:Reward
        t1, t2, t3, rr_adj = _enforce_min_rr(entry, sl, t1, t2, t3, is_buy)

        risk = abs(entry - sl)
        reward = abs(t1 - entry)
        rr_ratio = reward / risk if risk > 0 else 0
        if rr_ratio < MIN_RR_RATIO:
            continue
        risk_pct = round(risk / entry * 100, 2) if entry else 0
        if rr_adj:
            reasons.append("Targets adjusted to meet min 1:1 R:R")

        setup_parts = []
        gc_sig = gc["signal"].lower().replace("_", " ")
        if gc_bull and "cross" in gc_sig:
            setup_parts.append("Golden Cross")
        elif gc_bear and "cross" in gc_sig:
            setup_parts.append("Death Cross")
        elif gc_bull:
            setup_parts.append("SMA 50>200")
        elif gc_bear:
            setup_parts.append("SMA 50<200")
        if adx_trending:
            setup_parts.append("ADX Trending")
        if near_52w_high and signal in ("BUY", "STRONG_BUY"):
            setup_parts.append("Near 52W High")
        setup_name = " + ".join(setup_parts) or "Long-term"

        results.append({
            "symbol": display_sym,
            "name": names.get(display_sym, data.get("name", "")),
            "horizon": "longterm",
            "signal": signal,
            "score": min(score, 100),
            "setup": setup_name,
            "entry": entry,
            "sl": sl,
            "target1": t1,
            "target2": t2,
            "target3": t3,
            "risk": round(risk, 2),
            "reward": round(reward, 2),
            "risk_reward": _risk_reward_str(risk, reward),
            "risk_pct": risk_pct,
            "price": round(price, 2),
            "rsi": round(rsi_val, 1),
            "volume_ratio": vs["ratio"],
            "sector": _get_sector(display_sym),
            "reasons": reasons,
        })

    results.sort(key=lambda r: r["score"], reverse=True)
    return results


# ═════════════════════════════════════════════════════════════════════════════
# FULL UNIVERSE SCANNER
# ═════════════════════════════════════════════════════════════════════════════

def scan_all(universe_path=DEFAULT_UNIVERSE, mode="all", limit=None,
             min_price=10, min_volume=100000, symbols_csv=None):
    """Full-universe scanner across all three horizons.

    Stages:
        1. Quick filter with Yahoo spark (price + volume)
        2. Run the appropriate scanner(s) based on mode
        3. Score and rank results

    Args:
        universe_path: path to universe.txt (SYMBOL|Name per line)
        mode: 'intraday', 'swing', 'longterm', or 'all'
        limit: max number of stocks to scan (None = all)
        min_price: minimum stock price in INR
        min_volume: minimum daily volume
        symbols_csv: comma-separated symbol override (skips universe file)

    Returns:
        dict: {'intraday': [...], 'swing': [...], 'longterm': [...]}
    """
    # Build symbol list
    if symbols_csv:
        sym_list = [(s.strip().upper(), "") for s in symbols_csv.split(",") if s.strip()]
    else:
        sym_list = load_universe(universe_path)
        if not sym_list:
            print("Warning: No universe file at %s. Using NIFTY 50 as fallback." % universe_path,
                  file=sys.stderr)
            try:
                from india_market import NIFTY_50
                sym_list = [(s, "") for s in NIFTY_50]
            except ImportError:
                sym_list = [
                    ("RELIANCE", ""), ("TCS", ""), ("INFY", ""), ("HDFCBANK", ""),
                    ("ICICIBANK", ""), ("SBIN", ""), ("BAJFINANCE", ""), ("LT", ""),
                    ("ITC", ""), ("HINDUNILVR", ""), ("KOTAKBANK", ""), ("AXISBANK", ""),
                    ("BHARTIARTL", ""), ("TATAMOTORS", ""), ("SUNPHARMA", ""),
                    ("TITAN", ""), ("MARUTI", ""), ("WIPRO", ""), ("TATASTEEL", ""),
                    ("NTPC", ""),
                ]

    if limit:
        sym_list = sym_list[:limit]

    total = len(sym_list)
    print("Universe: %d symbols. Mode: %s. Filters: Rs.%.0f+ price, %s+ volume."
          % (total, mode, min_price, "{:,}".format(int(min_volume))))

    # Stage 1: Quick filter (skip for small lists or explicit symbols)
    if total > 30 and not symbols_csv:
        print("Stage 1: Quick-filtering with Yahoo spark ...")
        yahoo_syms = [nse_symbol(s) for s, _ in sym_list]
        passed = quick_filter(yahoo_syms, min_price=min_price,
                              min_volume=min_volume)
        filtered_syms = []
        for s, n in sym_list:
            ys = nse_symbol(s)
            if ys in passed:
                filtered_syms.append((s, n))
        print("  %d of %d passed the liquidity filter." % (len(filtered_syms), total))
        sym_list = filtered_syms
    else:
        print("Stage 1: Skipped quick filter (small list).")

    if not sym_list:
        return {"intraday": [], "swing": [], "longterm": []}

    # Stage 2: Run scanners
    output = {"intraday": [], "swing": [], "longterm": []}

    if mode in ("intraday", "all"):
        print("Stage 2: Scanning INTRADAY (%d symbols) ..." % len(sym_list))
        output["intraday"] = scan_intraday(sym_list, min_price=min_price,
                                           min_volume=min_volume)
        print("  Found %d intraday signals." % len(output["intraday"]))

    if mode in ("swing", "all"):
        print("Stage 2: Scanning SWING (%d symbols) ..." % len(sym_list))
        output["swing"] = scan_swing(sym_list, min_price=min_price,
                                     min_volume=min_volume)
        print("  Found %d swing signals." % len(output["swing"]))

    if mode in ("longterm", "all"):
        print("Stage 2: Scanning LONG-TERM (%d symbols) ..." % len(sym_list))
        output["longterm"] = scan_longterm(sym_list, min_price=min_price,
                                           min_volume=min_volume)
        print("  Found %d long-term signals." % len(output["longterm"]))

    # Stage 3: already sorted by score inside each scanner
    all_count = sum(len(v) for v in output.values())
    print("Stage 3: %d total signals across all horizons." % all_count)

    return output


# ── CLI output formatting ────────────────────────────────────────────────────

def _print_horizon_table(title, hits, max_rows=50):
    """Print a formatted table for one horizon's results."""
    if not hits:
        return

    buys = [h for h in hits if h["signal"] in ("BUY", "STRONG_BUY")]
    sells = [h for h in hits if h["signal"] in ("SELL", "STRONG_SELL")]

    for label, group in [("BUY", buys), ("SELL", sells)]:
        if not group:
            continue
        print()
        print("%s SIGNALS (%s)" % (title, label))
        print("  %-14s %10s  %-11s %5s  %10s %10s %10s %10s  %-5s  %s" % (
            "Symbol", "Price", "Signal", "Score",
            "Entry", "SL", "T1", "T2", "R:R", "Setup"))
        print("  " + "-" * 110)
        for h in group[:max_rows]:
            print("  %-14s Rs.%8s  %-11s %5d  %10s %10s %10s %10s  %-5s  %s" % (
                h["symbol"],
                "{:,.2f}".format(h["price"]),
                h["signal"],
                h["score"],
                "{:,.2f}".format(h["entry"]),
                "{:,.2f}".format(h["sl"]),
                "{:,.2f}".format(h["target1"]),
                "{:,.2f}".format(h["target2"]),
                h["risk_reward"],
                h["setup"][:40],
            ))
        if len(group) > max_rows:
            print("  ... and %d more." % (len(group) - max_rows))


def _print_results(output, show=50):
    """Print all horizon tables."""
    _print_horizon_table("INTRADAY", output.get("intraday", []), show)
    _print_horizon_table("SWING", output.get("swing", []), show)
    _print_horizon_table("LONG-TERM", output.get("longterm", []), show)

    all_count = sum(len(v) for v in output.values())
    if all_count == 0:
        print("\nNo signals found matching the criteria.")
    else:
        print("\nTotal: %d signals." % all_count)
    print("Note: A scan is a list of charts that match a rule, not a list of stocks to buy.")


# ── CLI entry point ──────────────────────────────────────────────────────────

def main(argv=None):
    ap = argparse.ArgumentParser(
        description=(
            "Full-Universe NSE Scanner: BUY/SELL signals with auto-calculated "
            "targets and stop-losses for Intraday, Swing, and Long-term horizons."
        ),
    )
    ap.add_argument(
        "mode",
        choices=["intraday", "swing", "longterm", "all"],
        help="scanning horizon: intraday, swing, longterm, or all",
    )
    ap.add_argument(
        "--symbols",
        help="comma-separated tickers (e.g. RELIANCE,TCS); overrides universe file",
    )
    ap.add_argument(
        "--universe", default=DEFAULT_UNIVERSE,
        help="path to universe.txt (default: %s)" % DEFAULT_UNIVERSE,
    )
    ap.add_argument(
        "--limit", type=int, default=None,
        help="scan only the first N symbols from the universe",
    )
    ap.add_argument(
        "--min-price", type=float, default=10.0,
        help="minimum stock price in INR (default 10)",
    )
    ap.add_argument(
        "--min-volume", type=int, default=100000,
        help="minimum daily volume (default 100,000)",
    )
    ap.add_argument(
        "--min-score", type=int, default=0,
        help="only show results with score >= this (default 0)",
    )
    ap.add_argument(
        "--show", type=int, default=50,
        help="max rows per table (default 50)",
    )
    ap.add_argument(
        "--json", action="store_true",
        help="output results as JSON",
    )
    ap.add_argument(
        "--out", "--write",
        help="save results to a JSON file (e.g. trader/signals.json)",
    )

    args = ap.parse_args(argv)

    output = scan_all(
        universe_path=args.universe,
        mode=args.mode,
        limit=args.limit,
        min_price=args.min_price,
        min_volume=args.min_volume,
        symbols_csv=args.symbols,
    )

    # Apply min-score filter
    if args.min_score > 0:
        for horizon in output:
            output[horizon] = [r for r in output[horizon] if r["score"] >= args.min_score]

    # Save to file
    if args.out:
        folder = os.path.dirname(args.out)
        if folder:
            os.makedirs(folder, exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as fh:
            json.dump(output, fh, indent=2)
            fh.write("\n")
        print("Wrote %s" % args.out)

    # Output
    if args.json:
        print(json.dumps(output, indent=2))
    else:
        _print_results(output, show=args.show)

    all_count = sum(len(v) for v in output.values())
    return 0 if all_count else 1


if __name__ == "__main__":
    sys.exit(main() or 0)
