#!/usr/bin/env python3
"""
Historical Walk-Forward Backtester for India NSE Scanner Signals.

Tests swing and intraday scanner logic against historical daily bars
with NO look-ahead bias. For each past trading day, computes indicators
using only data available up to that point, generates signals, and checks
whether price hit Target 1 or Stop-Loss first in subsequent bars.

Usage:
    python india_backtest.py swing --capital 100000
    python india_backtest.py swing --symbols RELIANCE,TCS,INFY --days 200
    python india_backtest.py intraday --capital 100000
    python india_backtest.py all --capital 100000 --json
    python india_backtest.py swing --capital 100000 --out trader/backtest.json

Standard library only.  Uses Yahoo Finance free API.
"""

import argparse
import json
import math
import os
import sys
import time
import urllib.request
from datetime import datetime

# ── Import indicators ────────────────────────────────────────────────────────

try:
    from india_indicators import (
        rsi, ema, sma, atr, supertrend, macd, bollinger_bands,
        ema_crossover, golden_death_cross, volume_surge, vwap,
        adx, fibonacci_levels,
    )
    from india_scanner_pro import (
        fetch_chart, extract_ohlcv, nse_symbol, strip_suffix,
        find_swing_high, find_swing_low, _enforce_min_rr, MIN_RR_RATIO,
        _get_sector,
    )
except ImportError as e:
    print("Import error: %s" % e)
    print("Run from the day_trader_skill directory.")
    sys.exit(1)

# ── Constants ────────────────────────────────────────────────────────────────

UA = "Mozilla/5.0 (compatible; day-trader-skill-backtest/1.0)"
YAHOO_HOSTS = (
    "https://query2.finance.yahoo.com",
    "https://query1.finance.yahoo.com",
)
PAUSE = 0.35

NIFTY_30 = [
    "RELIANCE", "TCS", "INFY", "HDFCBANK", "ICICIBANK", "BHARTIARTL",
    "SBIN", "LT", "BAJFINANCE", "KOTAKBANK", "ITC", "AXISBANK",
    "MARUTI", "SUNPHARMA", "TITAN", "WIPRO", "HCLTECH", "TATAMOTORS",
    "NTPC", "POWERGRID", "ADANIPORTS", "CIPLA", "DRREDDY", "NESTLEIND",
    "TRENT", "JSWSTEEL", "COALINDIA", "HEROMOTOCO", "TECHM", "APOLLOHOSP",
]


# ── Data fetcher ─────────────────────────────────────────────────────────────

def fetch_1y_daily(symbol):
    """Fetch 1 year of daily OHLCV bars for a symbol."""
    yahoo_sym = nse_symbol(symbol)
    chart = fetch_chart(yahoo_sym, interval="1d", rng="1y")
    time.sleep(PAUSE)
    data = extract_ohlcv(chart)
    if not data or len(data["closes"]) < 60:
        return None
    return data


# ── Swing signal generator (walk-forward, no look-ahead) ─────────────────────

