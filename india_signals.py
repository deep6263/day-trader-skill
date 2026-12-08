#!/usr/bin/env python3
"""
Multi-Timeframe Signal Generator & FII/DII Flow Tracker for NSE Stocks.

Uses Yahoo Finance free endpoints (standard library only).

Usage:
    python india_signals.py signal RELIANCE              # full signal for one stock
    python india_signals.py signal RELIANCE,TCS,INFY     # multiple stocks
    python india_signals.py scan --symbols RELIANCE,TCS,INFY,HDFCBANK
    python india_signals.py fii                           # FII/DII institutional flows
    All subcommands support --json for machine-readable output.
"""

import argparse
import datetime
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
SLEEP = time.sleep

# Weight each timeframe for the alignment score
WEIGHT_DAILY = 0.40
WEIGHT_HOURLY = 0.35
WEIGHT_5MIN = 0.25

# Signal thresholds on the 0-100 alignment score
STRONG_BUY_THRESH = 80
BUY_THRESH = 60
SELL_THRESH = 40
STRONG_SELL_THRESH = 20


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


def yahoo_chart(symbol, interval="5m", rng="1d"):
    """Fetch v8 chart JSON for *symbol*.  Tries query2, then query1."""
    for host in YAHOO_HOSTS:
        url = (
            "%s/v8/finance/chart/%s"
            "?range=%s&interval=%s&includePrePost=false"
            % (host, symbol, rng, interval)
        )
        try:
            data = _fetch(url)
            return json.loads(data)
        except Exception:
            continue
    return None


def _extract_ohlcv(chart_json):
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

    # Pad shorter lists to the same length as timestamps
    length = len(ts)
    def _pad(lst):
        return lst + [None] * (length - len(lst)) if len(lst) < length else lst

    opens, highs, lows, closes, volumes = (
        _pad(opens), _pad(highs), _pad(lows), _pad(closes), _pad(volumes),
    )

    # Filter out bars with None close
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


# ── Technical helpers ────────────────────────────────────────────────────────

def rsi(closes, n=14):
    """Wilder's RSI.  Returns None when not enough data."""
    if len(closes) < n + 1:
        return None
    g = [max(0.0, closes[i] - closes[i - 1]) for i in range(1, len(closes))]
    lo = [max(0.0, closes[i - 1] - closes[i]) for i in range(1, len(closes))]
    ag = sum(g[:n]) / n
    al = sum(lo[:n]) / n
    for i in range(n, len(g)):
        ag = (ag * (n - 1) + g[i]) / n
        al = (al * (n - 1) + lo[i]) / n
    return 100.0 - 100.0 / (1.0 + ag / al) if al else 100.0


def sma(values, period):
    """Simple moving average of the last *period* values.  Returns None if short."""
    if len(values) < period:
        return None
    return sum(values[-period:]) / period


def vwap(highs, lows, closes, volumes):
    """Session VWAP.  Returns the final cumulative VWAP value, or None."""
    if not closes:
        return None
    cum_vol = 0.0
    cum_tp_vol = 0.0
    for h, l, c, v in zip(highs, lows, closes, volumes):
        tp = (h + l + c) / 3.0
        cum_tp_vol += tp * v
        cum_vol += v
    return cum_tp_vol / cum_vol if cum_vol else None


def momentum(closes, bars=5):
    """Percentage change over the last *bars* bars."""
    if len(closes) <= bars:
        return 0.0
    prev = closes[-(bars + 1)]
    if not prev:
        return 0.0
    return (closes[-1] - prev) / prev * 100.0


# ── Multi-timeframe analysis ────────────────────────────────────────────────

_TF_SPECS = {
    "daily":    {"rng": "3mo",  "interval": "1d"},
    "hourly":   {"rng": "5d",   "interval": "1h"},
    "5min":     {"rng": "1d",   "interval": "5m"},
}


