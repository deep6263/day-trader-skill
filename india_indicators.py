#!/usr/bin/env python3
"""
Comprehensive Technical Indicators Library for Indian NSE Stock Analysis.

Standard-library Python only (no numpy, pandas, ta-lib).
Designed to be imported by other modules or used standalone via CLI.

Usage:
    python india_indicators.py check RELIANCE          # show all indicators
    python india_indicators.py check RELIANCE --json   # machine-readable output

All prices in Rs.  NSE tickers use .NS suffix on Yahoo Finance.
"""

import argparse
import json
import math
import sys
import time
import urllib.error
import urllib.request

# ── Constants ────────────────────────────────────────────────────────────────

UA = "Mozilla/5.0 (compatible; day-trader-skill-india/1.0)"
YAHOO_HOSTS = (
    "https://query2.finance.yahoo.com",
    "https://query1.finance.yahoo.com",
)
PAUSE = 0.35
BACKOFF = 5.0
SLEEP = time.sleep


# ── Yahoo Finance helpers ────────────────────────────────────────────────────

def nse_symbol(sym):
    """Ensure the ticker carries a .NS suffix for Yahoo Finance."""
    s = sym.strip().upper()
    if s.endswith(".NS") or s.endswith(".BO"):
        return s
    return s + ".NS"


def strip_suffix(sym):
    """Remove .NS or .BO suffix for display."""
    s = sym.strip().upper()
    if s.endswith(".NS") or s.endswith(".BO"):
        return s[:-3]
    return s


def _fetch(url):
    """GET *url* with a browser-like User-Agent; retry once on 429."""
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        if e.code == 429:
            SLEEP(BACKOFF)
            try:
                with urllib.request.urlopen(req, timeout=30) as r:
                    return r.read()
            except Exception:
                pass
        raise


def yahoo_chart(symbol, interval="1d", rng="1y"):
    """Fetch v8 chart JSON for *symbol*.  Tries query2, then query1."""
    sym = nse_symbol(symbol)
    for host in YAHOO_HOSTS:
        url = (
            "%s/v8/finance/chart/%s"
            "?range=%s&interval=%s&includePrePost=false"
            % (host, sym, rng, interval)
        )
        try:
            data = _fetch(url)
            return json.loads(data)
        except Exception:
            continue
    return None


