#!/usr/bin/env python3
"""
India NSE/BSE Configuration Layer for Day Trader Skill
======================================================

Adapts the 11 US/NYSE trading tools for the Indian market (NSE/BSE).
Import this module in any tool when running in India mode.

    from india_nse_config import (
        to_ist, ist_to_utc, ts_to_ist,
        trading_day, session, next_session,
        nse_symbol, strip_suffix,
        check_circuit_limits,
        INDIA_DEFAULT_CONFIG, INDIA_ENTRY_DEFAULTS, INDIA_EXIT_DEFAULTS,
        INDIAN_BROKERS, MARKET_OPEN, MARKET_CLOSE,
    )

Key differences from US (NYSE):
  - Timezone:  IST is fixed UTC+5:30, no daylight saving time.
  - Hours:     9:15 AM - 3:30 PM IST (pre-open 9:00-9:08 AM).
  - Calendar:  NSE holidays (Republic Day, Holi, Diwali, etc.), no early closes.
  - Currency:  INR (Rs.), not USD ($).
  - Yahoo:     .NS suffix for NSE, .BO for BSE.
  - Circuits:  5%, 10%, 20% circuit breaker limits.
  - Settlement: T+1 for equities.
  - No PDT:   India has no pattern day trader rule.

Standard library only. Uses 'Rs.' for currency display (Windows cp1252 safe).
"""

import datetime

# ============================================================================
# 1. IST Timezone Functions
# ============================================================================

IST_OFFSET = 5.5  # hours ahead of UTC, constant, no DST ever

def to_ist(utc):
    """Convert a naive UTC datetime to a naive IST datetime.

    >>> to_ist(datetime.datetime(2026, 10, 31, 3, 45))
    datetime.datetime(2026, 10, 31, 9, 15)
    """
    return utc.replace(tzinfo=None) + datetime.timedelta(hours=IST_OFFSET)


def ist_to_utc(local):
    """Convert a naive IST datetime to a naive UTC datetime.

    >>> ist_to_utc(datetime.datetime(2026, 10, 31, 9, 15))
    datetime.datetime(2026, 10, 31, 3, 45)
    """
    return local - datetime.timedelta(hours=IST_OFFSET)


def ts_to_ist(ts):
    """Convert a Unix timestamp (seconds) to a naive IST datetime.

    >>> ts_to_ist(0)
    datetime.datetime(1970, 1, 1, 5, 30)
    """
    utc = datetime.datetime(1970, 1, 1) + datetime.timedelta(seconds=int(ts))
    return to_ist(utc)


def utc_now():
    """Current time as a naive UTC datetime (no tzinfo attached)."""
    return datetime.datetime.now(datetime.timezone.utc).replace(
        microsecond=0, tzinfo=None
    )


def ist_now():
    """Current time as a naive IST datetime."""
    return to_ist(utc_now())


# ============================================================================
# 2. NSE Market Calendar
# ============================================================================

# Market hours (IST)
MARKET_OPEN = datetime.time(9, 15)
MARKET_CLOSE = datetime.time(15, 30)
PRE_OPEN_START = datetime.time(9, 0)
PRE_OPEN_END = datetime.time(9, 8)

# NSE has NO early close days (unlike NYSE's 1:00 PM closes).
NSE_EARLY_CLOSE = {}

# NSE holidays for 2026 and 2027 (provisional -- verify from NSE circulars).
# Key: ISO date string, Value: holiday name.
NSE_HOLIDAYS = {
    # ---- 2026 ----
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
    # ---- 2027 ----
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
    "2027-06-25": "Muharram",
    "2027-08-15": "Independence Day",
    "2027-08-25": "Milad-Un-Nabi (Prophet's Birthday)",
    "2027-10-02": "Mahatma Gandhi Jayanti",
    "2027-10-08": "Dussehra",
    "2027-10-29": "Diwali (Laxmi Puja)",
    "2027-11-08": "Guru Nanak Jayanti",
    "2027-12-25": "Christmas",
}

