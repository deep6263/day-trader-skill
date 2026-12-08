#!/usr/bin/env python3
"""
Enhanced Indian Market Analysis for NSE Stocks
VWAP, Support/Resistance, Pivot Points, and Sector Rotation Tracker.

Usage:
    python india_enhanced.py vwap RELIANCE          # VWAP for a stock
    python india_enhanced.py levels RELIANCE        # support/resistance + pivot points
    python india_enhanced.py sectors                # sector rotation ranking (5 days)
    python india_enhanced.py sectors --days 10      # custom period

All commands support --json for machine-readable output.
NSE stocks use Yahoo Finance with .NS suffix.
"""

import argparse
import json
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

# ── NIFTY Sector Indices (Yahoo symbols) ─────────────────────────────────────

SECTORS = {
    "NIFTY IT": "^CNXIT",
    "NIFTY Bank": "^NSEBANK",
    "NIFTY Pharma": "^CNXPHARMA",
    "NIFTY Metal": "^CNXMETAL",
    "NIFTY Auto": "^CNXAUTO",
    "NIFTY FMCG": "^CNXFMCG",
    "NIFTY Realty": "^CNXREALTY",
    "NIFTY Energy": "^CNXENERGY",
    "NIFTY Infra": "^CNXINFRA",
    "NIFTY PSE": "^CNXPSE",
    "NIFTY Media": "^CNXMEDIA",
    "NIFTY 50": "^NSEI",
}

# ── Stock-to-Sector Mapping ─────────────────────────────────────────────────

STOCK_SECTOR = {}

_SECTOR_LISTS = {
    "NIFTY IT": [
        "INFY", "TCS", "WIPRO", "HCLTECH", "TECHM", "LTIM",
        "MPHASIS", "COFORGE", "PERSISTENT",
    ],
    "NIFTY Bank": [
        "HDFCBANK", "ICICIBANK", "SBIN", "KOTAKBANK", "AXISBANK",
        "INDUSINDBK", "BANKBARODA", "PNB", "FEDERALBNK", "IDFCFIRSTB",
    ],
    "NIFTY Pharma": [
        "SUNPHARMA", "DRREDDY", "CIPLA", "DIVISLAB", "BIOCON",
        "LUPIN", "AUROPHARMA", "IPCALAB", "ALKEM", "TORNTPHARM",
    ],
    "NIFTY Auto": [
        "MARUTI", "TATAMOTORS", "M&M", "BAJAJ-AUTO", "HEROMOTOCO",
        "EICHERMOT", "TVSMOTOR", "ASHOKLEY",
    ],
    "NIFTY FMCG": [
        "HINDUNILVR", "ITC", "NESTLEIND", "BRITANNIA", "DABUR",
        "GODREJCP", "COLPAL", "MARICO", "TATACONSUM", "VBL",
    ],
    "NIFTY Metal": [
        "TATASTEEL", "JSWSTEEL", "HINDALCO", "VEDL", "SAIL",
        "COALINDIA", "NMDC",
    ],
    "NIFTY Energy": [
        "RELIANCE", "ONGC", "BPCL", "HINDPETRO", "IOC", "GAIL",
        "PETRONET", "IGL", "MGL", "NTPC", "POWERGRID", "TATAPOWER",
        "NHPC",
    ],
    "NIFTY Realty": [
        "DLF", "GODREJPROP", "OBEROIRLTY", "PRESTIGE", "BRIGADE",
    ],
    "Financial": [
        "BAJFINANCE", "BAJAJFINSV", "CHOLAFIN", "MUTHOOTFIN",
        "MANAPPURAM", "SBICARD", "SHRIRAMFIN", "PFC", "RECLTD", "IRFC",
    ],
    "NIFTY Infra": [
        "LT", "ADANIPORTS", "ADANIENT", "SIEMENS", "ABB", "HAL",
        "BEL", "IRCTC",
    ],
    "Telecom": [
        "BHARTIARTL", "IDEA",
    ],
    "Consumer": [
        "TITAN", "TRENT", "DMART", "PAGEIND", "ZOMATO", "NAUKRI",
        "POLICYBZR",
    ],
}