def extract_ohlcv(chart_json):
    """Return (timestamps, opens, highs, lows, closes, volumes) from chart JSON.

    All lists are aligned; entries with None close are dropped.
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
    return out_ts, out_o, out_h, out_l, out_c, out_v


# ═════════════════════════════════════════════════════════════════════════════
# TECHNICAL INDICATORS — standard-library only
# ═════════════════════════════════════════════════════════════════════════════


# ── 1. SMA (Simple Moving Average) ──────────────────────────────────────────

def sma(closes, period):
    """Simple moving average.

    Returns a list the same length as *closes* with None for the first
    *period - 1* values, then the rolling SMA from index *period - 1* onward.
    """
    if not closes or period < 1:
        return None
    n = len(closes)
    if n < period:
        return None
    result = [None] * n
    window_sum = sum(closes[:period])
    result[period - 1] = window_sum / period
    for i in range(period, n):
        window_sum += closes[i] - closes[i - period]
        result[i] = window_sum / period
    return result


# ── 2. EMA (Exponential Moving Average) ─────────────────────────────────────

def ema(closes, period):
    """Exponential moving average.

    multiplier = 2 / (period + 1).
    The first EMA value equals the SMA of the first *period* values.
    Returns a list the same length as *closes* (None-padded at the start).
    """
    if not closes or period < 1:
        return None
    n = len(closes)
    if n < period:
        return None
    result = [None] * n
    # Seed with SMA of the first `period` values
    seed = sum(closes[:period]) / period
    result[period - 1] = seed
    mult = 2.0 / (period + 1)
    prev = seed
    for i in range(period, n):
        val = (closes[i] - prev) * mult + prev
        result[i] = val
        prev = val
    return result


# ── 3. EMA Crossover ────────────────────────────────────────────────────────

def ema_crossover(closes, fast=9, slow=21):
    """Detect fast/slow EMA crossover.

    Returns dict:
        signal          'bullish_cross' | 'bearish_cross' | 'none'
        fast_ema        latest fast EMA value (float or None)
        slow_ema        latest slow EMA value (float or None)
        bars_since_cross  how many bars ago the last cross happened (int)
    """
    if not closes:
        return None
    fast_ema = ema(closes, fast)
    slow_ema = ema(closes, slow)
    if fast_ema is None or slow_ema is None:
        return None

    # Find latest valid index where both EMAs exist
    n = len(closes)
    start = max(fast, slow) - 1  # first index both are non-None
    if start >= n:
        return None

    signal = "none"
    bars_since = 0

    # Walk backwards from the end to find the most recent cross
    for i in range(n - 1, start, -1):
        f_cur = fast_ema[i]
        s_cur = slow_ema[i]
        f_prev = fast_ema[i - 1]
        s_prev = slow_ema[i - 1]
        if f_cur is None or s_cur is None or f_prev is None or s_prev is None:
            continue
        if f_prev <= s_prev and f_cur > s_cur:
            signal = "bullish_cross"
            bars_since = n - 1 - i
            break
        if f_prev >= s_prev and f_cur < s_cur:
            signal = "bearish_cross"
            bars_since = n - 1 - i
            break

    return {
        "signal": signal,
        "fast_ema": fast_ema[-1],
        "slow_ema": slow_ema[-1],
        "bars_since_cross": bars_since,
    }


# ── 4. Golden / Death Cross (50/200 SMA) ────────────────────────────────────

def golden_death_cross(closes):
    """50-period / 200-period SMA crossover.

    Returns dict:
        signal          'golden_cross' | 'death_cross' | 'none'
        sma50           latest 50 SMA (float or None)
        sma200          latest 200 SMA (float or None)
        bars_since_cross  bars since last cross
    """
    if not closes or len(closes) < 200:
        return None
    sma50_list = sma(closes, 50)
    sma200_list = sma(closes, 200)
    if sma50_list is None or sma200_list is None:
        return None

    n = len(closes)
    start = 199  # first index where sma200 is valid

    signal = "none"
    bars_since = 0

    for i in range(n - 1, start, -1):
        s50_cur = sma50_list[i]
        s200_cur = sma200_list[i]
        s50_prev = sma50_list[i - 1]
        s200_prev = sma200_list[i - 1]
        if any(v is None for v in (s50_cur, s200_cur, s50_prev, s200_prev)):
            continue
        if s50_prev <= s200_prev and s50_cur > s200_cur:
            signal = "golden_cross"
            bars_since = n - 1 - i
            break
        if s50_prev >= s200_prev and s50_cur < s200_cur:
            signal = "death_cross"
            bars_since = n - 1 - i
            break

    return {
        "signal": signal,
        "sma50": sma50_list[-1],
        "sma200": sma200_list[-1],
        "bars_since_cross": bars_since,
    }


# ── 5. RSI (Wilder's) ───────────────────────────────────────────────────────

def rsi(closes, period=14):
    """Wilder's RSI.  Returns float (0-100) or None when not enough data."""
    if not closes or len(closes) < period + 1:
        return None
    gains = []
    losses = []
    for i in range(1, len(closes)):
        delta = closes[i] - closes[i - 1]
        gains.append(max(0.0, delta))
        losses.append(max(0.0, -delta))

    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period

    for i in range(period, len(gains)):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period

    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return 100.0 - 100.0 / (1.0 + rs)


# ── 6. ATR (Average True Range — Wilder's) ──────────────────────────────────

def atr(highs, lows, closes, period=14):
    """Wilder's smoothed ATR.  Returns float or None."""
    if not closes or len(closes) < period + 1:
        return None
    n = len(closes)
    true_ranges = []
    for i in range(1, n):
        tr = max(
            highs[i] - lows[i],
            abs(highs[i] - closes[i - 1]),
            abs(lows[i] - closes[i - 1]),
        )
        true_ranges.append(tr)

    if len(true_ranges) < period:
        return None

    # First ATR = simple average of the first `period` true ranges
    atr_val = sum(true_ranges[:period]) / period

    # Wilder smoothing
    for i in range(period, len(true_ranges)):
        atr_val = (atr_val * (period - 1) + true_ranges[i]) / period

    return atr_val


def _atr_series(highs, lows, closes, period=14):
    """Full ATR series aligned with the input arrays.

    Returns a list the same length as closes, with None until enough data.
    """
    n = len(closes)
    if n < period + 1:
        return None
    result = [None] * n
    true_ranges = []
    for i in range(1, n):
        tr = max(
            highs[i] - lows[i],
            abs(highs[i] - closes[i - 1]),
            abs(lows[i] - closes[i - 1]),
        )
        true_ranges.append(tr)

    atr_val = sum(true_ranges[:period]) / period
    result[period] = atr_val
    for i in range(period, len(true_ranges)):
        atr_val = (atr_val * (period - 1) + true_ranges[i]) / period
        result[i + 1] = atr_val
    return result


# ── 7. MACD ─────────────────────────────────────────────────────────────────