CALENDAR_YEARS = (2026, 2027)


def trading_day(d):
    """Check whether a date is an NSE trading day.

    Args:
        d: a datetime.date

    Returns:
        (bool, str): (is_trading_day, reason_if_closed).
        Reason is empty when the market is open.

    >>> trading_day(datetime.date(2026, 1, 26))
    (False, 'NSE holiday: Republic Day')
    >>> trading_day(datetime.date(2026, 10, 28))  # a Wednesday
    (True, '')
    """
    if d.weekday() >= 5:
        return False, "weekend"
    name = NSE_HOLIDAYS.get(d.isoformat())
    if name:
        return False, "NSE holiday: " + name
    return True, ""


def session(d):
    """Return the (open_time, close_time) in IST for a given date, or None.

    NSE has no early close days, so every trading day has the same hours.

    Args:
        d: a datetime.date

    Returns:
        (datetime.time, datetime.time) or None if the market is closed.
    """
    ok, _ = trading_day(d)
    if not ok:
        return None
    return MARKET_OPEN, MARKET_CLOSE


def next_session(d):
    """Return the next trading day on or after the day AFTER d.

    Scans up to 15 calendar days forward (enough to cover any holiday cluster).

    Args:
        d: a datetime.date

    Returns:
        datetime.date of the next trading session.

    >>> next_session(datetime.date(2026, 1, 24))  # Sat Jan 24 -> skip Sun, Mon holiday
    datetime.date(2026, 1, 27)
    """
    nd = d + datetime.timedelta(days=1)
    for _ in range(15):
        ok, _ = trading_day(nd)
        if ok:
            return nd
        nd += datetime.timedelta(days=1)
    return nd


def is_pre_open(ist_time):
    """Check if an IST time falls in the pre-open session (9:00-9:08 AM).

    Args:
        ist_time: a datetime.time

    Returns:
        bool
    """
    return PRE_OPEN_START <= ist_time < PRE_OPEN_END


def is_market_hours(ist_time):
    """Check if an IST time falls within regular market hours (9:15-15:30).

    Args:
        ist_time: a datetime.time

    Returns:
        bool
    """
    return MARKET_OPEN <= ist_time < MARKET_CLOSE


# ============================================================================
# 3. Default Config for Indian Market
# ============================================================================

INDIA_DEFAULT_CONFIG = {
    "budget": 100000,           # Rs. 1 lakh
    "cash_buffer_pct": 10,
    "max_position_pct": 75,
    "max_order_usd": 50000,     # INR, key name kept for compatibility with US tools
    "min_order_usd": 100,       # INR
    "max_loss_per_trade_usd": 1000,   # INR
    "max_daily_loss_usd": 3000,       # INR
    "max_trades_per_day": 5,
    "max_orders_per_day": 15,
    "min_reward_risk": 1.0,
    "require_stop": True,
    "no_entries_before": "09:20",     # IST, 5 mins after open
    "no_entries_after": "15:15",      # IST, 15 mins before close
    "flat_by": "15:25",              # IST, 5 mins before close
    "fractional": False,              # Indian brokers: whole shares only
    "broker": "zerodha",              # default; or 'groww', 'angelone'
    "paper": True,
    "blocked": [],
    "allow_options": False,
    "allow_margin": False,
    "allow_short": False,
    "pdt_guard": False,               # no PDT rule in India
    "market": "india",
    "currency": "INR",
    "exchange": "NSE",
}


# ============================================================================
# 4. Entry Timer Defaults for NSE
# ============================================================================

INDIA_ENTRY_DEFAULTS = {
    "no_entries_before": "09:20",     # IST, 5 mins after open
    "no_entries_after": "15:15",      # IST, 15 mins before close
    "or_minutes": 15,                 # opening range: 9:15-9:30
    "interval": "5m",
}


# ============================================================================
# 5. Exit Planner Defaults
# ============================================================================