for _sector, _stocks in _SECTOR_LISTS.items():
    for _sym in _stocks:
        STOCK_SECTOR[_sym] = _sector


# ── Yahoo Finance helpers (same pattern as india_market.py) ──────────────────

def _nse_symbol(sym):
    """Add .NS suffix for Yahoo Finance if not already present."""
    s = sym.strip().upper()
    if s.endswith(".NS") or s.endswith(".BO"):
        return s
    return s + ".NS"


def _strip_suffix(sym):
    """Remove .NS or .BO suffix for display."""
    s = sym.strip().upper()
    if s.endswith(".NS") or s.endswith(".BO"):
        return s[:-3]
    return s


def _fetch(url):
    """Fetch URL with user-agent and retry on 429."""
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        if e.code == 429:
            time.sleep(BACKOFF)
            try:
                with urllib.request.urlopen(req, timeout=30) as r:
                    return r.read()
            except Exception:
                pass
        raise


def _yahoo_chart(symbol, interval="5m", rng="1d"):
    """Fetch Yahoo v8 chart data for a single symbol.

    Returns the parsed JSON or None on failure.
    """
    for host in YAHOO_HOSTS:
        url = (
            "%s/v8/finance/chart/%s?range=%s&interval=%s&includePrePost=false"
            % (host, symbol, rng, interval)
        )
        try:
            data = _fetch(url)
            return json.loads(data)
        except Exception:
            continue
    return None


def _extract_chart_arrays(chart_json):
    """Pull timestamps, OHLCV arrays from a Yahoo chart response.

    Returns (timestamps, opens, highs, lows, closes, volumes) or raises
    ValueError if the response is malformed.
    """
    if not chart_json or "chart" not in chart_json:
        raise ValueError("empty or invalid chart response")
    result = (chart_json["chart"].get("result") or [None])[0]
    if not result or not result.get("timestamp"):
        raise ValueError("no chart data in response")
    ts = result["timestamp"]
    q = result["indicators"]["quote"][0]
    opens = q.get("open", [])
    highs = q.get("high", [])
    lows = q.get("low", [])
    closes = q.get("close", [])
    volumes = q.get("volume", [])
    return ts, opens, highs, lows, closes, volumes


def _safe_floats(arr):
    """Replace None with 0.0 in a list of numbers."""
    return [float(v) if v is not None else 0.0 for v in arr]


# ═════════════════════════════════════════════════════════════════════════════
# MODULE 1 : VWAP Calculator
# ═════════════════════════════════════════════════════════════════════════════

def calculate_vwap(timestamps, highs, lows, closes, volumes):
    """Calculate cumulative VWAP from bar data.

    VWAP = cumulative(typical_price * volume) / cumulative(volume)
    where typical_price = (High + Low + Close) / 3

    Parameters
    ----------
    timestamps : list[int]   - Unix timestamps (used only for alignment)
    highs      : list[float] - High prices per bar
    lows       : list[float] - Low prices per bar
    closes     : list[float] - Close prices per bar
    volumes    : list[int]   - Volume per bar

    Returns
    -------
    list[float] - Cumulative VWAP value for each bar. Entries where
                  cumulative volume is zero are set to 0.0.
    """
    n = min(len(highs), len(lows), len(closes), len(volumes))
    cum_tp_vol = 0.0
    cum_vol = 0
    vwap_values = []

    for i in range(n):
        h = float(highs[i]) if highs[i] is not None else 0.0
        lo = float(lows[i]) if lows[i] is not None else 0.0
        c = float(closes[i]) if closes[i] is not None else 0.0
        v = int(volumes[i]) if volumes[i] is not None else 0

        typical = (h + lo + c) / 3.0
        cum_tp_vol += typical * v
        cum_vol += v

        if cum_vol > 0:
            vwap_values.append(round(cum_tp_vol / cum_vol, 2))
        else:
            vwap_values.append(0.0)

    return vwap_values


def vwap_signal(current_price, vwap_value):
    """Return 'above_vwap' or 'below_vwap' based on price vs VWAP.

    Parameters
    ----------
    current_price : float
    vwap_value    : float

    Returns
    -------
    str - 'above_vwap' or 'below_vwap'
    """
    if current_price >= vwap_value:
        return "above_vwap"
    return "below_vwap"


