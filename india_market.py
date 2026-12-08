#!/usr/bin/env python3
"""
Indian Market Adapter for Day Trader Skill
Adapts the US-focused scanner, news, and tools for NSE/BSE (Indian stock market).

Usage:
    python india_market.py universe               # fetch NSE stock list -> trader/universe.txt
    python india_market.py daily                   # daily scan of NSE stocks
    python india_market.py daily --symbols RELIANCE,TCS,INFY
    python india_market.py orb --at 10:00          # opening-range breakouts (IST)

NSE/BSE stocks use Yahoo Finance with .NS (NSE) or .BO (BSE) suffix.
Trading hours: 9:15 AM - 3:30 PM IST (UTC+5:30), no DST.
Currency: INR.
"""

import argparse
import csv
import datetime
import gzip
import io
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

# ── Constants ────────────────────────────────────────────────────────────────

UA = "Mozilla/5.0 (compatible; day-trader-skill-india/1.0)"
YAHOO_HOSTS = ("https://query2.finance.yahoo.com", "https://query1.finance.yahoo.com")
PAUSE = 0.3
BACKOFF = 5.0
SLEEP = time.sleep
BAR_MIN = 5
SPARK_MAX = 20
MIN_DAILY_BARS = 30
MAX_CONFIRM = 200
DEFAULT_UNIVERSE = "trader/universe.txt"
NOTE = "A scan is a list of charts that match a rule, not a list of stocks to buy."
IST_OFFSET = 5.5  # hours ahead of UTC (constant, no DST)

# NSE trading hours
MARKET_OPEN = datetime.time(9, 15)
MARKET_CLOSE = datetime.time(15, 30)
PRE_OPEN_START = datetime.time(9, 0)
PRE_OPEN_END = datetime.time(9, 8)

# NSE holidays 2026 (provisional — update from NSE circulars)
NSE_HOLIDAYS = {
    "2026-01-26": "Republic Day",
    "2026-03-10": "Maha Shivaratri",
    "2026-03-17": "Holi",
    "2026-03-30": "Id-Ul-Fitr (Ramadan Eid)",
    "2026-04-02": "Ram Navami",
    "2026-04-03": "Good Friday",
    "2026-04-14": "Dr. Ambedkar Jayanti",
    "2026-05-01": "Maharashtra Day",
    "2026-05-25": "Buddha Purnima",
    "2026-06-06": "Id-Ul-Adha (Bakri Eid)",
    "2026-07-06": "Muharram",
    "2026-08-15": "Independence Day",
    "2026-08-16": "Parsi New Year",
    "2026-09-04": "Milad-Un-Nabi (Prophet's Birthday)",
    "2026-10-02": "Mahatma Gandhi Jayanti",
    "2026-10-20": "Dussehra",
    "2026-10-21": "Dussehra (additional)",
    "2026-11-09": "Diwali (Laxmi Puja)",
    "2026-11-10": "Diwali Balipratipada",
    "2026-11-19": "Guru Nanak Jayanti",
    "2026-12-25": "Christmas",
    "2027-01-26": "Republic Day",
    "2027-03-01": "Maha Shivaratri",
    "2027-03-14": "Holi",
    "2027-03-22": "Id-Ul-Fitr (Ramadan Eid)",
    "2027-04-02": "Good Friday",
    "2027-04-10": "Ram Navami",
    "2027-04-14": "Dr. Ambedkar Jayanti",
    "2027-05-01": "Maharashtra Day",
    "2027-05-14": "Buddha Purnima",
    "2027-05-28": "Id-Ul-Adha (Bakri Eid)",
    "2027-08-15": "Independence Day",
    "2027-10-02": "Mahatma Gandhi Jayanti",
    "2027-10-29": "Diwali (Laxmi Puja)",
    "2027-11-08": "Guru Nanak Jayanti",
    "2027-12-25": "Christmas",
}