INDIA_EXIT_DEFAULTS = {
    "flat_by": "15:25",               # IST, 5 mins before close
    "stop": "or-mid",                 # opening-range midpoint
    "target": "2R",                   # twice the risk
}


# ============================================================================
# 6. Yahoo Finance Symbol Helpers
# ============================================================================

def nse_symbol(sym):
    """Add .NS suffix for Yahoo Finance if not already present.

    BSE symbols ending in .BO are left as-is.

    >>> nse_symbol('RELIANCE')
    'RELIANCE.NS'
    >>> nse_symbol('RELIANCE.NS')
    'RELIANCE.NS'
    >>> nse_symbol('reliance.bo')
    'RELIANCE.BO'
    """
    s = sym.strip().upper()
    if s.endswith(".NS") or s.endswith(".BO"):
        return s
    return s + ".NS"


def bse_symbol(sym):
    """Add .BO suffix for Yahoo Finance (BSE) if not already present.

    NSE symbols ending in .NS are left as-is.

    >>> bse_symbol('RELIANCE')
    'RELIANCE.BO'
    >>> bse_symbol('RELIANCE.NS')
    'RELIANCE.NS'
    """
    s = sym.strip().upper()
    if s.endswith(".NS") or s.endswith(".BO"):
        return s
    return s + ".BO"


def strip_suffix(sym):
    """Remove .NS or .BO suffix for display.

    >>> strip_suffix('RELIANCE.NS')
    'RELIANCE'
    >>> strip_suffix('TCS.BO')
    'TCS'
    >>> strip_suffix('INFY')
    'INFY'
    """
    s = sym.strip().upper()
    for sfx in (".NS", ".BO"):
        if s.endswith(sfx):
            return s[: -len(sfx)]
    return s


def yahoo_symbol(sym, exchange="NSE"):
    """Convert a bare ticker to a Yahoo Finance symbol for the given exchange.

    Args:
        sym: stock symbol (e.g. 'RELIANCE')
        exchange: 'NSE' (default) or 'BSE'

    Returns:
        Yahoo-format symbol string.
    """
    s = sym.strip().upper()
    if s.endswith(".NS") or s.endswith(".BO"):
        return s
    if exchange.upper() == "BSE":
        return s + ".BO"
    return s + ".NS"


# ============================================================================
# 7. Circuit Breaker Checker
# ============================================================================

# Standard NSE circuit breaker bands
CIRCUIT_BANDS = (5, 10, 20)


def check_circuit_limits(price, prev_close, limit_pct=20):
    """Check if a stock is near or at its circuit breaker limits.

    NSE applies 5%, 10%, or 20% circuit breaker limits on individual stocks
    (the band depends on the stock; 20% is the widest and most common for
    large-caps). Index stocks in F&O do not have circuit limits but have
    dynamic price bands.

    Args:
        price:      current market price (float)
        prev_close: previous day's closing price (float)
        limit_pct:  the circuit limit band for this stock (default 20)

    Returns:
        dict with keys:
          change_pct    - percentage change from prev_close
          upper_circuit - upper circuit limit price
          lower_circuit - lower circuit limit price
          near_upper    - True if within 2% of the upper circuit
          near_lower    - True if within 2% of the lower circuit
          at_circuit    - True if at or beyond the circuit limit

    >>> r = check_circuit_limits(120.0, 100.0, 20)
    >>> r['change_pct']
    20.0
    >>> r['at_circuit']
    True
    """
    if prev_close <= 0:
        return {
            "change_pct": 0.0,
            "upper_circuit": 0.0,
            "lower_circuit": 0.0,
            "near_upper": False,
            "near_lower": False,
            "at_circuit": False,
        }
    change_pct = ((price - prev_close) / prev_close) * 100
    upper_circuit = prev_close * (1 + limit_pct / 100)
    lower_circuit = prev_close * (1 - limit_pct / 100)
    return {
        "change_pct": round(change_pct, 2),
        "upper_circuit": round(upper_circuit, 2),
        "lower_circuit": round(lower_circuit, 2),
        "near_upper": change_pct > (limit_pct - 2),
        "near_lower": change_pct < -(limit_pct - 2),
        "at_circuit": abs(change_pct) >= limit_pct,
    }