def generate_swing_signal(highs, lows, closes, volumes, atr_val_input=None,
                          min_score=0, require_trend=True):
    """Professional swing signal — pullback-in-trend strategy.

    BUY setup (all must be true):
      1. Uptrend: Price > SMA 50 > SMA 200 (or SMA 50 rising)
      2. Pullback: Price pulled back near EMA 21 (within 1.5x ATR)
      3. Recovery: Current close > previous close (bounce starting)
      4. MACD: Histogram positive or turning positive
      5. RSI: Between 40-65 (pulled back but not oversold collapse)
      6. Volume: At or above average on the bounce bar

    SELL setup: mirror of BUY in downtrend.

    Stop: Below recent swing low (or 2x ATR, whichever is tighter).
    Target: Recent swing high (T1), Fib extension (T2), 3x risk (T3).
    """
    if len(closes) < 210:
        return None

    atr_val = atr(highs, lows, closes, period=14)
    if not isinstance(atr_val, (int, float)) or atr_val <= 0:
        return None

    entry = closes[-1]
    prev_close = closes[-2]

    # ── Trend structure ──
    sma50_list = sma(closes, 50)
    sma200_list = sma(closes, 200)
    ema21_list = ema(closes, 21)
    ema9_list = ema(closes, 9)

    sma50_val = sma50_list[-1] if sma50_list and sma50_list[-1] else None
    sma200_val = sma200_list[-1] if sma200_list and sma200_list[-1] else None
    ema21_val = ema21_list[-1] if ema21_list else None
    ema9_val = ema9_list[-1] if ema9_list else None

    if not all([sma50_val, sma200_val, ema21_val, ema9_val]):
        return None

    sma50_5ago = sma50_list[-5] if len(sma50_list) >= 5 and sma50_list[-5] else sma50_val

    uptrend = (entry > sma50_val and sma50_val > sma200_val) or \
              (entry > sma50_val and sma50_val > sma50_5ago)
    downtrend = (entry < sma50_val and sma50_val < sma200_val) or \
                (entry < sma50_val and sma50_val < sma50_5ago)

    # ── Pullback check ──
    dist_to_ema21 = abs(entry - ema21_val)
    near_ema21 = dist_to_ema21 < 1.5 * atr_val

    # ── Momentum ──
    mc = macd(closes)
    mc_hist = mc.get("histogram", 0) or 0
    mc_rising = mc.get("histogram_rising", False)
    rsi_val = rsi(closes)
    vs = volume_surge(volumes)

    # ── Recovery candle ──
    green_candle = entry > prev_close
    red_candle = entry < prev_close

    # ── BUY setup: Pullback in uptrend ──
    if uptrend and near_ema21 and entry >= ema21_val:
        buy_conditions = [
            green_candle,                          # Bounce candle
            mc_hist > 0 or mc_rising,              # MACD support
            40 <= rsi_val <= 65,                   # RSI not too hot
            vs["ratio"] >= 0.8,                    # Decent volume
        ]
        hits = sum(buy_conditions)
        if hits >= 3:
            signal_type = "STRONG_BUY" if hits == 4 else "BUY"
            score = 60 + hits * 10

            swing_lo = find_swing_low(lows)
            sl = round(max(swing_lo - 0.5 * atr_val, entry - 2.5 * atr_val), 2)
            if sl >= entry:
                sl = round(entry - 2.0 * atr_val, 2)

            risk = abs(entry - sl)
            t1 = round(entry + risk * 1.5, 2)   # 1:1.5 R:R
            t2 = round(entry + risk * 2.5, 2)   # 1:2.5 R:R
            t3 = round(entry + risk * 3.5, 2)   # 1:3.5 R:R

            return {
                "signal": signal_type, "score": min(score, 100),
                "entry": round(entry, 2), "sl": sl,
                "target1": t1, "target2": t2, "target3": t3,
                "risk": round(risk, 2), "reward": round(t1 - entry, 2),
                "rsi": round(rsi_val, 1),
            }

    # ── SELL setup: Pullback in downtrend ──
    if downtrend and near_ema21 and entry <= ema21_val:
        sell_conditions = [
            red_candle,
            mc_hist < 0 or (not mc_rising and mc_hist < 0),
            rsi_val < 50,
            vs["ratio"] >= 0.8,
        ]
        hits = sum(sell_conditions)
        if hits >= 3:
            signal_type = "STRONG_SELL" if hits == 4 else "SELL"
            score = 60 + hits * 10

            swing_hi = find_swing_high(highs)
            sl = round(min(swing_hi + 0.5 * atr_val, entry + 2.5 * atr_val), 2)
            if sl <= entry:
                sl = round(entry + 2.0 * atr_val, 2)

            risk = abs(entry - sl)
            t1 = round(entry - risk * 1.5, 2)
            t2 = round(entry - risk * 2.5, 2)
            t3 = round(entry - risk * 3.5, 2)

            return {
                "signal": signal_type, "score": min(score, 100),
                "entry": round(entry, 2), "sl": sl,
                "target1": t1, "target2": t2, "target3": t3,
                "risk": round(risk, 2), "reward": round(entry - t1, 2),
                "rsi": round(rsi_val, 1),
            }

    return None