# ═════════════════════════════════════════════════════════════════════════════
# MODULE 2 : Support / Resistance Levels
# ═════════════════════════════════════════════════════════════════════════════

def find_support_resistance(closes, highs, lows, window=20):
    """Identify support and resistance levels from price bars.

    A bar's *high* is a resistance candidate if it is the highest high
    within ``window`` bars on both sides.  A bar's *low* is a support
    candidate if it is the lowest low within ``window`` bars on both sides.

    Nearby levels (within 0.5% of each other) are clustered into zones
    and represented by their average.

    Parameters
    ----------
    closes : list[float]
    highs  : list[float]
    lows   : list[float]
    window : int  - look-back/look-ahead window (default 20)

    Returns
    -------
    dict  - {'support': [float, ...], 'resistance': [float, ...]}
            each list sorted ascending.
    """
    n = min(len(closes), len(highs), len(lows))
    h = _safe_floats(highs[:n])
    lo = _safe_floats(lows[:n])

    resistance_raw = []
    support_raw = []

    for i in range(window, n - window):
        # Resistance: bar high is highest in the window on both sides
        left_max = max(h[i - window : i])
        right_max = max(h[i + 1 : i + window + 1])
        if h[i] >= left_max and h[i] >= right_max and h[i] > 0:
            resistance_raw.append(h[i])

        # Support: bar low is lowest in the window on both sides
        left_min = min(lo[i - window : i])
        right_min = min(lo[i + 1 : i + window + 1])
        if lo[i] <= left_min and lo[i] <= right_min and lo[i] > 0:
            support_raw.append(lo[i])

    resistance = _cluster_levels(resistance_raw)
    support = _cluster_levels(support_raw)

    return {"support": support, "resistance": resistance}


def _cluster_levels(levels, threshold_pct=0.5):
    """Cluster nearby price levels within *threshold_pct* % of each other.

    Returns a sorted list of zone averages.
    """
    if not levels:
        return []
    levels = sorted(levels)
    clusters = [[levels[0]]]

    for lvl in levels[1:]:
        cluster_avg = sum(clusters[-1]) / len(clusters[-1])
        if abs(lvl - cluster_avg) / cluster_avg * 100 <= threshold_pct:
            clusters[-1].append(lvl)
        else:
            clusters.append([lvl])

    return [round(sum(c) / len(c), 2) for c in clusters]


def pivot_points(high, low, close):
    """Calculate classic pivot point levels.

    Parameters
    ----------
    high  : float - previous session high
    low   : float - previous session low
    close : float - previous session close

    Returns
    -------
    dict with keys PP, R1, R2, R3, S1, S2, S3 (all rounded to 2 decimals).
    """
    h, lo, c = float(high), float(low), float(close)
    pp = (h + lo + c) / 3.0
    r1 = 2 * pp - lo
    s1 = 2 * pp - h
    r2 = pp + (h - lo)
    s2 = pp - (h - lo)
    r3 = h + 2 * (pp - lo)
    s3 = lo - 2 * (h - pp)
    return {
        "PP": round(pp, 2),
        "R1": round(r1, 2),
        "R2": round(r2, 2),
        "R3": round(r3, 2),
        "S1": round(s1, 2),
        "S2": round(s2, 2),
        "S3": round(s3, 2),
    }


# ═════════════════════════════════════════════════════════════════════════════
# MODULE 3 : Sector Rotation Tracker
# ═════════════════════════════════════════════════════════════════════════════

def sector_for_stock(symbol):
    """Return the primary sector name for an NSE stock.

    Parameters
    ----------
    symbol : str - NSE stock symbol (without .NS suffix)

    Returns
    -------
    str - sector name, or 'Unknown' if not mapped.
    """
    sym = symbol.strip().upper()
    if sym.endswith(".NS") or sym.endswith(".BO"):
        sym = sym[:-3]
    return STOCK_SECTOR.get(sym, "Unknown")