def macd(closes, fast=12, slow=26, signal_period=9):
    """MACD (Moving Average Convergence/Divergence).

    Returns dict:
        macd_line        float
        signal_line      float
        histogram        float
        signal           'bullish_cross' | 'bearish_cross' | 'bullish' | 'bearish'
        histogram_rising bool
    """
    if not closes or len(closes) < slow + signal_period:
        return None

    fast_ema = ema(closes, fast)
    slow_ema = ema(closes, slow)
    if fast_ema is None or slow_ema is None:
        return None

    # MACD line = fast EMA - slow EMA (starting where slow EMA exists)
    macd_line_list = []
    for i in range(len(closes)):
        if fast_ema[i] is not None and slow_ema[i] is not None:
            macd_line_list.append(fast_ema[i] - slow_ema[i])
        else:
            macd_line_list.append(None)

    # Collect non-None MACD values for signal EMA
    macd_values = [v for v in macd_line_list if v is not None]
    if len(macd_values) < signal_period:
        return None

    # Signal line = EMA of MACD line values
    signal_ema = ema(macd_values, signal_period)
    if signal_ema is None:
        return None

    macd_val = macd_values[-1]
    sig_val = signal_ema[-1]
    if sig_val is None:
        return None
    hist_val = macd_val - sig_val

    # Determine histogram direction for cross detection
    prev_hist = None
    if len(macd_values) >= signal_period + 1 and signal_ema[-2] is not None:
        prev_hist = macd_values[-2] - signal_ema[-2]

    # Signal classification
    if prev_hist is not None and prev_hist <= 0 and hist_val > 0:
        sig = "bullish_cross"
    elif prev_hist is not None and prev_hist >= 0 and hist_val < 0:
        sig = "bearish_cross"
    elif hist_val > 0:
        sig = "bullish"
    else:
        sig = "bearish"

    # Is histogram rising?
    hist_rising = False
    if prev_hist is not None:
        hist_rising = hist_val > prev_hist

    return {
        "macd_line": round(macd_val, 4),
        "signal_line": round(sig_val, 4),
        "histogram": round(hist_val, 4),
        "signal": sig,
        "histogram_rising": hist_rising,
    }


# ── 8. Bollinger Bands ──────────────────────────────────────────────────────

def _std_dev(values, mean):
    """Population standard deviation of *values* given a precomputed *mean*."""
    if len(values) < 2:
        return 0.0
    variance = sum((v - mean) ** 2 for v in values) / len(values)
    return math.sqrt(variance)


def bollinger_bands(closes, period=20, num_std=2):
    """Bollinger Bands.

    Returns dict:
        upper       float — upper band
        middle      float — SMA (middle band)
        lower       float — lower band
        bandwidth   float — (upper - lower) / middle
        pct_b       float — (close - lower) / (upper - lower), 0-1 range
        squeeze     bool  — bandwidth < min(last 120 bandwidths) * 1.1
    """
    if not closes or len(closes) < period:
        return None

    sma_list = sma(closes, period)
    if sma_list is None:
        return None

    n = len(closes)

    # Compute full bandwidth series for squeeze detection
    bandwidths = []
    for i in range(period - 1, n):
        mid = sma_list[i]
        if mid is None or mid == 0:
            continue
        window = closes[i - period + 1: i + 1]
        sd = _std_dev(window, mid)
        upper = mid + num_std * sd
        lower = mid - num_std * sd
        bw = (upper - lower) / mid
        bandwidths.append(bw)

    # Current values
    mid = sma_list[-1]
    if mid is None or mid == 0:
        return None
    window = closes[-period:]
    sd = _std_dev(window, mid)
    upper = mid + num_std * sd
    lower = mid - num_std * sd
    bw = (upper - lower) / mid if mid else 0.0
    spread = upper - lower
    pct_b = (closes[-1] - lower) / spread if spread else 0.5

    # Squeeze: current bandwidth < 1.1 * min of last 120 bandwidths
    squeeze = False
    lookback_bw = bandwidths[-120:] if len(bandwidths) >= 120 else bandwidths
    if lookback_bw:
        min_bw = min(lookback_bw)
        squeeze = bw < min_bw * 1.1

    return {
        "upper": round(upper, 2),
        "middle": round(mid, 2),
        "lower": round(lower, 2),
        "bandwidth": round(bw, 4),
        "pct_b": round(pct_b, 4),
        "squeeze": squeeze,
    }


# ── 9. Supertrend ───────────────────────────────────────────────────────────