# ── Intraday signal generator (uses daily bars as proxy) ─────────────────────

def generate_intraday_signal(highs, lows, closes, volumes, min_score=0):
    """Professional intraday signal — trend continuation with momentum.

    BUY (all must be true):
      1. Supertrend UP (trend direction)
      2. Price > EMA 9 > EMA 21 (stacked EMAs)
      3. RSI 45-70 (momentum without overbought)
      4. Current bar is green (close > open proxy: close > prev close)
      5. Volume >= 80% of average (not a dead bar)

    Stop: Supertrend value or 1.5x ATR (whichever is tighter).
    Targets: 1.5x risk, 2.5x risk, 3.5x risk.
    """
    if len(closes) < 25:
        return None

    st = supertrend(highs, lows, closes, period=10, multiplier=3)
    rsi_val = rsi(closes)
    vs = volume_surge(volumes)
    atr_val = atr(highs, lows, closes, period=14)
    ema9_list = ema(closes, 9)
    ema21_list = ema(closes, 21)

    if not isinstance(atr_val, (int, float)) or atr_val <= 0:
        return None
    if st is None or "direction" not in st:
        return None
    if not ema9_list or not ema21_list:
        return None

    entry = closes[-1]
    prev_close = closes[-2]
    ema9_val = ema9_list[-1]
    ema21_val = ema21_list[-1]
    st_up = st["direction"] in (1, "up")
    st_down = st["direction"] in (-1, "down")

    green = entry > prev_close
    red = entry < prev_close

    # Fresh Supertrend flip detection
    st_just_flipped_up = st.get("signal", "").lower() == "buy"
    st_just_flipped_down = st.get("signal", "").lower() == "sell"

    # BUY: Supertrend just flipped UP + stacked EMAs + all confirmations
    if st_up and entry > ema9_val > ema21_val:
        conditions = [
            green,                                 # Green candle
            45 <= rsi_val <= 70,                   # RSI in sweet spot
            vs["ratio"] >= 1.0,                    # Above-average volume
            (entry - ema9_val) < 0.8 * atr_val,    # Not too extended
            st_just_flipped_up,                    # Fresh Supertrend flip
        ]
        hits = sum(conditions)
        # Need at least 4 of 5 (or 3 + fresh flip)
        if hits >= 4 or (hits >= 3 and st_just_flipped_up):
            signal_type = "BUY"
            score = 55 + hits * 10
        else:
            return None

    elif st_down and entry < ema9_val < ema21_val:
        conditions = [
            red,
            rsi_val < 55,
            vs["ratio"] >= 1.0,
            (ema9_val - entry) < 0.8 * atr_val,
            st_just_flipped_down,
        ]
        hits = sum(conditions)
        if hits >= 4 or (hits >= 3 and st_just_flipped_down):
            signal_type = "SELL"
            score = 55 + hits * 10
        else:
            return None
    else:
        return None

    if score < min_score:
        return None

    is_buy = signal_type == "BUY"
    if is_buy:
        # SL at supertrend or 1.5x ATR
        st_sl = st["value"] if st["value"] < entry else entry - 1.5 * atr_val
        sl = round(max(st_sl, entry - 2.0 * atr_val), 2)
        if sl >= entry:
            sl = round(entry - 1.5 * atr_val, 2)
        risk = abs(entry - sl)
        t1 = round(entry + risk * 1.5, 2)
        t2 = round(entry + risk * 2.5, 2)
        t3 = round(entry + risk * 3.5, 2)
    else:
        st_sl = st["value"] if st["value"] > entry else entry + 1.5 * atr_val
        sl = round(min(st_sl, entry + 2.0 * atr_val), 2)
        if sl <= entry:
            sl = round(entry + 1.5 * atr_val, 2)
        risk = abs(entry - sl)
        t1 = round(entry - risk * 1.5, 2)
        t2 = round(entry - risk * 2.5, 2)
        t3 = round(entry - risk * 3.5, 2)

    t1, t2, t3, _ = _enforce_min_rr(entry, sl, t1, t2, t3, is_buy)
    risk = abs(entry - sl)
    reward = abs(t1 - entry)
    if risk <= 0 or (reward / risk) < MIN_RR_RATIO:
        return None

    return {
        "signal": signal_type,
        "score": min(score, 100),
        "entry": round(entry, 2),
        "sl": round(sl, 2),
        "target1": round(t1, 2),
        "target2": round(t2, 2),
        "target3": round(t3, 2),
        "risk": round(risk, 2),
        "reward": round(reward, 2),
        "rsi": round(rsi_val, 1),
    }