def fetch_sector_performance(days=5):
    """Fetch recent performance of NIFTY sector indices.

    Retrieves daily close data from Yahoo Finance for each sector index
    and computes the percentage change over the given number of trading
    days.

    Parameters
    ----------
    days : int - look-back period in trading days (default 5)

    Returns
    -------
    list[dict] - sorted strongest-first, each dict contains:
        name        : str   - sector name
        symbol      : str   - Yahoo symbol
        change_pct  : float - % change over the period
        last_close  : float - most recent close
        prev_close  : float - close at the start of the period
    """
    results = []

    for name, yahoo_sym in SECTORS.items():
        rng = "%dd" % max(days + 5, 10)  # fetch a few extra days as buffer
        chart = _yahoo_chart(yahoo_sym, interval="1d", rng=rng)
        time.sleep(PAUSE)

        if not chart or "chart" not in chart:
            results.append({
                "name": name,
                "symbol": yahoo_sym,
                "change_pct": None,
                "last_close": None,
                "prev_close": None,
                "error": "no data",
            })
            continue

        try:
            _, _, _, _, closes, _ = _extract_chart_arrays(chart)
        except ValueError:
            results.append({
                "name": name,
                "symbol": yahoo_sym,
                "change_pct": None,
                "last_close": None,
                "prev_close": None,
                "error": "parse error",
            })
            continue

        valid = [c for c in closes if c is not None]
        if len(valid) < 2:
            results.append({
                "name": name,
                "symbol": yahoo_sym,
                "change_pct": None,
                "last_close": None,
                "prev_close": None,
                "error": "insufficient data",
            })
            continue

        # Use up to `days` bars back from the end
        idx = max(0, len(valid) - days - 1)
        prev_close = valid[idx]
        last_close = valid[-1]
        change = (last_close - prev_close) / prev_close * 100 if prev_close else 0.0

        results.append({
            "name": name,
            "symbol": yahoo_sym,
            "change_pct": round(change, 2),
            "last_close": round(last_close, 2),
            "prev_close": round(prev_close, 2),
        })

    # Sort strongest first (None change pushed to the bottom)
    results.sort(key=lambda r: r.get("change_pct") if r.get("change_pct") is not None else -9999,
                 reverse=True)
    return results


# ═════════════════════════════════════════════════════════════════════════════
# CLI Commands
# ═════════════════════════════════════════════════════════════════════════════

def cmd_vwap(args):
    """Show intraday VWAP for a stock."""
    symbol = args.symbol.strip().upper()
    yahoo_sym = _nse_symbol(symbol)
    display = _strip_suffix(yahoo_sym)

    print("Fetching intraday 5-min data for %s ..." % display)
    chart = _yahoo_chart(yahoo_sym, interval="5m", rng="1d")

    if not chart:
        print("Error: could not fetch chart data for %s" % display, file=sys.stderr)
        return 1

    try:
        ts, opens, highs, lows, closes, volumes = _extract_chart_arrays(chart)
    except ValueError as e:
        print("Error: %s" % e, file=sys.stderr)
        return 1

    vwap_vals = calculate_vwap(ts, highs, lows, closes, volumes)

    if not vwap_vals:
        print("No VWAP data computed (no bars).", file=sys.stderr)
        return 1

    # Current price is the last valid close
    valid_closes = [c for c in closes if c is not None]
    current_price = valid_closes[-1] if valid_closes else 0.0
    current_vwap = vwap_vals[-1]
    signal = vwap_signal(current_price, current_vwap)

    meta = (chart["chart"].get("result") or [{}])[0].get("meta", {})
    stock_name = meta.get("longName") or meta.get("shortName") or display

    result = {
        "symbol": display,
        "name": stock_name,
        "current_price": round(current_price, 2),
        "vwap": current_vwap,
        "signal": signal,
        "bars": len(vwap_vals),
        "sector": sector_for_stock(display),
        "vwap_history": vwap_vals[-10:],  # last 10 values for context
    }

    if args.json:
        print(json.dumps(result, indent=2))
        return 0

    print()
    print("  Stock   : %s (%s)" % (display, stock_name))
    print("  Sector  : %s" % result["sector"])
    print("  Price   : Rs.%.2f" % current_price)
    print("  VWAP    : Rs.%.2f" % current_vwap)
    print("  Signal  : %s" % signal.replace("_", " ").upper())
    diff = current_price - current_vwap
    diff_pct = (diff / current_vwap * 100) if current_vwap else 0
    print("  Spread  : Rs.%.2f (%.2f%%)" % (diff, diff_pct))
    print("  Bars    : %d (5-min intervals)" % len(vwap_vals))

    # Show a mini table of the last few VWAP values
    print()
    show_n = min(10, len(vwap_vals))
    print("  Last %d VWAP values:" % show_n)
    start_idx = len(vwap_vals) - show_n
    for i in range(start_idx, len(vwap_vals)):
        bar_close = closes[i] if i < len(closes) and closes[i] is not None else 0.0
        marker = " <-- current" if i == len(vwap_vals) - 1 else ""
        print("    Bar %3d  Close Rs.%10.2f  VWAP Rs.%10.2f%s"
              % (i + 1, bar_close, vwap_vals[i], marker))

    print()
    return 0