def supertrend(highs, lows, closes, period=10, multiplier=3):
    """Supertrend — the most popular Indian trading indicator.

    Returns dict:
        value       float — current supertrend value
        direction   'up' | 'down'
        signal      'buy' | 'sell' | 'hold'
        values      list  — full supertrend series (None-padded at start)
        directions  list  — full direction series ('up'/'down'/None)
    """
    n = len(closes)
    if n < period + 1:
        return None

    atr_list = _atr_series(highs, lows, closes, period)
    if atr_list is None:
        return None

    st_values = [None] * n
    st_dirs = [None] * n

    # First valid index for ATR is `period`
    first = period
    if atr_list[first] is None:
        return None

    # Initial bands
    hl2 = (highs[first] + lows[first]) / 2.0
    upper_band = hl2 + multiplier * atr_list[first]
    lower_band = hl2 - multiplier * atr_list[first]

    # Initial direction: up if close > upper_band, else down
    if closes[first] > upper_band:
        direction = "up"
        st_values[first] = lower_band
    else:
        direction = "down"
        st_values[first] = upper_band
    st_dirs[first] = direction

    for i in range(first + 1, n):
        if atr_list[i] is None:
            st_values[i] = st_values[i - 1]
            st_dirs[i] = st_dirs[i - 1]
            continue

        hl2 = (highs[i] + lows[i]) / 2.0
        new_upper = hl2 + multiplier * atr_list[i]
        new_lower = hl2 - multiplier * atr_list[i]

        # Carry forward tighter bands
        prev_upper = st_values[i - 1] if st_dirs[i - 1] == "down" else upper_band
        prev_lower = st_values[i - 1] if st_dirs[i - 1] == "up" else lower_band

        if closes[i - 1] <= prev_upper:
            upper_band = min(new_upper, prev_upper)
        else:
            upper_band = new_upper

        if closes[i - 1] >= prev_lower:
            lower_band = max(new_lower, prev_lower)
        else:
            lower_band = new_lower

        # Direction logic
        prev_dir = st_dirs[i - 1]
        if prev_dir == "up":
            if closes[i] < lower_band:
                direction = "down"
                st_values[i] = upper_band
            else:
                direction = "up"
                st_values[i] = lower_band
        else:  # prev_dir == "down"
            if closes[i] > upper_band:
                direction = "up"
                st_values[i] = lower_band
            else:
                direction = "down"
                st_values[i] = upper_band

        st_dirs[i] = direction

    # Signal: buy if just flipped to up, sell if just flipped to down
    sig = "hold"
    if n >= 2 and st_dirs[-1] is not None and st_dirs[-2] is not None:
        if st_dirs[-1] == "up" and st_dirs[-2] == "down":
            sig = "buy"
        elif st_dirs[-1] == "down" and st_dirs[-2] == "up":
            sig = "sell"

    return {
        "value": round(st_values[-1], 2) if st_values[-1] is not None else None,
        "direction": st_dirs[-1],
        "signal": sig,
        "values": st_values,
        "directions": st_dirs,
    }


# ── 10. Volume Surge Detection ──────────────────────────────────────────────

def volume_surge(volumes, threshold=2.0, lookback=20):
    """Detect unusually high volume.

    Returns dict:
        is_surge        bool
        ratio           float — current / average
        avg_volume      float
        current_volume  int
    """
    if not volumes or len(volumes) < 2:
        return None
    cur = volumes[-1]
    # Use up to `lookback` prior bars (excluding the current bar)
    prior = volumes[-(lookback + 1):-1]
    if not prior:
        return None
    avg = sum(prior) / len(prior)
    ratio = cur / avg if avg else 0.0
    return {
        "is_surge": ratio >= threshold,
        "ratio": round(ratio, 2),
        "avg_volume": round(avg, 0),
        "current_volume": int(cur),
    }


# ── 11. VWAP (Volume-Weighted Average Price) ────────────────────────────────

def vwap(highs, lows, closes, volumes):
    """Cumulative VWAP.

    Returns a list of cumulative VWAP values the same length as closes.
    Each entry is the VWAP from the first bar up to that bar.
    """
    if not closes or not volumes:
        return None
    n = len(closes)
    result = [None] * n
    cum_vol = 0.0
    cum_tp_vol = 0.0
    for i in range(n):
        tp = (highs[i] + lows[i] + closes[i]) / 3.0
        v = volumes[i] if volumes[i] else 0
        cum_tp_vol += tp * v
        cum_vol += v
        result[i] = cum_tp_vol / cum_vol if cum_vol else None
    return result


# ── 12. Stochastic RSI ──────────────────────────────────────────────────────

def _rsi_series(closes, period=14):
    """Full RSI series (None-padded).  Returns list same length as closes."""
    n = len(closes)
    if n < period + 1:
        return None
    result = [None] * n
    gains = []
    losses = []
    for i in range(1, n):
        delta = closes[i] - closes[i - 1]
        gains.append(max(0.0, delta))
        losses.append(max(0.0, -delta))

    avg_g = sum(gains[:period]) / period
    avg_l = sum(losses[:period]) / period

    if avg_l == 0:
        result[period] = 100.0
    else:
        result[period] = 100.0 - 100.0 / (1.0 + avg_g / avg_l)

    for i in range(period, len(gains)):
        avg_g = (avg_g * (period - 1) + gains[i]) / period
        avg_l = (avg_l * (period - 1) + losses[i]) / period
        if avg_l == 0:
            result[i + 1] = 100.0
        else:
            result[i + 1] = 100.0 - 100.0 / (1.0 + avg_g / avg_l)
    return result