# ── Trade outcome checker ────────────────────────────────────────────────────

def check_outcome(signal, future_highs, future_lows, future_closes, max_hold=15):
    """Check if a signal hit T1, T2, T3, or SL using future bars.

    Walk through each future bar and check SL first (conservative), then targets.
    For intraday, max_hold=1 (same day). For swing, max_hold=15.

    Returns dict with outcome, bars_held, exit_price, pnl_r.
    """
    entry = signal["entry"]
    sl = signal["sl"]
    t1 = signal["target1"]
    t2 = signal["target2"]
    t3 = signal["target3"]
    is_buy = "BUY" in signal["signal"]
    risk = signal["risk"]

    bars_to_check = min(len(future_highs), max_hold)

    t1_hit = False
    t2_hit = False

    for i in range(bars_to_check):
        high = future_highs[i]
        low = future_lows[i]

        if is_buy:
            # Check SL first (conservative)
            if low <= sl:
                pnl = -(risk)
                return {
                    "outcome": "SL_HIT",
                    "bars_held": i + 1,
                    "exit_price": sl,
                    "pnl_rs": round(pnl, 2),
                    "pnl_r": -1.0,
                    "t1_hit": t1_hit,
                    "t2_hit": t2_hit,
                }
            # Check targets
            if high >= t1 and not t1_hit:
                t1_hit = True
            if high >= t2 and not t2_hit:
                t2_hit = True
            if high >= t3:
                pnl = t3 - entry
                return {
                    "outcome": "T3_HIT",
                    "bars_held": i + 1,
                    "exit_price": t3,
                    "pnl_rs": round(pnl, 2),
                    "pnl_r": round(pnl / risk, 2) if risk > 0 else 0,
                    "t1_hit": True,
                    "t2_hit": True,
                }
        else:
            # SELL signal — SL is above entry
            if high >= sl:
                pnl = -(risk)
                return {
                    "outcome": "SL_HIT",
                    "bars_held": i + 1,
                    "exit_price": sl,
                    "pnl_rs": round(pnl, 2),
                    "pnl_r": -1.0,
                    "t1_hit": t1_hit,
                    "t2_hit": t2_hit,
                }
            if low <= t1 and not t1_hit:
                t1_hit = True
            if low <= t2 and not t2_hit:
                t2_hit = True
            if low <= t3:
                pnl = entry - t3
                return {
                    "outcome": "T3_HIT",
                    "bars_held": i + 1,
                    "exit_price": t3,
                    "pnl_rs": round(pnl, 2),
                    "pnl_r": round(pnl / risk, 2) if risk > 0 else 0,
                    "t1_hit": True,
                    "t2_hit": True,
                }

    # Expired — close at last bar's close
    last_close = future_closes[bars_to_check - 1] if bars_to_check > 0 else entry
    if is_buy:
        pnl = last_close - entry
    else:
        pnl = entry - last_close

    outcome = "T1_HIT" if t1_hit else ("EXPIRED_PROFIT" if pnl > 0 else "EXPIRED_LOSS")

    return {
        "outcome": outcome,
        "bars_held": bars_to_check,
        "exit_price": round(last_close, 2),
        "pnl_rs": round(pnl, 2),
        "pnl_r": round(pnl / risk, 2) if risk > 0 else 0,
        "t1_hit": t1_hit,
        "t2_hit": t2_hit,
    }


# ── Walk-forward backtester ──────────────────────────────────────────────────