def cmd_levels(args):
    """Show support/resistance levels and pivot points for a stock."""
    symbol = args.symbol.strip().upper()
    yahoo_sym = _nse_symbol(symbol)
    display = _strip_suffix(yahoo_sym)
    window = args.window

    # Fetch daily data for support/resistance analysis
    print("Fetching daily data for %s ..." % display)
    chart = _yahoo_chart(yahoo_sym, interval="1d", rng="6mo")

    if not chart:
        print("Error: could not fetch chart data for %s" % display, file=sys.stderr)
        return 1

    try:
        ts, opens, highs, lows, closes, volumes = _extract_chart_arrays(chart)
    except ValueError as e:
        print("Error: %s" % e, file=sys.stderr)
        return 1

    valid_c = [c for c in closes if c is not None]
    valid_h = [h for h in highs if h is not None]
    valid_l = [lo for lo in lows if lo is not None]

    if len(valid_c) < window * 2 + 1:
        print("Error: not enough data bars (%d) for window=%d" % (len(valid_c), window),
              file=sys.stderr)
        return 1

    levels = find_support_resistance(closes, highs, lows, window=window)

    # Pivot points from the most recent completed session
    last_h = valid_h[-1] if valid_h else 0
    last_l = valid_l[-1] if valid_l else 0
    last_c = valid_c[-1] if valid_c else 0
    pivots = pivot_points(last_h, last_l, last_c)

    meta = (chart["chart"].get("result") or [{}])[0].get("meta", {})
    stock_name = meta.get("longName") or meta.get("shortName") or display
    current_price = meta.get("regularMarketPrice") or last_c

    result = {
        "symbol": display,
        "name": stock_name,
        "current_price": round(float(current_price), 2),
        "sector": sector_for_stock(display),
        "support_levels": levels["support"],
        "resistance_levels": levels["resistance"],
        "pivot_points": pivots,
        "window": window,
        "bars_analyzed": len(valid_c),
    }

    if args.json:
        print(json.dumps(result, indent=2))
        return 0

    print()
    print("  Stock   : %s (%s)" % (display, stock_name))
    print("  Sector  : %s" % result["sector"])
    print("  Price   : Rs.%.2f" % result["current_price"])
    print("  Bars    : %d daily bars analysed (window=%d)" % (len(valid_c), window))

    # Support levels
    print()
    print("  Support Levels:")
    if levels["support"]:
        for lvl in sorted(levels["support"], reverse=True):
            dist = (current_price - lvl) / current_price * 100 if current_price else 0
            print("    Rs.%10.2f  (%.1f%% below current)" % (lvl, dist))
    else:
        print("    (none detected with window=%d)" % window)

    # Resistance levels
    print()
    print("  Resistance Levels:")
    if levels["resistance"]:
        for lvl in sorted(levels["resistance"]):
            dist = (lvl - current_price) / current_price * 100 if current_price else 0
            print("    Rs.%10.2f  (%.1f%% above current)" % (lvl, dist))
    else:
        print("    (none detected with window=%d)" % window)

    # Pivot points
    print()
    print("  Classic Pivot Points (from last session):")
    print("    Last session  H=Rs.%.2f  L=Rs.%.2f  C=Rs.%.2f" % (last_h, last_l, last_c))
    print()
    print("    R3 : Rs.%10.2f" % pivots["R3"])
    print("    R2 : Rs.%10.2f" % pivots["R2"])
    print("    R1 : Rs.%10.2f" % pivots["R1"])
    print("    PP : Rs.%10.2f  <-- Pivot" % pivots["PP"])
    print("    S1 : Rs.%10.2f" % pivots["S1"])
    print("    S2 : Rs.%10.2f" % pivots["S2"])
    print("    S3 : Rs.%10.2f" % pivots["S3"])
    print()

    return 0