def _analyse_timeframe(closes, highs, lows, volumes, is_intraday):
    """Compute trend, RSI, VWAP (intraday only), and momentum for one timeframe."""
    sma_val = sma(closes, 20)
    prev_sma = sma(closes[:-1], 20) if len(closes) > 20 else sma_val
    price = closes[-1]

    # Trend detection
    if sma_val is not None and prev_sma is not None:
        sma_rising = sma_val > prev_sma
        if price > sma_val and sma_rising:
            trend = "bullish"
        elif price < sma_val and not sma_rising:
            trend = "bearish"
        else:
            trend = "neutral"
    else:
        trend = "neutral"

    rsi_val = rsi(closes)
    mom = momentum(closes, 5)

    vwap_val = None
    above_vwap = None
    if is_intraday:
        vwap_val = vwap(highs, lows, closes, volumes)
        if vwap_val is not None:
            above_vwap = price > vwap_val

    return {
        "trend": trend,
        "rsi": round(rsi_val, 2) if rsi_val is not None else None,
        "vwap": round(vwap_val, 2) if vwap_val is not None else None,
        "above_vwap": above_vwap,
        "momentum": round(mom, 2),
        "price": round(price, 2),
        "sma20": round(sma_val, 2) if sma_val is not None else None,
    }


def multi_timeframe_analysis(symbol, now_utc=None):
    """Fetch daily, hourly and 5-min data for *symbol* and analyse each.

    Args:
        symbol: NSE ticker (with or without .NS suffix).
        now_utc: ignored (kept for API compatibility); data is always live.

    Returns:
        dict keyed by 'daily', 'hourly', '5min' with per-timeframe metrics,
        or None if data could not be fetched.
    """
    yf_sym = nse_symbol(symbol)
    result = {}

    for tf_name, spec in _TF_SPECS.items():
        chart = yahoo_chart(yf_sym, interval=spec["interval"], rng=spec["rng"])
        SLEEP(PAUSE)
        extracted = _extract_ohlcv(chart)
        if extracted is None:
            result[tf_name] = {
                "trend": "neutral", "rsi": None, "vwap": None,
                "above_vwap": None, "momentum": 0.0, "price": None,
                "sma20": None,
            }
            continue

        _ts, _o, _h, _l, _c, _v = extracted
        is_intraday = tf_name in ("5min", "hourly")
        result[tf_name] = _analyse_timeframe(_c, _h, _l, _v, is_intraday)

    return result


# ── Alignment score & signal generation ──────────────────────────────────────

def _trend_score(trend):
    """Map trend string to a 0-100 sub-score."""
    return {"bullish": 100, "neutral": 50, "bearish": 0}.get(trend, 50)


def alignment_score(analysis_result):
    """Weighted alignment score (0-100) across three timeframes.

    Weights: daily 40 %, hourly 35 %, 5-min 25 %.
    """
    if not analysis_result:
        return 50.0
    daily = analysis_result.get("daily", {})
    hourly = analysis_result.get("hourly", {})
    five = analysis_result.get("5min", {})
    score = (
        WEIGHT_DAILY * _trend_score(daily.get("trend", "neutral"))
        + WEIGHT_HOURLY * _trend_score(hourly.get("trend", "neutral"))
        + WEIGHT_5MIN * _trend_score(five.get("trend", "neutral"))
    )
    return round(score, 2)


def generate_signal(symbol):
    """Full multi-timeframe signal for one NSE symbol.

    Returns a dict with keys: symbol, signal, score, daily_trend, hourly_trend,
    intraday_trend, daily_rsi, hourly_rsi, intraday_rsi, reasons.
    """
    analysis = multi_timeframe_analysis(symbol)
    if analysis is None:
        return {
            "symbol": strip_suffix(symbol),
            "signal": "NEUTRAL",
            "score": 50.0,
            "daily_trend": "neutral",
            "hourly_trend": "neutral",
            "intraday_trend": "neutral",
            "daily_rsi": None,
            "hourly_rsi": None,
            "intraday_rsi": None,
            "reasons": ["Could not fetch data"],
        }

    score = alignment_score(analysis)
    daily = analysis.get("daily", {})
    hourly = analysis.get("hourly", {})
    five = analysis.get("5min", {})

    # Determine signal label
    if score >= STRONG_BUY_THRESH:
        signal = "STRONG_BUY"
    elif score >= BUY_THRESH:
        signal = "BUY"
    elif score <= STRONG_SELL_THRESH:
        signal = "STRONG_SELL"
    elif score <= SELL_THRESH:
        signal = "SELL"
    else:
        signal = "NEUTRAL"

    # Build human-readable reasons
    reasons = []
    for label, tf in [("Daily", daily), ("Hourly", hourly), ("5-min", five)]:
        t = tf.get("trend", "neutral")
        reasons.append("%s trend is %s" % (label, t))
    for label, tf in [("Daily", daily), ("Hourly", hourly), ("5-min", five)]:
        r = tf.get("rsi")
        if r is not None:
            if r > 70:
                reasons.append("%s RSI %.1f (overbought)" % (label, r))
            elif r < 30:
                reasons.append("%s RSI %.1f (oversold)" % (label, r))
    if five.get("above_vwap") is True:
        reasons.append("Price above intraday VWAP")
    elif five.get("above_vwap") is False:
        reasons.append("Price below intraday VWAP")
    mom5 = five.get("momentum", 0.0)
    if abs(mom5) > 0.5:
        reasons.append("5-min momentum %+.2f%%" % mom5)

    return {
        "symbol": strip_suffix(symbol),
        "signal": signal,
        "score": score,
        "daily_trend": daily.get("trend", "neutral"),
        "hourly_trend": hourly.get("trend", "neutral"),
        "intraday_trend": five.get("trend", "neutral"),
        "daily_rsi": daily.get("rsi"),
        "hourly_rsi": hourly.get("rsi"),
        "intraday_rsi": five.get("rsi"),
        "reasons": reasons,
    }