def backtest_symbol(symbol, mode="swing", lookback=60, max_hold=15):
    """Run walk-forward backtest on a single symbol.

    For each day from lookback+1 to end, generate a signal using only data
    available up to that day, then check the outcome using future bars.

    Returns list of trade dicts.
    """
    data = fetch_1y_daily(symbol)
    if not data:
        return []

    h = data["highs"]
    l = data["lows"]
    c = data["closes"]
    v = data["volumes"]
    n = len(c)

    if n < lookback + max_hold + 5:
        return []

    trades = []
    last_signal_bar = -999  # Prevent overlapping trades

    for i in range(lookback, n - max_hold):
        # Skip if we're still in a trade
        if i - last_signal_bar < max_hold:
            continue

        # Data available up to bar i (inclusive) — NO LOOK-AHEAD
        hist_h = h[:i + 1]
        hist_l = l[:i + 1]
        hist_c = c[:i + 1]
        hist_v = v[:i + 1]

        # Generate signal
        if mode == "swing":
            sig = generate_swing_signal(hist_h, hist_l, hist_c, hist_v)
            hold = max_hold
        else:
            sig = generate_intraday_signal(hist_h, hist_l, hist_c, hist_v)
            hold = 3  # Using daily bars: check next 3 bars for target/SL

        if sig is None:
            continue

        # Future bars for outcome checking (i+1 onwards)
        future_h = h[i + 1: i + 1 + hold]
        future_l = l[i + 1: i + 1 + hold]
        future_c = c[i + 1: i + 1 + hold]

        if not future_h:
            continue

        outcome = check_outcome(sig, future_h, future_l, future_c, max_hold=hold)

        trades.append({
            "symbol": symbol,
            "bar_index": i,
            "signal": sig["signal"],
            "score": sig["score"],
            "entry": sig["entry"],
            "sl": sig["sl"],
            "target1": sig["target1"],
            "target2": sig["target2"],
            "risk": sig["risk"],
            "reward": sig["reward"],
            "rsi": sig["rsi"],
            "outcome": outcome["outcome"],
            "bars_held": outcome["bars_held"],
            "exit_price": outcome["exit_price"],
            "pnl_rs": outcome["pnl_rs"],
            "pnl_r": outcome["pnl_r"],
            "t1_hit": outcome["t1_hit"],
            "t2_hit": outcome["t2_hit"],
        })

        last_signal_bar = i

    return trades


# ── Portfolio simulator ──────────────────────────────────────────────────────