def cmd_sectors(args):
    """Show sector rotation ranking."""
    days = args.days

    print("Fetching sector performance over %d trading days ..." % days)
    results = fetch_sector_performance(days=days)

    output = {
        "period_days": days,
        "sectors": results,
    }

    if args.json:
        print(json.dumps(output, indent=2))
        return 0

    print()
    print("  Sector Rotation Ranking (%d-day performance)" % days)
    print("  %s" % ("-" * 60))
    print("  %-20s %10s %12s %12s" % ("Sector", "Change %", "Last Close", "Prev Close"))
    print("  %s" % ("-" * 60))

    for r in results:
        if r.get("change_pct") is not None:
            arrow = "+" if r["change_pct"] >= 0 else ""
            print("  %-20s %9s%% %12s %12s" % (
                r["name"],
                "%s%.2f" % (arrow, r["change_pct"]),
                "Rs.%.2f" % r["last_close"] if r["last_close"] else "N/A",
                "Rs.%.2f" % r["prev_close"] if r["prev_close"] else "N/A",
            ))
        else:
            print("  %-20s %10s %12s %12s" % (
                r["name"], r.get("error", "error"), "N/A", "N/A",
            ))

    print("  %s" % ("-" * 60))

    # Show top movers
    valid = [r for r in results if r.get("change_pct") is not None]
    if valid:
        strongest = valid[0]
        weakest = valid[-1]
        print()
        print("  Strongest : %s (%+.2f%%)" % (strongest["name"], strongest["change_pct"]))
        print("  Weakest   : %s (%+.2f%%)" % (weakest["name"], weakest["change_pct"]))

    print()
    return 0


# ═════════════════════════════════════════════════════════════════════════════
# CLI Entry Point
# ═════════════════════════════════════════════════════════════════════════════

def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Enhanced Indian Market Analysis: VWAP, Support/Resistance, Sector Rotation (NSE)",
    )
    sub = ap.add_subparsers(dest="cmd")

    # ── vwap ─────────────────────────────────────────────────────────────────
    p_vwap = sub.add_parser("vwap", help="show VWAP for an NSE stock")
    p_vwap.add_argument("symbol", help="NSE stock symbol (e.g. RELIANCE)")
    p_vwap.add_argument("--json", action="store_true", help="output as JSON")

    # ── levels ───────────────────────────────────────────────────────────────
    p_levels = sub.add_parser("levels", help="support/resistance + pivot points")
    p_levels.add_argument("symbol", help="NSE stock symbol (e.g. RELIANCE)")
    p_levels.add_argument("--window", type=int, default=20,
                          help="look-back/look-ahead window for S/R detection (default 20)")
    p_levels.add_argument("--json", action="store_true", help="output as JSON")

    # ── sectors ──────────────────────────────────────────────────────────────
    p_sectors = sub.add_parser("sectors", help="sector rotation ranking")
    p_sectors.add_argument("--days", type=int, default=5,
                           help="look-back period in trading days (default 5)")
    p_sectors.add_argument("--json", action="store_true", help="output as JSON")

    a = ap.parse_args(argv)

    if not a.cmd:
        ap.print_help()
        return 1

    dispatch = {
        "vwap": cmd_vwap,
        "levels": cmd_levels,
        "sectors": cmd_sectors,
    }

    try:
        return dispatch[a.cmd](a)
    except KeyboardInterrupt:
        print("\nInterrupted.", file=sys.stderr)
        return 130
    except Exception as e:
        print("Error: %s" % e, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main() or 0)