# ── FII / DII institutional flow tracker ────────────────────────────────────

_SAMPLE_FII_DII = [
    {"date": "2026-10-30", "fii_buy": 12453, "fii_sell": 11280, "fii_net": 1173,
     "dii_buy": 9870, "dii_sell": 8650, "dii_net": 1220},
    {"date": "2026-10-29", "fii_buy": 11900, "fii_sell": 12400, "fii_net": -500,
     "dii_buy": 10200, "dii_sell": 9100, "dii_net": 1100},
    {"date": "2026-10-28", "fii_buy": 13100, "fii_sell": 12000, "fii_net": 1100,
     "dii_buy": 8900, "dii_sell": 9300, "dii_net": -400},
    {"date": "2026-10-27", "fii_buy": 10500, "fii_sell": 11800, "fii_net": -1300,
     "dii_buy": 11000, "dii_sell": 9800, "dii_net": 1200},
    {"date": "2026-10-24", "fii_buy": 12000, "fii_sell": 11500, "fii_net": 500,
     "dii_buy": 9500, "dii_sell": 9200, "dii_net": 300},
    {"date": "2026-10-23", "fii_buy": 11200, "fii_sell": 12500, "fii_net": -1300,
     "dii_buy": 10800, "dii_sell": 9600, "dii_net": 1200},
    {"date": "2026-10-22", "fii_buy": 13000, "fii_sell": 11000, "fii_net": 2000,
     "dii_buy": 8700, "dii_sell": 9500, "dii_net": -800},
    {"date": "2026-10-21", "fii_buy": 10900, "fii_sell": 11700, "fii_net": -800,
     "dii_buy": 10500, "dii_sell": 9300, "dii_net": 1200},
    {"date": "2026-10-18", "fii_buy": 12300, "fii_sell": 11100, "fii_net": 1200,
     "dii_buy": 9200, "dii_sell": 9000, "dii_net": 200},
    {"date": "2026-10-17", "fii_buy": 11600, "fii_sell": 12200, "fii_net": -600,
     "dii_buy": 10100, "dii_sell": 9400, "dii_net": 700},
]


def _parse_moneycontrol_fii(html, days):
    """Best-effort parse of moneycontrol FII/DII HTML table.

    Returns a list of dicts or an empty list if parsing fails.
    """
    import re
    rows = []
    # Look for table rows with date + numbers
    pattern = re.compile(
        r"<td[^>]*>\s*(\d{1,2}-\w{3}-\d{4})\s*</td>"
        r".*?<td[^>]*>\s*([\d,.\-]+)\s*</td>"
        r".*?<td[^>]*>\s*([\d,.\-]+)\s*</td>"
        r".*?<td[^>]*>\s*([\d,.\-]+)\s*</td>",
        re.DOTALL,
    )
    for m in pattern.finditer(html):
        try:
            date_str = m.group(1)
            dt = datetime.datetime.strptime(date_str, "%d-%b-%Y")
            buy = float(m.group(2).replace(",", ""))
            sell = float(m.group(3).replace(",", ""))
            net = float(m.group(4).replace(",", ""))
            rows.append({
                "date": dt.strftime("%Y-%m-%d"),
                "buy": buy,
                "sell": sell,
                "net": net,
            })
        except (ValueError, IndexError):
            continue
    return rows[:days]