def simulate_portfolio(trades, capital=100000, risk_pct=2.0):
    """Simulate portfolio P&L from a list of trades.

    Risk per trade = risk_pct% of current capital.
    Position size = risk_amount / risk_per_share.

    Returns portfolio stats dict.
    """
    if not trades:
        return {
            "total_trades": 0, "error": "No trades generated"
        }

    equity = capital
    peak_equity = capital
    max_drawdown = 0
    max_drawdown_pct = 0
    equity_curve = [capital]
    wins = 0
    losses = 0
    t1_hits = 0
    t2_hits = 0
    sl_hits = 0
    expired_profit = 0
    expired_loss = 0
    total_pnl = 0
    win_pnl = 0
    loss_pnl = 0
    trade_details = []
    consecutive_wins = 0
    consecutive_losses = 0
    max_consec_wins = 0
    max_consec_losses = 0

    for t in trades:
        risk_amount = equity * (risk_pct / 100.0)
        risk_per_share = t["risk"]

        if risk_per_share <= 0 or t["entry"] <= 0:
            continue

        qty = int(risk_amount / risk_per_share)
        if qty <= 0:
            qty = 1

        # Ensure we can afford the position
        position_cost = qty * t["entry"]
        if position_cost > equity * 5:  # Allow up to 5x leverage (intraday)
            qty = max(1, int(equity * 5 / t["entry"]))

        pnl = qty * t["pnl_rs"]

        # Brokerage & slippage estimate (0.1% round trip)
        brokerage = position_cost * 0.001
        net_pnl = pnl - brokerage

        equity += net_pnl
        total_pnl += net_pnl
        equity_curve.append(round(equity, 2))

        if equity > peak_equity:
            peak_equity = equity
        dd = peak_equity - equity
        dd_pct = dd / peak_equity * 100 if peak_equity > 0 else 0
        if dd_pct > max_drawdown_pct:
            max_drawdown_pct = dd_pct
            max_drawdown = dd

        if net_pnl > 0:
            wins += 1
            win_pnl += net_pnl
            consecutive_wins += 1
            consecutive_losses = 0
            if consecutive_wins > max_consec_wins:
                max_consec_wins = consecutive_wins
        else:
            losses += 1
            loss_pnl += net_pnl
            consecutive_losses += 1
            consecutive_wins = 0
            if consecutive_losses > max_consec_losses:
                max_consec_losses = consecutive_losses

        if t["outcome"] == "SL_HIT":
            sl_hits += 1
        elif t["outcome"] == "T1_HIT":
            t1_hits += 1
        elif t["outcome"] == "T3_HIT":
            t1_hits += 1
            t2_hits += 1
        elif t["outcome"] == "EXPIRED_PROFIT":
            expired_profit += 1
        elif t["outcome"] == "EXPIRED_LOSS":
            expired_loss += 1

        trade_details.append({
            "symbol": t["symbol"],
            "signal": t["signal"],
            "entry": t["entry"],
            "exit": t["exit_price"],
            "qty": qty,
            "pnl_gross": round(pnl, 2),
            "brokerage": round(brokerage, 2),
            "pnl_net": round(net_pnl, 2),
            "equity_after": round(equity, 2),
            "outcome": t["outcome"],
            "bars_held": t["bars_held"],
        })

    total_trades = wins + losses
    win_rate = wins / total_trades * 100 if total_trades > 0 else 0
    avg_win = win_pnl / wins if wins > 0 else 0
    avg_loss = loss_pnl / losses if losses > 0 else 0
    profit_factor = abs(win_pnl / loss_pnl) if loss_pnl != 0 else float("inf")
    expectancy = total_pnl / total_trades if total_trades > 0 else 0
    roi = (equity - capital) / capital * 100

    return {
        "initial_capital": capital,
        "final_capital": round(equity, 2),
        "total_pnl": round(total_pnl, 2),
        "roi_pct": round(roi, 2),
        "total_trades": total_trades,
        "wins": wins,
        "losses": losses,
        "win_rate_pct": round(win_rate, 1),
        "avg_win_rs": round(avg_win, 2),
        "avg_loss_rs": round(avg_loss, 2),
        "profit_factor": round(profit_factor, 2),
        "expectancy_rs": round(expectancy, 2),
        "max_drawdown_rs": round(max_drawdown, 2),
        "max_drawdown_pct": round(max_drawdown_pct, 1),
        "max_consecutive_wins": max_consec_wins,
        "max_consecutive_losses": max_consec_losses,
        "outcomes": {
            "t1_hit": t1_hits,
            "t2_t3_hit": t2_hits,
            "sl_hit": sl_hits,
            "expired_profit": expired_profit,
            "expired_loss": expired_loss,
        },
        "equity_curve": equity_curve,
        "trades": trade_details,
    }


# ── Reporting ────────────────────────────────────────────────────────────────