def circuit_band_for(symbol):
    """Return the typical circuit limit band for a symbol.

    Nifty 50 and Next 50 constituents in F&O do not have static circuit
    limits (they use dynamic price bands). Other stocks usually have 20%,
    10%, or 5% bands set by the exchange. This is a rough heuristic --
    always verify from NSE circulars.

    Returns:
        int: 0 (no static circuit, F&O stock), 5, 10, or 20.
    """
    s = strip_suffix(symbol)
    if s in _FNO_STOCKS:
        return 0
    return 20


# A subset of F&O stocks (Nifty 50) that have dynamic price bands, not static circuits.
_FNO_STOCKS = frozenset([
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
])


# ============================================================================
# 8. Popular Indian Brokers Config
# ============================================================================

INDIAN_BROKERS = {
    "zerodha": {
        "name": "Zerodha Kite",
        "api": "kite",
        "paper_available": False,
    },
    "groww": {
        "name": "Groww",
        "api": "groww",
        "paper_available": False,
    },
    "angelone": {
        "name": "Angel One",
        "api": "smartapi",
        "paper_available": False,
    },
    "upstox": {
        "name": "Upstox",
        "api": "upstox",
        "paper_available": True,
    },
    "fyers": {
        "name": "Fyers",
        "api": "fyers",
        "paper_available": True,
    },
    "paper": {
        "name": "Paper Trading",
        "api": "paper",
        "paper_available": True,
    },
}


# ============================================================================
# 9. Currency and Display Helpers
# ============================================================================

CURRENCY_SYMBOL = "Rs."   # Windows cp1252 safe, no unicode rupee sign


def format_inr(amount):
    """Format a number as Indian Rupees with commas (lakh/crore grouping).

    Uses the Indian numbering system: 1,00,000 (1 lakh), 1,00,00,000 (1 crore).

    >>> format_inr(100000)
    'Rs.1,00,000'
    >>> format_inr(1234567.89)
    'Rs.12,34,567.89'
    >>> format_inr(999)
    'Rs.999'
    """
    if amount < 0:
        return "-" + format_inr(-amount)
    whole = int(amount)
    frac = amount - whole
    s = str(whole)
    if len(s) <= 3:
        formatted = s
    else:
        last_three = s[-3:]
        rest = s[:-3]
        groups = []
        while rest:
            groups.append(rest[-2:])
            rest = rest[:-2]
        groups.reverse()
        formatted = ",".join(groups) + "," + last_three
    if abs(frac) >= 0.005:
        return "%s%s.%02d" % (CURRENCY_SYMBOL, formatted, round(frac * 100))
    return "%s%s" % (CURRENCY_SYMBOL, formatted)


def format_inr_short(amount):
    """Format large INR amounts in lakhs/crores for readability.

    >>> format_inr_short(100000)
    'Rs.1.00L'
    >>> format_inr_short(15000000)
    'Rs.1.50Cr'
    >>> format_inr_short(5000)
    'Rs.5,000'
    """
    if amount >= 1e7:
        return "%s%.2fCr" % (CURRENCY_SYMBOL, amount / 1e7)
    if amount >= 1e5:
        return "%s%.2fL" % (CURRENCY_SYMBOL, amount / 1e5)
    return format_inr(amount)


# ============================================================================
# 10. Settlement and Regulatory Info
# ============================================================================

SETTLEMENT_CYCLE = "T+1"       # India moved to T+1 for equities in 2023


def lot_size(symbol):
    """Return the F&O lot size for a symbol, or 1 for cash market.

    In the cash segment you can buy any quantity (lot size = 1).
    In F&O, each stock has a fixed lot size set by NSE. This function returns
    1 for the cash segment; F&O lot sizes change quarterly and should be
    fetched from NSE circulars.

    Args:
        symbol: stock symbol (e.g. 'RELIANCE')

    Returns:
        int: 1 for cash market (always).
    """
    return 1