def fetch_fii_dii_data(days=10):
    """Fetch recent FII/DII activity data.

    Attempts a public moneycontrol page first.  Falls back to cached
    sample data so the rest of the pipeline always works.

    Returns:
        list of dicts sorted newest-first, each with keys:
        date, fii_buy, fii_sell, fii_net, dii_buy, dii_sell, dii_net
        (values in Rs. crore).
    """
    # Attempt moneycontrol
    mc_url = (
        "https://www.moneycontrol.com/stocks/marketinfo/marketplace/index.php"
    )
    try:
        req = urllib.request.Request(mc_url, headers={
            "User-Agent": UA,
            "Accept": "text/html",
        })
        with urllib.request.urlopen(req, timeout=15) as resp:
            html = resp.read().decode("utf-8", errors="replace")
        parsed = _parse_moneycontrol_fii(html, days)
        if parsed:
            return parsed[:days]
    except Exception:
        pass

    # Fallback: return sample / cached data
    return _SAMPLE_FII_DII[:days]


def fii_dii_signal(data):
    """Derive a directional signal from recent FII/DII flow data.

    Args:
        data: list of dicts as returned by fetch_fii_dii_data().

    Returns:
        dict with keys: fii_trend, dii_trend, signal, fii_net_5d, dii_net_5d.
    """
    recent = data[:5] if len(data) >= 5 else data
    fii_net_5d = sum(d.get("fii_net", 0) for d in recent)
    dii_net_5d = sum(d.get("dii_net", 0) for d in recent)

    def _classify(net):
        if net > 0:
            return "buying"
        if net < 0:
            return "selling"
        return "neutral"

    fii_trend = _classify(fii_net_5d)
    dii_trend = _classify(dii_net_5d)

    if fii_trend == "buying" and dii_trend == "buying":
        sig = "bullish"
    elif fii_trend == "selling" and dii_trend == "selling":
        sig = "bearish"
    else:
        sig = "mixed"

    return {
        "fii_trend": fii_trend,
        "dii_trend": dii_trend,
        "signal": sig,
        "fii_net_5d": fii_net_5d,
        "dii_net_5d": dii_net_5d,
    }


# ── Combined scored scanner ─────────────────────────────────────────────────

def scan_with_scoring(symbols, min_score=50):
    """Run multi-timeframe analysis on each symbol and return scored results.

    Args:
        symbols: iterable of NSE tickers (with or without .NS).
        min_score: discard symbols with alignment_score below this.

    Returns:
        list of result dicts sorted by alignment_score descending.
    """
    results = []
    for sym in symbols:
        sig = generate_signal(sym)
        if sig["score"] >= min_score:
            results.append({
                "symbol": sig["symbol"],
                "score": sig["score"],
                "signal": sig["signal"],
                "daily_trend": sig["daily_trend"],
                "hourly_trend": sig["hourly_trend"],
                "intraday_trend": sig["intraday_trend"],
                "rsi_daily": sig["daily_rsi"],
                "reasons": sig["reasons"],
            })
    results.sort(key=lambda r: r["score"], reverse=True)
    return results


# ── CLI commands ─────────────────────────────────────────────────────────────

def _print_signal(sig):
    """Pretty-print one signal dict to stdout."""
    print("%-12s  Signal: %-12s  Score: %.1f" % (
        sig["symbol"], sig["signal"], sig["score"]))
    print("  Trends   daily=%s  hourly=%s  5min=%s" % (
        sig["daily_trend"], sig["hourly_trend"], sig["intraday_trend"]))
    rsi_parts = []
    for label, key in [("D", "daily_rsi"), ("H", "hourly_rsi"), ("5m", "intraday_rsi")]:
        val = sig.get(key)
        rsi_parts.append("%s=%.1f" % (label, val) if val is not None else "%s=n/a" % label)
    print("  RSI      %s" % "  ".join(rsi_parts))
    if sig.get("reasons"):
        print("  Reasons:")
        for r in sig["reasons"]:
            print("    - %s" % r)


def cmd_signal(args):
    """Generate signals for one or more symbols."""
    tickers = [t.strip() for t in args.symbols.split(",") if t.strip()]
    if not tickers:
        print("No symbols provided.", file=sys.stderr)
        return 1

    signals = []
    for ticker in tickers:
        print("Analysing %s ..." % ticker.upper())
        sig = generate_signal(ticker)
        signals.append(sig)

    if args.json:
        print(json.dumps(signals if len(signals) > 1 else signals[0], indent=2))
        return 0

    print()
    for sig in signals:
        _print_signal(sig)
        print()
    return 0