def stoch_rsi(closes, rsi_period=14, stoch_period=14, k_period=3, d_period=3):
    """Stochastic RSI.

    Returns dict:
        k       float (0-100)
        d       float (0-100)
        signal  'oversold' | 'overbought' | 'neutral'
    """
    rsi_vals = _rsi_series(closes, rsi_period)
    if rsi_vals is None:
        return None

    # Collect non-None RSI values
    valid_rsi = [v for v in rsi_vals if v is not None]
    if len(valid_rsi) < stoch_period:
        return None

    # Stochastic of RSI
    stoch_k_raw = []
    for i in range(stoch_period - 1, len(valid_rsi)):
        window = valid_rsi[i - stoch_period + 1: i + 1]
        lo = min(window)
        hi = max(window)
        if hi == lo:
            stoch_k_raw.append(50.0)
        else:
            stoch_k_raw.append((valid_rsi[i] - lo) / (hi - lo) * 100.0)

    if len(stoch_k_raw) < k_period:
        return None

    # %K = SMA of raw stochastic
    k_vals = []
    for i in range(k_period - 1, len(stoch_k_raw)):
        k_vals.append(sum(stoch_k_raw[i - k_period + 1: i + 1]) / k_period)

    if len(k_vals) < d_period:
        return None

    # %D = SMA of %K
    d_vals = []
    for i in range(d_period - 1, len(k_vals)):
        d_vals.append(sum(k_vals[i - d_period + 1: i + 1]) / d_period)

    k_val = k_vals[-1]
    d_val = d_vals[-1]

    if k_val <= 20 and d_val <= 20:
        sig = "oversold"
    elif k_val >= 80 and d_val >= 80:
        sig = "overbought"
    else:
        sig = "neutral"

    return {
        "k": round(k_val, 2),
        "d": round(d_val, 2),
        "signal": sig,
    }


# ── 13. ADX (Average Directional Index) ─────────────────────────────────────

def adx(highs, lows, closes, period=14):
    """Average Directional Index (Wilder's).

    Returns dict:
        adx         float (0-100)
        plus_di     float (0-100)
        minus_di    float (0-100)
        trending    bool — adx > 25
    """
    n = len(closes)
    if n < period + 1:
        return None

    # +DM, -DM, TR series
    plus_dm_list = []
    minus_dm_list = []
    tr_list = []
    for i in range(1, n):
        up_move = highs[i] - highs[i - 1]
        down_move = lows[i - 1] - lows[i]
        plus_dm = up_move if (up_move > down_move and up_move > 0) else 0.0
        minus_dm = down_move if (down_move > up_move and down_move > 0) else 0.0
        tr = max(
            highs[i] - lows[i],
            abs(highs[i] - closes[i - 1]),
            abs(lows[i] - closes[i - 1]),
        )
        plus_dm_list.append(plus_dm)
        minus_dm_list.append(minus_dm)
        tr_list.append(tr)

    if len(tr_list) < period:
        return None

    # Wilder smoothing for +DM, -DM, TR
    smoothed_plus_dm = sum(plus_dm_list[:period])
    smoothed_minus_dm = sum(minus_dm_list[:period])
    smoothed_tr = sum(tr_list[:period])

    dx_list = []

    for i in range(period, len(tr_list)):
        smoothed_plus_dm = smoothed_plus_dm - smoothed_plus_dm / period + plus_dm_list[i]
        smoothed_minus_dm = smoothed_minus_dm - smoothed_minus_dm / period + minus_dm_list[i]
        smoothed_tr = smoothed_tr - smoothed_tr / period + tr_list[i]

        plus_di = (smoothed_plus_dm / smoothed_tr * 100.0) if smoothed_tr else 0.0
        minus_di = (smoothed_minus_dm / smoothed_tr * 100.0) if smoothed_tr else 0.0

        di_sum = plus_di + minus_di
        dx = abs(plus_di - minus_di) / di_sum * 100.0 if di_sum else 0.0
        dx_list.append(dx)

    # Also compute current +DI, -DI from the final smoothed values
    final_plus_di = (smoothed_plus_dm / smoothed_tr * 100.0) if smoothed_tr else 0.0
    final_minus_di = (smoothed_minus_dm / smoothed_tr * 100.0) if smoothed_tr else 0.0

    if len(dx_list) < period:
        return None

    # ADX = Wilder smoothed average of DX
    adx_val = sum(dx_list[:period]) / period
    for i in range(period, len(dx_list)):
        adx_val = (adx_val * (period - 1) + dx_list[i]) / period

    return {
        "adx": round(adx_val, 2),
        "plus_di": round(final_plus_di, 2),
        "minus_di": round(final_minus_di, 2),
        "trending": adx_val > 25,
    }


# ── 14. Fibonacci Retracement Levels ────────────────────────────────────────