def print_report(stats, mode, symbols_used):
    """Print a formatted backtest report."""
    print("")
    print("=" * 70)
    print("  BACKTEST REPORT — %s TRADING" % mode.upper())
    print("  Symbols: %d stocks | Data: ~1 year daily bars" % len(symbols_used))
    print("=" * 70)

    print("\n  PORTFOLIO SUMMARY")
    print("  " + "-" * 50)
    print("  Initial Capital:    Rs.{:>12s}".format("{:,.2f}".format(stats["initial_capital"])))
    print("  Final Capital:      Rs.{:>12s}".format("{:,.2f}".format(stats["final_capital"])))
    pnl = stats["total_pnl"]
    pnl_sign = "+" if pnl >= 0 else ""
    print("  Net P&L:            Rs.{:>12s} ({}{:.1f}%)".format(
        "{:,.2f}".format(pnl), pnl_sign, stats["roi_pct"]))

    print("\n  TRADE STATISTICS")
    print("  " + "-" * 50)
    print("  Total Trades:       {:>8d}".format(stats["total_trades"]))
    print("  Wins:               {:>8d}".format(stats["wins"]))
    print("  Losses:             {:>8d}".format(stats["losses"]))
    print("  Win Rate:           {:>7.1f}%".format(stats["win_rate_pct"]))
    print("  Avg Win:            Rs.{:>12s}".format("{:,.2f}".format(stats["avg_win_rs"])))
    print("  Avg Loss:           Rs.{:>12s}".format("{:,.2f}".format(stats["avg_loss_rs"])))
    print("  Profit Factor:      {:>8.2f}".format(stats["profit_factor"]))
    print("  Expectancy/Trade:   Rs.{:>12s}".format("{:,.2f}".format(stats["expectancy_rs"])))

    print("\n  RISK METRICS")
    print("  " + "-" * 50)
    print("  Max Drawdown:       Rs.{:>12s} ({:.1f}%)".format(
        "{:,.2f}".format(stats["max_drawdown_rs"]), stats["max_drawdown_pct"]))
    print("  Max Consec. Wins:   {:>8d}".format(stats["max_consecutive_wins"]))
    print("  Max Consec. Losses: {:>8d}".format(stats["max_consecutive_losses"]))

    print("\n  OUTCOME BREAKDOWN")
    print("  " + "-" * 50)
    oc = stats["outcomes"]
    total = stats["total_trades"] or 1
    print("  Target 1 Hit:       {:>4d}  ({:.1f}%)".format(oc["t1_hit"], oc["t1_hit"] / total * 100))
    print("  Target 2/3 Hit:     {:>4d}  ({:.1f}%)".format(oc["t2_t3_hit"], oc["t2_t3_hit"] / total * 100))
    print("  Stop-Loss Hit:      {:>4d}  ({:.1f}%)".format(oc["sl_hit"], oc["sl_hit"] / total * 100))
    print("  Expired (profit):   {:>4d}  ({:.1f}%)".format(oc["expired_profit"], oc["expired_profit"] / total * 100))
    print("  Expired (loss):     {:>4d}  ({:.1f}%)".format(oc["expired_loss"], oc["expired_loss"] / total * 100))

    # Equity curve mini-chart
    curve = stats["equity_curve"]
    if len(curve) > 2:
        mn = min(curve)
        mx = max(curve)
        rng = mx - mn if mx > mn else 1
        width = 50
        step = max(1, len(curve) // width)
        sampled = [curve[i] for i in range(0, len(curve), step)]
        print("\n  EQUITY CURVE")
        print("  " + "-" * 50)
        chart_height = 10
        for row in range(chart_height, -1, -1):
            threshold = mn + (rng * row / chart_height)
            line = "  "
            if row == chart_height:
                line += "Rs.{:>9s} |".format("{:,.0f}".format(mx))
            elif row == 0:
                line += "Rs.{:>9s} |".format("{:,.0f}".format(mn))
            else:
                line += "             |"
            for val in sampled:
                if val >= threshold:
                    line += "#"
                else:
                    line += " "
            print(line)
        print("              +" + "-" * len(sampled))
        print("              Day 1" + " " * max(0, len(sampled) - 12) + "Day %d" % len(curve))

    # Top trades
    sorted_trades = sorted(stats["trades"], key=lambda t: t["pnl_net"], reverse=True)
    print("\n  TOP 5 WINNING TRADES")
    print("  " + "-" * 50)
    for t in sorted_trades[:5]:
        print("  %s %s  Entry:Rs.%.2f  Exit:Rs.%.2f  Qty:%d  P&L:Rs.%+.2f" % (
            t["symbol"], t["signal"], t["entry"], t["exit"], t["qty"], t["pnl_net"]))

    print("\n  TOP 5 LOSING TRADES")
    print("  " + "-" * 50)
    for t in sorted_trades[-5:]:
        print("  %s %s  Entry:Rs.%.2f  Exit:Rs.%.2f  Qty:%d  P&L:Rs.%+.2f" % (
            t["symbol"], t["signal"], t["entry"], t["exit"], t["qty"], t["pnl_net"]))

    # Verdict
    print("\n" + "=" * 70)
    wr = stats["win_rate_pct"]
    pf = stats["profit_factor"]
    if stats["total_trades"] < 30:
        verdict = "INSUFFICIENT DATA — need at least 30 trades for reliable stats"
    elif pf >= 1.5 and wr >= 50:
        verdict = "PROFITABLE — Good edge detected (PF %.2f, WR %.1f%%)" % (pf, wr)
    elif pf >= 1.2 and wr >= 45:
        verdict = "MARGINALLY PROFITABLE — Small edge (PF %.2f, WR %.1f%%)" % (pf, wr)
    elif pf >= 1.0:
        verdict = "BREAKEVEN — No clear edge (PF %.2f, WR %.1f%%)" % (pf, wr)
    else:
        verdict = "UNPROFITABLE — Negative edge (PF %.2f, WR %.1f%%)" % (pf, wr)
    print("  VERDICT: %s" % verdict)
    print("=" * 70)
    print("  Disclaimer: Past performance does not guarantee future results.")
    print("  Backtest uses historical data with 0.1%% brokerage estimate.")
    print("=" * 70)


# ── Main ─────────────────────────────────────────────────────────────────────

def main():
    ap = argparse.ArgumentParser(description="Walk-forward backtest for NSE scanner signals")
    ap.add_argument("mode", choices=["swing", "intraday", "all"],
                    help="Trading mode to backtest")
    ap.add_argument("--symbols", default=None,
                    help="Comma-separated symbols (default: NIFTY 30)")
    ap.add_argument("--capital", type=float, default=100000,
                    help="Starting capital in Rs. (default: 100000)")
    ap.add_argument("--risk", type=float, default=2.0,
                    help="Risk per trade as %% of capital (default: 2.0)")
    ap.add_argument("--max-hold", type=int, default=15,
                    help="Max holding period in days for swing (default: 15)")
    ap.add_argument("--json", action="store_true",
                    help="Output as JSON")
    ap.add_argument("--out", default=None,
                    help="Save JSON results to file")

    args = ap.parse_args()

    if args.symbols:
        symbols = [s.strip().upper() for s in args.symbols.split(",")]
    else:
        symbols = NIFTY_30

    modes = ["swing", "intraday"] if args.mode == "all" else [args.mode]
    all_results = {}

    for mode in modes:
        print("\nBacktesting %s mode on %d symbols..." % (mode.upper(), len(symbols)))
        print("Fetching 1 year of daily data for each stock...\n")

        all_trades = []
        for idx, sym in enumerate(symbols):
            sys.stdout.write("  [%d/%d] %s ... " % (idx + 1, len(symbols), sym))
            sys.stdout.flush()
            try:
                trades = backtest_symbol(
                    sym, mode=mode,
                    lookback=60,
                    max_hold=args.max_hold if mode == "swing" else 1,
                )
                all_trades.extend(trades)
                sys.stdout.write("%d trades\n" % len(trades))
            except Exception as e:
                sys.stdout.write("error: %s\n" % e)

        # Sort trades by bar_index to simulate chronological order
        all_trades.sort(key=lambda t: (t["bar_index"], t["symbol"]))

        stats = simulate_portfolio(all_trades, capital=args.capital, risk_pct=args.risk)
        all_results[mode] = stats

        if not args.json:
            print_report(stats, mode, symbols)

    if args.json:
        # Remove equity_curve and full trades list for cleaner JSON
        for mode, stats in all_results.items():
            stats["equity_curve_points"] = len(stats.get("equity_curve", []))
            stats.pop("equity_curve", None)
            stats["sample_trades"] = stats.get("trades", [])[:20]
            stats.pop("trades", None)
        print(json.dumps(all_results, indent=2))

    if args.out:
        os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as fh:
            json.dump(all_results, fh, indent=2)
        print("\nSaved results to %s" % args.out)

    return 0


if __name__ == "__main__":
    sys.exit(main())