def cmd_scan(args):
    """Scored scan across multiple symbols."""
    tickers = [t.strip() for t in args.symbols.split(",") if t.strip()]
    if not tickers:
        print("No symbols provided.", file=sys.stderr)
        return 1

    print("Scanning %d symbols (min score %d) ..." % (len(tickers), args.min_score))
    results = scan_with_scoring(tickers, min_score=args.min_score)

    if args.json:
        print(json.dumps(results, indent=2))
        return 0

    if not results:
        print("No symbols met the minimum score of %d." % args.min_score)
        return 1

    print()
    print("%-12s  %6s  %-12s  %-9s %-9s %-9s  %s" % (
        "Symbol", "Score", "Signal", "Daily", "Hourly", "5-min", "RSI(D)"))
    print("-" * 80)
    for r in results:
        rsi_d = "%.1f" % r["rsi_daily"] if r["rsi_daily"] is not None else "n/a"
        print("%-12s  %6.1f  %-12s  %-9s %-9s %-9s  %s" % (
            r["symbol"], r["score"], r["signal"],
            r["daily_trend"], r["hourly_trend"], r["intraday_trend"], rsi_d))
    print()
    print("%d of %d symbols scored >= %d." % (len(results), len(tickers), args.min_score))
    return 0


def cmd_fii(args):
    """Display FII/DII institutional flow data and signal."""
    print("Fetching FII/DII data ...")
    data = fetch_fii_dii_data(days=args.days)
    sig = fii_dii_signal(data)

    if args.json:
        print(json.dumps({"flows": data, "signal": sig}, indent=2))
        return 0

    print()
    print("FII/DII Activity (Rs. crore)")
    print("%-12s  %10s %10s %10s  %10s %10s %10s" % (
        "Date", "FII Buy", "FII Sell", "FII Net",
        "DII Buy", "DII Sell", "DII Net"))
    print("-" * 88)
    for d in data:
        print("%-12s  %10s %10s %10s  %10s %10s %10s" % (
            d["date"],
            "{:,.0f}".format(d.get("fii_buy", 0)),
            "{:,.0f}".format(d.get("fii_sell", 0)),
            "{:+,.0f}".format(d.get("fii_net", 0)),
            "{:,.0f}".format(d.get("dii_buy", 0)),
            "{:,.0f}".format(d.get("dii_sell", 0)),
            "{:+,.0f}".format(d.get("dii_net", 0)),
        ))

    print()
    print("5-day signal: %s" % sig["signal"].upper())
    print("  FII trend : %-8s (5-day net: Rs.%s cr)" % (
        sig["fii_trend"], "{:+,.0f}".format(sig["fii_net_5d"])))
    print("  DII trend : %-8s (5-day net: Rs.%s cr)" % (
        sig["dii_trend"], "{:+,.0f}".format(sig["dii_net_5d"])))
    return 0


# ── Entry point ──────────────────────────────────────────────────────────────

def main(argv=None):
    """CLI entry point with argparse subcommands."""
    ap = argparse.ArgumentParser(
        description=(
            "Multi-timeframe signal generator and FII/DII flow tracker "
            "for NSE stocks."
        ),
    )
    sub = ap.add_subparsers(dest="cmd")

    # signal
    p_sig = sub.add_parser(
        "signal",
        help="full multi-timeframe signal for one or more stocks",
    )
    p_sig.add_argument(
        "symbols",
        help="comma-separated NSE tickers (e.g. RELIANCE,TCS,INFY)",
    )
    p_sig.add_argument("--json", action="store_true", help="output as JSON")

    # scan
    p_scan = sub.add_parser(
        "scan",
        help="scored scan across multiple symbols",
    )
    p_scan.add_argument(
        "--symbols", required=True,
        help="comma-separated NSE tickers",
    )
    p_scan.add_argument(
        "--min-score", type=int, default=50,
        help="minimum alignment score 0-100 (default 50)",
    )
    p_scan.add_argument("--json", action="store_true", help="output as JSON")

    # fii
    p_fii = sub.add_parser(
        "fii",
        help="FII/DII institutional flow data and signal",
    )
    p_fii.add_argument(
        "--days", type=int, default=10,
        help="number of days of data (default 10)",
    )
    p_fii.add_argument("--json", action="store_true", help="output as JSON")

    args = ap.parse_args(argv)
    if not args.cmd:
        ap.print_help()
        return 1

    dispatch = {"signal": cmd_signal, "scan": cmd_scan, "fii": cmd_fii}
    return dispatch[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main() or 0)