def fibonacci_levels(high, low):
    """Classic Fibonacci retracement + extension levels from a swing high/low.

    Retracement levels (between high and low):
        0.0 = high, 0.236, 0.382, 0.5, 0.618, 0.786, 1.0 = low

    Extension levels (projections beyond the range):
        ext_up_1.272, ext_up_1.618   — above the high (for BUY targets)
        ext_down_1.272, ext_down_1.618 — below the low  (for SELL targets)
    """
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
        # Upside extensions (above the high) — for BUY targets
        "ext_up_1.272": round(low + 1.272 * diff, 2),
        "ext_up_1.618": round(low + 1.618 * diff, 2),
        # Downside extensions (below the low) — for SELL targets
        "ext_down_1.272": round(high - 1.272 * diff, 2),
        "ext_down_1.618": round(high - 1.618 * diff, 2),
    }


# ── 15. Composite Signal ────────────────────────────────────────────────────

def composite_signal(highs, lows, closes, volumes):
    """Run ALL indicators and return a summary dict.

    Returns:
        rsi             float or None
        macd            dict or None
        supertrend      dict or None (values/directions stripped for brevity)
        ema_cross       dict or None
        bollinger       dict or None
        volume_surge    dict or None
        adx             dict or None
        stoch_rsi       dict or None
        golden_cross    dict or None
        vwap_current    float or None
        fibonacci       dict or None
        bullish_count   int
        bearish_count   int
        total_indicators int
        overall         'bullish' | 'bearish' | 'neutral'
        strength        float (0-100)
    """
    if not closes or len(closes) < 2:
        return None

    bullish = 0
    bearish = 0
    total = 0

    # RSI
    rsi_val = rsi(closes)
    if rsi_val is not None:
        total += 1
        if rsi_val < 30:
            bullish += 1  # oversold = potential bounce (contrarian)
        elif rsi_val > 70:
            bearish += 1  # overbought = potential pullback

    # MACD
    macd_val = macd(closes)
    if macd_val is not None:
        total += 1
        if macd_val["signal"] in ("bullish_cross", "bullish"):
            bullish += 1
        elif macd_val["signal"] in ("bearish_cross", "bearish"):
            bearish += 1

    # Supertrend
    st_val = supertrend(highs, lows, closes)
    st_brief = None
    if st_val is not None:
        total += 1
        if st_val["direction"] == "up":
            bullish += 1
        else:
            bearish += 1
        st_brief = {
            "value": st_val["value"],
            "direction": st_val["direction"],
            "signal": st_val["signal"],
        }

    # EMA crossover
    ema_val = ema_crossover(closes)
    if ema_val is not None:
        total += 1
        if ema_val["signal"] == "bullish_cross":
            bullish += 1
        elif ema_val["signal"] == "bearish_cross":
            bearish += 1
        elif ema_val["fast_ema"] is not None and ema_val["slow_ema"] is not None:
            if ema_val["fast_ema"] > ema_val["slow_ema"]:
                bullish += 1
            else:
                bearish += 1

    # Bollinger Bands
    bb_val = bollinger_bands(closes)
    if bb_val is not None:
        total += 1
        if bb_val["pct_b"] < 0.2:
            bullish += 1  # near lower band = potential bounce
        elif bb_val["pct_b"] > 0.8:
            bearish += 1  # near upper band = potential pullback

    # Volume surge
    vs_val = volume_surge(volumes)
    if vs_val is not None:
        total += 1
        # Volume surge is directionally neutral on its own;
        # count as bullish if price is rising, bearish if falling
        if vs_val["is_surge"] and len(closes) >= 2:
            if closes[-1] > closes[-2]:
                bullish += 1
            else:
                bearish += 1

    # ADX
    adx_val = adx(highs, lows, closes)
    if adx_val is not None:
        total += 1
        if adx_val["trending"]:
            if adx_val["plus_di"] > adx_val["minus_di"]:
                bullish += 1
            else:
                bearish += 1

    # Stochastic RSI
    srsi_val = stoch_rsi(closes)
    if srsi_val is not None:
        total += 1
        if srsi_val["signal"] == "oversold":
            bullish += 1
        elif srsi_val["signal"] == "overbought":
            bearish += 1

    # Golden/Death cross
    gc_val = golden_death_cross(closes)
    if gc_val is not None:
        total += 1
        if gc_val["signal"] == "golden_cross":
            bullish += 1
        elif gc_val["signal"] == "death_cross":
            bearish += 1
        elif gc_val["sma50"] is not None and gc_val["sma200"] is not None:
            if gc_val["sma50"] > gc_val["sma200"]:
                bullish += 1
            else:
                bearish += 1

    # VWAP
    vwap_list = vwap(highs, lows, closes, volumes)
    vwap_cur = vwap_list[-1] if vwap_list else None

    # Fibonacci (swing high/low over the data range)
    fib_val = None
    if highs and lows:
        swing_high = max(highs)
        swing_low = min(lows)
        fib_val = fibonacci_levels(swing_high, swing_low)

    # Overall verdict
    if total == 0:
        overall = "neutral"
        strength = 50.0
    else:
        strength = bullish / total * 100.0
        if bullish > bearish:
            overall = "bullish"
        elif bearish > bullish:
            overall = "bearish"
        else:
            overall = "neutral"

    return {
        "rsi": round(rsi_val, 2) if rsi_val is not None else None,
        "macd": macd_val,
        "supertrend": st_brief,
        "ema_cross": ema_val,
        "bollinger": bb_val,
        "volume_surge": vs_val,
        "adx": adx_val,
        "stoch_rsi": srsi_val,
        "golden_cross": gc_val,
        "vwap_current": round(vwap_cur, 2) if vwap_cur is not None else None,
        "fibonacci": fib_val,
        "bullish_count": bullish,
        "bearish_count": bearish,
        "total_indicators": total,
        "overall": overall,
        "strength": round(strength, 1),
    }