# Major NSE indices for quick scans
NIFTY_50 = [
    "ADANIPORTS", "APOLLOHOSP", "ASIANPAINT", "AXISBANK", "BAJAJ-AUTO",
    "BAJFINANCE", "BAJAJFINSV", "BEL", "BPCL", "BHARTIARTL",
    "BRITANNIA", "CIPLA", "COALINDIA", "DRREDDY", "EICHERMOT",
    "GRASIM", "HCLTECH", "HDFCBANK", "HDFCLIFE", "HEROMOTOCO",
    "HINDALCO", "HINDUNILVR", "ICICIBANK", "INDUSINDBK", "INFY",
    "ITC", "JSWSTEEL", "KOTAKBANK", "LT", "M&M",
    "MARUTI", "NESTLEIND", "NTPC", "ONGC", "POWERGRID",
    "RELIANCE", "SBILIFE", "SBIN", "SHRIRAMFIN", "SUNPHARMA",
    "TATACONSUM", "TATAMOTORS", "TATASTEEL", "TCS", "TECHM",
    "TITAN", "TRENT", "ULTRACEMCO", "WIPRO",
]

NIFTY_NEXT_50 = [
    "ABB", "ADANIENT", "AMBUJACEM", "BANKBARODA", "BOSCHLTD",
    "CANBK", "CHOLAFIN", "COLPAL", "DABUR", "DLF",
    "GAIL", "GODREJCP", "HAL", "HAVELLS", "ICICIPRULI",
    "INDIGO", "IOC", "IRCTC", "JIOFIN", "JSWENERGY",
    "LICI", "LUPIN", "MARICO", "MOTHERSON", "NAUKRI",
    "NHPC", "PFC", "PIDILITIND", "PNB", "RECLTD",
    "SBICARD", "SIEMENS", "SRF", "TATAPOWER", "TORNTPHARM",
    "TVSMOTOR", "UNIONBANK", "VEDL", "VBL", "ZOMATO",
    "ZYDUSLIFE",
]

# Additional large-caps / popular stocks
POPULAR_STOCKS = [
    "IRFC", "SUZLON", "YESBANK", "IDEA", "PEL", "BHEL",
    "SAIL", "IDFCFIRSTB", "BANDHANBNK", "FEDERALBNK", "RAYMOND",
    "MUTHOOTFIN", "MANAPPURAM", "BHARATFORG", "PAGEIND",
    "DMART", "PIIND", "ASTRAL", "POLYCAB", "DIXON",
    "TATAELXSI", "PERSISTENT", "COFORGE", "LTIM", "MPHASIS",
    "MAXHEALTH", "FORTIS", "METROPOLIS", "LALPATHLAB", "AUROPHARMA",
    "BIOCON", "DIVISLAB", "IPCALAB", "ALKEM", "LAURUSLABS",
    "HINDPETRO", "MRPL", "PETRONET", "IGL", "MGL",
]


class ScanError(Exception):
    pass


# ── Timezone helpers (IST is fixed UTC+5:30, no DST) ────────────────────────

def to_ist(utc):
    """UTC datetime -> naive IST datetime."""
    return utc.replace(tzinfo=None) + datetime.timedelta(hours=IST_OFFSET)


def ist_to_utc(local):
    """Naive IST datetime -> naive UTC datetime."""
    return local - datetime.timedelta(hours=IST_OFFSET)


def ts_to_ist(ts):
    """Unix seconds -> naive IST datetime."""
    utc = datetime.datetime(1970, 1, 1) + datetime.timedelta(seconds=int(ts))
    return to_ist(utc)


def parse_now(text):
    """ISO time -> naive UTC. A time without offset is taken as IST."""
    if not text:
        return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0, tzinfo=None)
    t = text.strip().replace("Z", "+00:00")
    try:
        dt = datetime.datetime.fromisoformat(t)
    except ValueError:
        raise ScanError('--now wants a time like "2026-10-19 10:15" (IST) or ...Z (UTC)')
    if dt.tzinfo is None:
        return ist_to_utc(dt)
    return (dt - dt.utcoffset()).replace(tzinfo=None)


def parse_hhmm(text, flag="--at"):
    m = re.match(r"^\s*(\d{1,2}):(\d{2})\s*$", text or "")
    if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
        raise ScanError("%s wants IST time like 10:15" % flag)
    return datetime.time(int(m.group(1)), int(m.group(2)))