# ============================================================================
# 11. Adapter: Overlay India Config onto US Tool Defaults
# ============================================================================

def get_config(user_overrides=None):
    """Build a complete config dict for India mode.

    Starts from INDIA_DEFAULT_CONFIG, then applies any user overrides.
    Use this when an existing US tool reads its config.

    Args:
        user_overrides: optional dict of keys to override.

    Returns:
        dict: merged configuration ready for use.
    """
    cfg = dict(INDIA_DEFAULT_CONFIG)
    if user_overrides:
        cfg.update(user_overrides)
    return cfg


def get_entry_config(user_overrides=None):
    """Build entry-timer config for India mode."""
    cfg = dict(INDIA_ENTRY_DEFAULTS)
    if user_overrides:
        cfg.update(user_overrides)
    return cfg


def get_exit_config(user_overrides=None):
    """Build exit-planner config for India mode."""
    cfg = dict(INDIA_EXIT_DEFAULTS)
    if user_overrides:
        cfg.update(user_overrides)
    return cfg


def is_india_mode(config):
    """Check if a config dict indicates India mode.

    Args:
        config: a config dict (from trader/config.json or similar).

    Returns:
        bool: True if market is 'india' or exchange is 'NSE'/'BSE'.
    """
    if not isinstance(config, dict):
        return False
    market = str(config.get("market", "")).lower()
    exchange = str(config.get("exchange", "")).upper()
    return market == "india" or exchange in ("NSE", "BSE")


# ============================================================================
# 12. Quick Sanity Check (run this file directly)
# ============================================================================

if __name__ == "__main__":
    now = ist_now()
    today = now.date()
    ok, reason = trading_day(today)

    print("India NSE Config - Sanity Check")
    print("=" * 50)
    print("IST now:           %s" % now.strftime("%Y-%m-%d %H:%M:%S"))
    print("UTC now:           %s" % utc_now().strftime("%Y-%m-%d %H:%M:%S"))
    print("Market open:       %s IST" % MARKET_OPEN.strftime("%H:%M"))
    print("Market close:      %s IST" % MARKET_CLOSE.strftime("%H:%M"))
    print("Pre-open:          %s - %s IST" % (
        PRE_OPEN_START.strftime("%H:%M"), PRE_OPEN_END.strftime("%H:%M")))
    print("Today trading:     %s%s" % (
        "YES" if ok else "NO",
        " (%s)" % reason if reason else ""))
    print("Next session:      %s" % next_session(today))
    print("Settlement:        %s" % SETTLEMENT_CYCLE)
    print("Currency:          %s (INR)" % CURRENCY_SYMBOL)
    print("Budget:            %s" % format_inr(INDIA_DEFAULT_CONFIG["budget"]))
    print("Broker:            %s" % INDIAN_BROKERS[
        INDIA_DEFAULT_CONFIG["broker"]]["name"])
    print()

    print("Holidays in %d:" % today.year)
    for dt_str, name in sorted(NSE_HOLIDAYS.items()):
        if dt_str.startswith(str(today.year)):
            past = " (past)" if dt_str < today.isoformat() else ""
            print("  %s  %s%s" % (dt_str, name, past))
    print()

    print("Symbol examples:")
    for sym in ("RELIANCE", "TCS.NS", "INFY.BO", "HDFCBANK"):
        print("  %-15s -> NSE: %-18s display: %s" % (
            sym, nse_symbol(sym), strip_suffix(sym)))
    print()

    print("Circuit check (price=118, prev_close=100, band=20%%):")
    r = check_circuit_limits(118.0, 100.0, 20)
    for k, v in sorted(r.items()):
        print("  %-15s %s" % (k, v))
    print()

    print("Format examples:")
    for amt in (999, 50000, 100000, 1234567.89, 15000000):
        print("  %15.2f -> %s  (%s)" % (amt, format_inr(amt), format_inr_short(amt)))