# ═════════════════════════════════════════════════════════════════════════════
# CLI
# ═════════════════════════════════════════════════════════════════════════════

def _fmt_price(val):
    """Format a float price as Rs. string."""
    if val is None:
        return "—"
    return "Rs. {:,.2f}".format(val)


def _fmt_pct(val):
    """Format a float as a percentage string."""
    if val is None:
        return "—"
    return "{:.2f}%".format(val)


def _fmt_vol(val):
    """Format volume with commas."""
    if val is None:
        return "—"
    v = int(val)
    if v >= 10_000_000:
        return "{:.2f} Cr".format(v / 10_000_000)
    if v >= 100_000:
        return "{:.2f} L".format(v / 100_000)
    return "{:,}".format(v)


def _signal_icon(sig):
    """Return a text icon for a signal string."""
    icons = {
        "bullish": "[BULL]",
        "bullish_cross": "[BULL CROSS]",
        "bearish": "[BEAR]",
        "bearish_cross": "[BEAR CROSS]",
        "buy": "[BUY]",
        "sell": "[SELL]",
        "hold": "[HOLD]",
        "golden_cross": "[GOLDEN]",
        "death_cross": "[DEATH]",
        "oversold": "[OVERSOLD]",
        "overbought": "[OVERBOUGHT]",
        "neutral": "[NEUTRAL]",
        "none": "[-]",
        "up": "[UP]",
        "down": "[DOWN]",
    }
    return icons.get(sig, sig)