def trading_day(d):
    """(is_trading_day, reason). Weekends and NSE holiday list."""
    if d.weekday() >= 5:
        return False, "weekend"
    name = NSE_HOLIDAYS.get(d.isoformat())
    if name:
        return False, "NSE holiday: " + name
    return True, ""


def session(d):
    """(open_time, close_time) in IST, or None if closed."""
    ok, _ = trading_day(d)
    if not ok:
        return None
    return MARKET_OPEN, MARKET_CLOSE


def clock_label(t):
    h = t.hour % 12 or 12
    return "%d:%02d %s" % (h, t.minute, "AM" if t.hour < 12 else "PM")


def day_label(d):
    return "%s %s" % (d.strftime("%a"), d.isoformat())


# ── Yahoo Finance helpers ────────────────────────────────────────────────────

def nse_symbol(sym):
    """Add .NS suffix for Yahoo Finance if not already present."""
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


def _fetch(url, ua=UA):
    """Fetch URL with user-agent."""
    req = urllib.request.Request(url, headers={"User-Agent": ua})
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


def yahoo_spark(symbols, interval="3mo", rng="3mo"):
    """Fetch spark data for a batch of symbols."""
    syms = ",".join(symbols)
    for host in YAHOO_HOSTS:
        url = "%s/v7/finance/spark?symbols=%s&range=%s&interval=1d&includePrePost=false" % (host, syms, rng)
        try:
            data = _fetch(url)
            return json.loads(data)
        except Exception:
            continue
    return None


def yahoo_chart(symbol, interval="5m", rng="1d"):
    """Fetch v8 chart data for a single symbol."""
    for host in YAHOO_HOSTS:
        url = "%s/v8/finance/chart/%s?range=%s&interval=%s&includePrePost=false" % (host, symbol, rng, interval)
        try:
            data = _fetch(url)
            return json.loads(data)
        except Exception:
            continue
    return None


# ── RSI and daily setup detection (same as US version) ───────────────────────

def rsi(closes, n=14):
    if len(closes) < n + 1:
        return None
    g = [max(0.0, closes[i] - closes[i - 1]) for i in range(1, len(closes))]
    lo = [max(0.0, closes[i - 1] - closes[i]) for i in range(1, len(closes))]
    ag, al = sum(g[:n]) / n, sum(lo[:n]) / n
    for i in range(n, len(g)):
        ag = (ag * (n - 1) + g[i]) / n
        al = (al * (n - 1) + lo[i]) / n
    return 100 - 100 / (1 + ag / al) if al else 100.0


def find_setups(closes):
    c = closes
    last = c[-1]
    r = rsi(c)
    setups, nums = [], {"rsi": round(r, 1) if r else None}
    if all(last > c[i] for i in range(-21, -1)):
        setups.append("breakout_20d")
    if len(c) >= 16:
        run = c[-16:-6]
        flag = c[-5:]
        if run and flag:
            gain = (max(run) - min(run)) / min(run) if min(run) else 0
            span = (max(flag) - min(flag)) / min(flag) if min(flag) else 0
            if gain > 0.10 and span < 0.05:
                setups.append("flag")
    if len(c) >= 21:
        ma20 = sum(c[-21:-1]) / 20
        ma20_prev = sum(c[-22:-2]) / 20 if len(c) >= 22 else ma20
        if c[-2] < ma20_prev and last > ma20:
            setups.append("reclaimed_20d")
    if r is not None and r < 30:
        setups.append("oversold")
        if len(c) >= 2:
            r_prev = rsi(c[:-1])
            if r_prev is not None and r_prev < 30 and last > c[-2]:
                setups.append("bounce")
    return setups, nums


SETUPS = [
    ("breakout_20d", "20-day closing-high breakout"),
    ("flag", "bull flag"),
    ("reclaimed_20d", "reclaimed the 20-day average"),
    ("oversold", "oversold (RSI under 30)"),
    ("bounce", "oversold bounce"),
]
LABEL = dict(SETUPS)


# ── Universe builder ─────────────────────────────────────────────────────────

NSE_EQUITY_URL = "https://archives.nseindia.com/content/equities/EQUITY_L.csv"


def fetch_nse_list():
    """Fetch the NSE equity list. Returns list of (symbol, name) tuples."""
    headers = {
        "User-Agent": UA,
        "Accept": "text/csv,text/plain,*/*",
        "Referer": "https://www.nseindia.com/",
    }
    req = urllib.request.Request(NSE_EQUITY_URL, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            text = r.read().decode("utf-8", errors="replace")
        reader = csv.DictReader(io.StringIO(text))
        kept = []
        for row in reader:
            sym = (row.get("SYMBOL") or "").strip()
            name = (row.get("NAME OF COMPANY") or "").strip()
            series = (row.get(" SERIES") or row.get("SERIES") or "").strip()
            if sym and series == "EQ":
                kept.append((sym, name))
        return kept
    except Exception as e:
        raise ScanError("Could not fetch NSE equity list: %s" % e)


def build_hardcoded_universe():
    """Fallback: use the hardcoded NIFTY 50 + Next 50 + Popular stocks."""
    all_syms = set()
    result = []
    for sym in NIFTY_50 + NIFTY_NEXT_50 + POPULAR_STOCKS:
        if sym not in all_syms:
            all_syms.add(sym)
            result.append((sym, ""))
    return result


def cmd_universe(args):
    """Download NSE stock list -> trader/universe.txt"""
    print("Fetching NSE equity list...")
    try:
        stocks = fetch_nse_list()
        source = "NSE EQUITY_L.csv"
    except ScanError:
        print("NSE download failed, using hardcoded NIFTY 50 + Next 50 + popular stocks.")
        stocks = build_hardcoded_universe()
        source = "hardcoded (NIFTY 50 + Next 50 + popular)"

    if not stocks:
        stocks = build_hardcoded_universe()
        source = "hardcoded fallback"

    out_path = args.out
    folder = os.path.dirname(out_path)
    if folder:
        os.makedirs(folder, exist_ok=True)

    with open(out_path, "w", encoding="utf-8") as fh:
        for sym, name in sorted(stocks):
            fh.write("%s|%s\n" % (sym, name))

    print("Kept %d NSE-listed stocks (%s)." % (len(stocks), source))
    print("Wrote %s (one SYMBOL|Name a line)." % out_path)
    return 0


# ── Daily scan ───────────────────────────────────────────────────────────────

def load_universe(path):
    """Load universe.txt -> list of (SYMBOL, name)."""
    if not os.path.isfile(path):
        raise ScanError("No universe file at %s. Run: python india_market.py universe" % path)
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


def cmd_daily(args):
    """Daily scan of NSE stocks."""
    now = parse_now(args.now) if hasattr(args, "now") and args.now else parse_now(None)
    ist_now = to_ist(now)

    # Load symbols
    if args.symbols:
        symbols = [(s.strip().upper(), "") for s in args.symbols.split(",") if s.strip()]
    else:
        symbols = load_universe(args.universe)

    if args.limit:
        symbols = symbols[:args.limit]

    if not symbols:
        raise ScanError("No symbols to scan.")

    print("Fetching daily closes for %d symbols..." % len(symbols))

    # Fetch in batches via Yahoo spark
    all_data = {}
    yahoo_syms = [nse_symbol(s) for s, _ in symbols]
    batches = [yahoo_syms[i:i + SPARK_MAX] for i in range(0, len(yahoo_syms), SPARK_MAX)]

    fetched, failed = 0, 0
    for bi, batch in enumerate(batches):
        if (bi + 1) % 50 == 0 or bi == 0:
            print("  spark %d of %d requests" % (bi + 1, len(batches)))
        resp = yahoo_spark(batch, rng="3mo")
        SLEEP(PAUSE)
        if resp and "spark" in resp:
            for item in resp["spark"].get("result", []):
                sym = item.get("symbol", "")
                r = (item.get("response") or [None])[0]
                if r and r.get("timestamp") and r.get("indicators", {}).get("quote"):
                    q = r["indicators"]["quote"][0]
                    closes = q.get("close", [])
                    meta = r.get("meta", {})
                    all_data[sym] = {
                        "t": r["timestamp"],
                        "c": closes,
                        "price": meta.get("regularMarketPrice"),
                        "volume": meta.get("regularMarketVolume", 0),
                        "name": meta.get("longName") or meta.get("shortName") or "",
                    }
                    fetched += 1
                else:
                    failed += 1
            for sym in batch:
                if sym not in all_data:
                    failed += 1

    # Filter and scan
    hits = []
    scanned, illiquid, short = 0, 0, 0
    min_price = args.min_price
    min_volume = args.min_volume

    for yahoo_sym, data in sorted(all_data.items()):
        price = data.get("price")
        volume = data.get("volume", 0)
        if price is None:
            continue
        if price < min_price or volume < min_volume:
            illiquid += 1
            continue
        closes = [c for c in data["c"] if c is not None]
        if len(closes) < MIN_DAILY_BARS:
            short += 1
            continue
        scanned += 1
        setups, nums = find_setups(closes)
        if setups:
            display_sym = strip_suffix(yahoo_sym)
            last_ts = data["t"][-1] if data["t"] else 0
            close_date = ts_to_ist(last_ts).date().isoformat() if last_ts else ""
            hits.append({
                "symbol": display_sym,
                "setups": setups,
                "price": round(price, 2),
                "close_date": close_date,
                "rsi": nums.get("rsi"),
                "volume": volume,
                "name": data.get("name", ""),
            })

    # Sort by volume (most traded first)
    hits.sort(key=lambda h: h.get("volume", 0), reverse=True)

    # Write watchlist
    watchlist = {
        "created_by": "india-market-scanner",
        "created_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "mode": "daily",
        "market": "NSE",
        "currency": "INR",
        "as_of": ist_now.strftime("%Y-%m-%d") + " close",
        "universe": len(symbols),
        "scanned": scanned,
        "failed": failed,
        "source": "yahoo",
        "filters": {"min_price": min_price, "min_volume": min_volume},
        "note": NOTE,
        "hits": hits,
    }

    if not args.no_write:
        folder = os.path.dirname(args.out)
        if folder:
            os.makedirs(folder, exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as fh:
            json.dump(watchlist, fh, indent=2)
            fh.write("\n")

    if args.json:
        print(json.dumps(watchlist, indent=2))
        return 0 if hits else 1

    # Print summary
    setup_counts = {}
    for h in hits:
        for s in h["setups"]:
            setup_counts[s] = setup_counts.get(s, 0) + 1

    print("\nDaily scan, %s IST, NSE stocks." % ist_now.strftime("%a %Y-%m-%d %H:%M"))
    print("Fetched %d of %d charts. %d passed the liquidity filter (Rs.%s+ and %s+ shares); %d scanned." % (
        fetched, len(symbols), fetched - illiquid,
        "{:,.0f}".format(min_price), "{:,}".format(int(min_volume)), scanned))
    print("%d charts matched a setup: %s." % (
        len(hits),
        ", ".join("%d %s" % (v, LABEL.get(k, k)) for k, v in sorted(setup_counts.items(), key=lambda x: -x[1]))
    ))

    print("\nMost traded first:")
    show = args.show
    for h in hits[:show]:
        badges = ", ".join(LABEL.get(s, s) for s in h["setups"])
        rsi_str = ("RSI %5.1f" % h["rsi"]) if h["rsi"] is not None else "         "
        print("  %-15s Rs.%10s  %s  %s" % (
            h["symbol"], "{:,.2f}".format(h["price"]), rsi_str, badges))

    if len(hits) > show:
        print("  ... and %d more in the watchlist (--show N for more)." % (len(hits) - show))

    if not args.no_write:
        print("Wrote %s (mode daily, %d hits)." % (args.out, len(hits)))

    print(NOTE)
    return 0 if hits else 1


# ── ORB scan ─────────────────────────────────────────────────────────────────

def cmd_orb(args):
    """Opening-range breakout scan for NSE stocks."""
    now = parse_now(args.now) if args.now else parse_now(None)
    ist_now = to_ist(now)
    today = ist_now.date()

    ok, why = trading_day(today)
    if not ok:
        print("Market closed: %s" % why)
        return 1

    if ist_now.time() < MARKET_OPEN:
        print("Market not open yet. NSE opens at 9:15 AM IST.")
        return 1

    or_minutes = args.or_minutes
    if args.at:
        cutoff_time = parse_hhmm(args.at)
    else:
        cutoff_time = ist_now.time()

    cutoff = datetime.datetime.combine(today, cutoff_time)
    range_end = datetime.datetime.combine(today, MARKET_OPEN) + datetime.timedelta(minutes=or_minutes)

    if cutoff < range_end:
        print("Too early: the %d-minute opening range closes at %s IST." % (
            or_minutes, clock_label(range_end.time())))
        return 1

    # Load symbols
    if args.symbols:
        symbols = [(s.strip().upper(), "") for s in args.symbols.split(",") if s.strip()]
    else:
        symbols = load_universe(args.universe)

    if args.limit:
        symbols = symbols[:args.limit]

    print("ORB scan: %d symbols, %d-min range, cutoff %s IST" % (
        len(symbols), or_minutes, clock_label(cutoff_time)))

    hits = []
    for sym, name in symbols:
        yahoo_sym = nse_symbol(sym)
        chart = yahoo_chart(yahoo_sym, interval="5m", rng="1d")
        SLEEP(PAUSE)

        if not chart or "chart" not in chart:
            continue
        result = (chart["chart"].get("result") or [None])[0]
        if not result or not result.get("timestamp"):
            continue

        ts_list = result["timestamp"]
        quotes = result["indicators"]["quote"][0]
        closes = quotes.get("close", [])
        highs = quotes.get("high", [])
        lows = quotes.get("low", [])

        # Build bars in IST
        bars = []
        for i, ts in enumerate(ts_list):
            bar_time = ts_to_ist(ts)
            if bar_time.date() != today:
                continue
            c = closes[i] if i < len(closes) else None
            h = highs[i] if i < len(highs) else None
            lo = lows[i] if i < len(lows) else None
            if c is None:
                continue
            bars.append({"time": bar_time, "close": c, "high": h or c, "low": lo or c})

        if not bars:
            continue

        # Opening range
        range_bars = [b for b in bars if b["time"].time() < range_end.time()]
        after_bars = [b for b in bars if b["time"].time() >= range_end.time() and b["time"] <= cutoff]

        if not range_bars:
            continue

        or_high = max(b["high"] for b in range_bars)
        or_low = min(b["low"] for b in range_bars)

        # Check for breakout
        for b in after_bars:
            if b["close"] > or_high:
                meta = result.get("meta", {})
                hits.append({
                    "symbol": sym,
                    "setups": ["orb"],
                    "price": round(b["close"], 2),
                    "or_high": round(or_high, 2),
                    "or_low": round(or_low, 2),
                    "breakout_time": clock_label(b["time"].time()),
                    "breakout_pct": round((b["close"] - or_high) / or_high * 100, 2),
                    "volume": meta.get("regularMarketVolume", 0),
                    "rsi": None,
                    "name": name,
                })
                break

    hits.sort(key=lambda h: h.get("volume", 0), reverse=True)

    watchlist = {
        "created_by": "india-market-scanner",
        "created_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "mode": "orb",
        "market": "NSE",
        "currency": "INR",
        "as_of": ist_now.strftime("%Y-%m-%d %H:%M") + " IST",
        "universe": len(symbols),
        "scanned": len(symbols),
        "note": NOTE,
        "hits": hits,
    }

    if not args.no_write:
        folder = os.path.dirname(args.out)
        if folder:
            os.makedirs(folder, exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as fh:
            json.dump(watchlist, fh, indent=2)
            fh.write("\n")

    if args.json:
        print(json.dumps(watchlist, indent=2))
    else:
        print("\nORB scan, %s IST, %d-minute range." % (ist_now.strftime("%a %Y-%m-%d %H:%M"), or_minutes))
        print("%d of %d stocks broke their opening range." % (len(hits), len(symbols)))
        for h in hits[:args.show]:
            print("  %-15s Rs.%10s  range Rs.%.2f-%.2f  broke at %s (+%.2f%%)" % (
                h["symbol"], "{:,.2f}".format(h["price"]),
                h["or_low"], h["or_high"], h["breakout_time"], h["breakout_pct"]))
        if not args.no_write:
            print("Wrote %s" % args.out)

    return 0 if hits else 1


# ── News (uses Yahoo RSS for Indian stocks) ──────────────────────────────────

def cmd_news(args):
    """Fetch news headlines for Indian stocks from Yahoo Finance."""
    tickers = [t.strip().upper() for t in args.tickers.split(",") if t.strip()]
    if not tickers:
        print("No tickers given. Use --tickers RELIANCE,TCS,INFY")
        return 1

    all_items = []
    for ticker in tickers:
        yahoo_sym = nse_symbol(ticker)
        url = "https://feeds.finance.yahoo.com/rss/2.0/headline?s=%s&region=IN&lang=en-IN" % yahoo_sym
        try:
            data = _fetch(url).decode("utf-8", errors="replace")
            import xml.etree.ElementTree as ET
            root = ET.fromstring(data)
            for item in root.iter("item"):
                title = item.findtext("title", "")
                link = item.findtext("link", "")
                pub = item.findtext("pubDate", "")
                all_items.append({
                    "ticker": ticker,
                    "title": title,
                    "link": link,
                    "published": pub,
                    "source": "Yahoo Finance India",
                })
        except Exception as e:
            print("  %s: could not fetch news (%s)" % (ticker, e))
        SLEEP(PAUSE)

    if args.json:
        print(json.dumps({"items": all_items}, indent=2))
    else:
        if not all_items:
            print("No headlines found.")
        for item in all_items:
            print("[%s] %s" % (item["ticker"], item["title"]))
            print("  %s" % item["published"])
            print("  %s" % item["link"])
            print()

    return 0 if all_items else 1


# ── CLI ──────────────────────────────────────────────────────────────────────

def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Indian Market Scanner: daily setups and ORB for NSE/BSE stocks."
    )
    sub = ap.add_subparsers(dest="cmd")

    # Universe
    p = sub.add_parser("universe", help="download NSE stock list -> trader/universe.txt")
    p.add_argument("--out", default=DEFAULT_UNIVERSE)

    # Daily scan
    p = sub.add_parser("daily", help="pre-market setups from daily closes (NSE)")
    p.add_argument("--symbols", help="comma-separated tickers (e.g. RELIANCE,TCS,INFY)")
    p.add_argument("--universe", default=DEFAULT_UNIVERSE)
    p.add_argument("--limit", type=int)
    p.add_argument("--min-price", type=float, default=10.0, help="min price in INR (default 10)")
    p.add_argument("--min-volume", type=int, default=100000, help="min volume (default 100,000)")
    p.add_argument("--show", type=int, default=50)
    p.add_argument("--out", default="trader/watchlist.json")
    p.add_argument("--no-write", action="store_true")
    p.add_argument("--now", help="pretend it is this time (IST or ...Z UTC)")
    p.add_argument("--json", action="store_true")

    # ORB scan
    p = sub.add_parser("orb", help="opening-range breakouts (NSE, intraday)")
    p.add_argument("--symbols", help="comma-separated tickers")
    p.add_argument("--universe", default=DEFAULT_UNIVERSE)
    p.add_argument("--limit", type=int)
    p.add_argument("--or-minutes", type=int, default=15)
    p.add_argument("--at", help="cut the clock at this IST time, HH:MM")
    p.add_argument("--show", type=int, default=50)
    p.add_argument("--out", default="trader/watchlist.json")
    p.add_argument("--no-write", action="store_true")
    p.add_argument("--now", help="pretend it is this time")
    p.add_argument("--json", action="store_true")

    # News
    p = sub.add_parser("news", help="headlines for Indian stocks")
    p.add_argument("--tickers", required=True, help="comma-separated tickers")
    p.add_argument("--json", action="store_true")

    a = ap.parse_args(argv)
    if not a.cmd:
        ap.print_help()
        return 1
    try:
        return {"universe": cmd_universe, "daily": cmd_daily, "orb": cmd_orb, "news": cmd_news}[a.cmd](a)
    except ScanError as e:
        print("error: %s" % e, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main() or 0)