def print_check(symbol, as_json=False):
    """Fetch data for *symbol* and print all indicators."""
    sym = nse_symbol(symbol)
    display = strip_suffix(symbol)

    print("Fetching daily data for %s ..." % display)
    chart = yahoo_chart(symbol, interval="1d", rng="1y")
    data = extract_ohlcv(chart)
    if data is None:
        print("ERROR: could not fetch data for %s" % display)
        sys.exit(1)

    ts, opens, highs, lows, closes, volumes = data
    n = len(closes)
    last = closes[-1]
    prev = closes[-2] if n >= 2 else last
    change = last - prev
    change_pct = change / prev * 100 if prev else 0.0

    if as_json:
        comp = composite_signal(highs, lows, closes, volumes)
        result = {
            "symbol": display,
            "last_price": round(last, 2),
            "change": round(change, 2),
            "change_pct": round(change_pct, 2),
            "bars": n,
            "indicators": comp,
        }
        print(json.dumps(result, indent=2))
        return

    # Header
    hr = "=" * 60
    print(hr)
    print("  %s  —  Technical Analysis Report" % display)
    print("  Last: %s  |  Chg: %s (%.2f%%)" % (
        _fmt_price(last), _fmt_price(change), change_pct))
    print("  Data points: %d daily bars" % n)
    print(hr)

    # RSI
    rsi_val = rsi(closes)
    zone = "neutral"
    if rsi_val is not None:
        if rsi_val < 30:
            zone = "OVERSOLD"
        elif rsi_val > 70:
            zone = "OVERBOUGHT"
        elif rsi_val < 40:
            zone = "near oversold"
        elif rsi_val > 60:
            zone = "near overbought"
    print("\n  RSI (14):           %s  %s" % (
        _fmt_pct(rsi_val) if rsi_val else "—", zone))

    # MACD
    macd_val = macd(closes)
    if macd_val:
        print("  MACD:              line %s  signal %s  hist %s  %s" % (
            "{:.4f}".format(macd_val["macd_line"]),
            "{:.4f}".format(macd_val["signal_line"]),
            "{:.4f}".format(macd_val["histogram"]),
            _signal_icon(macd_val["signal"]),
        ))
    else:
        print("  MACD:              — (not enough data)")

    # EMA crossover
    ema_val = ema_crossover(closes)
    if ema_val:
        print("  EMA 9/21:          fast %s  slow %s  %s  (%d bars ago)" % (
            _fmt_price(ema_val["fast_ema"]),
            _fmt_price(ema_val["slow_ema"]),
            _signal_icon(ema_val["signal"]),
            ema_val["bars_since_cross"],
        ))
    else:
        print("  EMA 9/21:          — (not enough data)")

    # Golden/Death cross
    gc_val = golden_death_cross(closes)
    if gc_val:
        print("  SMA 50/200:        sma50 %s  sma200 %s  %s  (%d bars ago)" % (
            _fmt_price(gc_val["sma50"]),
            _fmt_price(gc_val["sma200"]),
            _signal_icon(gc_val["signal"]),
            gc_val["bars_since_cross"],
        ))
    else:
        print("  SMA 50/200:        — (need 200+ bars)")

    # Bollinger Bands
    bb_val = bollinger_bands(closes)
    if bb_val:
        squeeze_txt = "SQUEEZE" if bb_val["squeeze"] else "normal"
        print("  Bollinger:         upper %s  mid %s  lower %s" % (
            _fmt_price(bb_val["upper"]),
            _fmt_price(bb_val["middle"]),
            _fmt_price(bb_val["lower"]),
        ))
        print("                     %%B %.4f  bandwidth %.4f  [%s]" % (
            bb_val["pct_b"], bb_val["bandwidth"], squeeze_txt))
    else:
        print("  Bollinger:         — (not enough data)")

    # Supertrend
    st_val = supertrend(highs, lows, closes)
    if st_val:
        print("  Supertrend (10,3): %s  dir=%s  %s" % (
            _fmt_price(st_val["value"]),
            st_val["direction"],
            _signal_icon(st_val["signal"]),
        ))
    else:
        print("  Supertrend:        — (not enough data)")

    # ATR
    atr_val = atr(highs, lows, closes)
    if atr_val is not None:
        atr_pct = atr_val / last * 100 if last else 0
        print("  ATR (14):          %s  (%.2f%% of price)" % (
            _fmt_price(atr_val), atr_pct))
    else:
        print("  ATR (14):          —")

    # ADX
    adx_val = adx(highs, lows, closes)
    if adx_val:
        trend_txt = "TRENDING" if adx_val["trending"] else "range-bound"
        print("  ADX (14):          %.2f  +DI %.2f  -DI %.2f  [%s]" % (
            adx_val["adx"], adx_val["plus_di"], adx_val["minus_di"], trend_txt))
    else:
        print("  ADX:               — (not enough data)")

    # Stochastic RSI
    srsi_val = stoch_rsi(closes)
    if srsi_val:
        print("  StochRSI:          %%K %.2f  %%D %.2f  %s" % (
            srsi_val["k"], srsi_val["d"], _signal_icon(srsi_val["signal"])))
    else:
        print("  StochRSI:          — (not enough data)")

    # Volume surge
    vs_val = volume_surge(volumes)
    if vs_val:
        surge_txt = "** SURGE **" if vs_val["is_surge"] else "normal"
        print("  Volume:            %s  avg %s  ratio %.2fx  [%s]" % (
            _fmt_vol(vs_val["current_volume"]),
            _fmt_vol(vs_val["avg_volume"]),
            vs_val["ratio"],
            surge_txt,
        ))
    else:
        print("  Volume:            —")

    # VWAP
    vwap_list = vwap(highs, lows, closes, volumes)
    if vwap_list and vwap_list[-1] is not None:
        print("  VWAP (session):    %s" % _fmt_price(vwap_list[-1]))

    # Fibonacci
    if highs and lows:
        swing_h = max(highs)
        swing_l = min(lows)
        fib = fibonacci_levels(swing_h, swing_l)
        if fib:
            print("\n  Fibonacci Retracement (1y range):")
            print("    Swing High:      %s" % _fmt_price(swing_h))
            print("    Swing Low:       %s" % _fmt_price(swing_l))
            for level in ("0.0", "0.236", "0.382", "0.5", "0.618", "0.786", "1.0"):
                marker = " <-- price" if abs(fib[level] - last) / last < 0.02 else ""
                print("    %5s:           %s%s" % (level, _fmt_price(fib[level]), marker))

    # Composite
    comp = composite_signal(highs, lows, closes, volumes)
    if comp:
        print("\n" + hr)
        print("  COMPOSITE VERDICT")
        print("    Bullish signals:  %d / %d" % (comp["bullish_count"], comp["total_indicators"]))
        print("    Bearish signals:  %d / %d" % (comp["bearish_count"], comp["total_indicators"]))
        print("    Strength:         %.1f / 100" % comp["strength"])
        print("    Overall:          %s" % _signal_icon(comp["overall"]))
    print(hr)


# ── Entrypoint ───────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="Technical indicators for Indian NSE stocks (standard-library only).",
    )
    sub = parser.add_subparsers(dest="cmd")

    check_p = sub.add_parser("check", help="Show all indicators for a stock")
    check_p.add_argument("symbol", help="NSE symbol, e.g. RELIANCE")
    check_p.add_argument("--json", action="store_true", help="JSON output")

    args = parser.parse_args()
    if args.cmd == "check":
        print_check(args.symbol, as_json=args.json)
    else:
        parser.print_help()
        sys.exit(1)


if __name__ == "__main__":
    main()
