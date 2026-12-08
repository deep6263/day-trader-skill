"""
Day Trader Skill — Web Dashboard
A Streamlit dashboard for all 11 trading skills.
"""

import streamlit as st
import subprocess
import json
import os
import sys
import time
from pathlib import Path
from datetime import datetime

BASE = Path(__file__).resolve().parent
TRADER_DIR = BASE / "trader"
PYTHON = sys.executable

# Market mode — "india" uses india_market.py, "us" uses the original tools
MARKET_MODE = os.environ.get("TRADER_MARKET", "india")  # default to India

# ── Page config ──────────────────────────────────────────────────────────────
st.set_page_config(
    page_title="Day Trader Dashboard",
    page_icon="📈",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ── Custom CSS ───────────────────────────────────────────────────────────────
st.markdown("""
<style>
    @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap');

    .stApp { font-family: 'Inter', sans-serif; }

    /* Header */
    .dash-header {
        background: linear-gradient(135deg, #0f0f23 0%, #1a1a3e 50%, #0d2137 100%);
        padding: 1.5rem 2rem;
        border-radius: 12px;
        margin-bottom: 1.5rem;
        border: 1px solid rgba(100, 200, 255, 0.15);
    }
    .dash-header h1 {
        color: #e0e6ff;
        font-size: 1.8rem;
        margin: 0;
        font-weight: 700;
    }
    .dash-header p {
        color: #8892b0;
        margin: 0.3rem 0 0 0;
        font-size: 0.95rem;
    }

    /* Metric cards */
    .metric-card {
        background: linear-gradient(145deg, #ffffff 0%, #f8f9fc 100%);
        border: 1px solid #e2e8f0;
        border-radius: 10px;
        padding: 1.2rem 1.4rem;
        text-align: center;
        box-shadow: 0 1px 3px rgba(0,0,0,0.06);
        transition: transform 0.2s, box-shadow 0.2s;
    }
    .metric-card:hover {
        transform: translateY(-2px);
        box-shadow: 0 4px 12px rgba(0,0,0,0.1);
    }
    .metric-card .value {
        font-size: 2rem;
        font-weight: 700;
        color: #1a1a2e;
        line-height: 1.2;
    }
    .metric-card .label {
        font-size: 0.8rem;
        color: #64748b;
        text-transform: uppercase;
        letter-spacing: 0.05em;
        margin-top: 0.3rem;
    }

    /* Setup badges */
    .setup-badge {
        display: inline-block;
        padding: 0.2rem 0.6rem;
        border-radius: 20px;
        font-size: 0.75rem;
        font-weight: 600;
        margin: 0.1rem;
    }
    .badge-oversold { background: #fee2e2; color: #991b1b; }
    .badge-breakout { background: #dcfce7; color: #166534; }
    .badge-flag { background: #dbeafe; color: #1e40af; }
    .badge-bounce { background: #fef3c7; color: #92400e; }
    .badge-reclaimed { background: #f3e8ff; color: #6b21a8; }

    /* Status pill */
    .status-pass { background: #dcfce7; color: #166534; padding: 0.2rem 0.8rem; border-radius: 20px; font-weight: 600; font-size: 0.85rem; }
    .status-block { background: #fee2e2; color: #991b1b; padding: 0.2rem 0.8rem; border-radius: 20px; font-weight: 600; font-size: 0.85rem; }
    .status-wait { background: #fef3c7; color: #92400e; padding: 0.2rem 0.8rem; border-radius: 20px; font-weight: 600; font-size: 0.85rem; }

    /* Sidebar styling */
    section[data-testid="stSidebar"] {
        background: linear-gradient(180deg, #0f0f23 0%, #1a1a3e 100%);
    }
    section[data-testid="stSidebar"] .stMarkdown h1,
    section[data-testid="stSidebar"] .stMarkdown h2,
    section[data-testid="stSidebar"] .stMarkdown h3 {
        color: #e0e6ff !important;
    }
    section[data-testid="stSidebar"] .stMarkdown p,
    section[data-testid="stSidebar"] .stMarkdown li,
    section[data-testid="stSidebar"] label {
        color: #8892b0 !important;
    }

    /* Table tweaks */
    .stDataFrame { border-radius: 8px; overflow: hidden; }
</style>
""", unsafe_allow_html=True)


# ── Helpers ──────────────────────────────────────────────────────────────────

def run_tool(script, args, timeout=300):
    """Run a trader tool and return (exit_code, stdout, stderr)."""
    cmd = [PYTHON, str(BASE / script)] + args
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, cwd=str(BASE))
        return r.returncode, r.stdout, r.stderr
    except subprocess.TimeoutExpired:
        return -1, "", "Timed out after %ds" % timeout
    except Exception as e:
        return -1, "", str(e)


def load_json_file(path):
    """Load a JSON file, return None if missing."""
    fp = Path(path)
    if not fp.exists():
        return None
    with open(fp, encoding="utf-8") as fh:
        return json.load(fh)


def setup_badge(setup):
    """Return an HTML badge for a setup type."""
    labels = {
        "oversold": ("Oversold", "badge-oversold"),
        "breakout_20d": ("20d Breakout", "badge-breakout"),
        "flag": ("Bull Flag", "badge-flag"),
        "bounce": ("Bounce", "badge-bounce"),
        "reclaimed_20d": ("Reclaimed 20d", "badge-reclaimed"),
    }
    label, cls = labels.get(setup, (setup, "badge-flag"))
    return f'<span class="setup-badge {cls}">{label}</span>'


def fmt_volume(v):
    if v >= 1_000_000_000:
        return f"{v / 1_000_000_000:.1f}B"
    if v >= 1_000_000:
        return f"{v / 1_000_000:.1f}M"
    if v >= 1_000:
        return f"{v / 1_000:.0f}K"
    return str(v)


def fmt_price(p, currency="$"):
    return f"{currency}{p:,.2f}"


# ── Sidebar ──────────────────────────────────────────────────────────────────

with st.sidebar:
    st.markdown("## 📈 Day Trader")
    st.markdown("---")

    market = st.radio("Market", ["🇮🇳 India (NSE)", "🇺🇸 US (NYSE/NASDAQ)"], index=0)
    is_india = market.startswith("🇮🇳")

    st.markdown("---")

    if is_india:
        pages_list = [
            "🏠 Dashboard",
            "🚀 Auto Scanner",
            "📊 Backtest",
            "🔍 Scanner",
            "🎯 Signals & Scoring",
            "📊 Sector Rotation",
            "📐 VWAP & Levels",
            "📰 News Monitor",
            "⚙️ Settings",
        ]
    else:
        pages_list = [
            "🏠 Dashboard",
            "🔍 Scanner",
            "📰 News Monitor",
            "📊 Analyst",
            "🏛️ Pelosi Tracker",
            "⚙️ Settings",
        ]

    page = st.radio(
        "Navigate",
        pages_list,
        label_visibility="collapsed",
    )

    st.markdown("---")
    st.markdown("##### Status")

    watchlist = load_json_file(TRADER_DIR / "watchlist.json")
    config = load_json_file(TRADER_DIR / "config.json")
    plan = load_json_file(TRADER_DIR / "plan.json")

    if watchlist:
        mkt_tag = watchlist.get("market", "US")
        st.markdown(f"✅ Watchlist: **{len(watchlist.get('hits', []))}** hits ({mkt_tag})")
    else:
        st.markdown("⬜ Watchlist: not loaded")

    if config:
        paper = "🟢 Paper" if config.get("paper", True) else "🔴 LIVE"
        st.markdown(f"Mode: **{paper}**")
    else:
        st.markdown("⬜ Config: default")

    if plan:
        st.markdown(f"📋 Plan: **{plan.get('symbol', '?')}** {plan.get('date', '')}")
    else:
        st.markdown("⬜ No active plan")

    if is_india:
        st.markdown("🕐 Market: **9:15 AM – 3:30 PM IST**")
        st.markdown("💱 Currency: **₹ INR**")
    else:
        st.markdown("🕐 Market: **9:30 AM – 4:00 PM ET**")
        st.markdown("💱 Currency: **$ USD**")

    st.markdown("---")
    st.caption("MIT · Not financial advice")


# ══════════════════════════════════════════════════════════════════════════════
#  DASHBOARD PAGE
# ══════════════════════════════════════════════════════════════════════════════

if page == "🏠 Dashboard":

    market_label = "🇮🇳 NSE/BSE · Indian Market" if is_india else "🇺🇸 NYSE/NASDAQ · US Market"
    currency = "₹" if is_india else "$"

    st.markdown(f"""
    <div class="dash-header">
        <h1>📈 Day Trader Dashboard</h1>
        <p>{market_label} · scan charts, track news, time entries, replay outcomes</p>
    </div>
    """, unsafe_allow_html=True)

    # ── Top metrics ──
    watchlist = load_json_file(TRADER_DIR / "watchlist.json")

    if watchlist:
        hits = watchlist.get("hits", [])
        setups = {}
        for h in hits:
            for s in h.get("setups", []):
                setups[s] = setups.get(s, 0) + 1

        oversold = [h for h in hits if "oversold" in h.get("setups", [])]
        breakouts = [h for h in hits if "breakout_20d" in h.get("setups", [])]
        flags = [h for h in hits if "flag" in h.get("setups", [])]

        c1, c2, c3, c4, c5 = st.columns(5)
        with c1:
            st.markdown(f"""<div class="metric-card">
                <div class="value">{watchlist.get('universe', 0):,}</div>
                <div class="label">Universe</div>
            </div>""", unsafe_allow_html=True)
        with c2:
            st.markdown(f"""<div class="metric-card">
                <div class="value">{watchlist.get('scanned', 0):,}</div>
                <div class="label">Scanned</div>
            </div>""", unsafe_allow_html=True)
        with c3:
            st.markdown(f"""<div class="metric-card">
                <div class="value">{len(hits)}</div>
                <div class="label">Setups Found</div>
            </div>""", unsafe_allow_html=True)
        with c4:
            st.markdown(f"""<div class="metric-card">
                <div class="value">{len(oversold)}</div>
                <div class="label">Oversold</div>
            </div>""", unsafe_allow_html=True)
        with c5:
            st.markdown(f"""<div class="metric-card">
                <div class="value">{len(breakouts)}</div>
                <div class="label">Breakouts</div>
            </div>""", unsafe_allow_html=True)

        st.markdown("")

        # ── Setup distribution chart ──
        import plotly.express as px
        import plotly.graph_objects as go
        import pandas as pd

        col_chart, col_rsi = st.columns(2)

        with col_chart:
            st.markdown("#### Setup Distribution")
            setup_labels = {
                "oversold": "Oversold",
                "breakout_20d": "20d Breakout",
                "flag": "Bull Flag",
                "bounce": "Bounce",
                "reclaimed_20d": "Reclaimed 20d",
            }
            setup_colors = {
                "Oversold": "#ef4444",
                "20d Breakout": "#22c55e",
                "Bull Flag": "#3b82f6",
                "Bounce": "#f59e0b",
                "Reclaimed 20d": "#a855f7",
            }
            df_setup = pd.DataFrame([
                {"Setup": setup_labels.get(k, k), "Count": v}
                for k, v in sorted(setups.items(), key=lambda x: -x[1])
            ])
            if not df_setup.empty:
                fig = px.pie(
                    df_setup, values="Count", names="Setup",
                    color="Setup",
                    color_discrete_map=setup_colors,
                    hole=0.45,
                )
                fig.update_layout(
                    margin=dict(t=10, b=10, l=10, r=10),
                    height=320,
                    showlegend=True,
                    legend=dict(orientation="h", y=-0.15),
                    font=dict(family="Inter"),
                )
                fig.update_traces(textinfo="value+percent", textfont_size=12)
                st.plotly_chart(fig, use_container_width=True)

        with col_rsi:
            st.markdown("#### RSI Distribution (Top 50)")
            top50 = hits[:50]
            rsi_vals = [h["rsi"] for h in top50 if h.get("rsi") is not None]
            if rsi_vals:
                fig2 = go.Figure()
                fig2.add_trace(go.Histogram(
                    x=rsi_vals, nbinsx=20,
                    marker_color="#6366f1",
                    opacity=0.85,
                ))
                fig2.add_vline(x=30, line_dash="dash", line_color="#ef4444",
                               annotation_text="Oversold (30)")
                fig2.add_vline(x=70, line_dash="dash", line_color="#22c55e",
                               annotation_text="Overbought (70)")
                fig2.update_layout(
                    xaxis_title="RSI",
                    yaxis_title="Count",
                    margin=dict(t=10, b=10, l=10, r=10),
                    height=320,
                    font=dict(family="Inter"),
                    bargap=0.05,
                )
                st.plotly_chart(fig2, use_container_width=True)

        # ── Top movers table ──
        st.markdown("#### Top Watchlist Hits")
        st.caption(f"Scan: {watchlist.get('mode', '')} · As of: {watchlist.get('as_of', '')} · Source: {watchlist.get('source', 'yahoo')}")

        table_data = []
        for h in hits[:30]:
            badges = " ".join(setup_badge(s) for s in h.get("setups", []))
            table_data.append({
                "Symbol": h["symbol"],
                "Price": fmt_price(h["price"], currency),
                "RSI": f"{h.get('rsi', 0):.1f}",
                "Volume": fmt_volume(h.get("volume", 0)),
                "Setups": badges,
            })

        if table_data:
            header = "| Symbol | Price | RSI | Volume | Setups |\n|---|---|---|---|---|\n"
            rows = "\n".join(
                f"| **{r['Symbol']}** | {r['Price']} | {r['RSI']} | {r['Volume']} | {r['Setups']} |"
                for r in table_data
            )
            st.markdown(header + rows, unsafe_allow_html=True)

        # ── Price vs Volume scatter ──
        st.markdown("#### Price vs Volume (Top 100)")
        top100 = hits[:100]
        df_pv = pd.DataFrame(top100)
        if not df_pv.empty and "price" in df_pv.columns and "volume" in df_pv.columns:
            df_pv["primary_setup"] = df_pv["setups"].apply(lambda x: x[0] if x else "unknown")
            df_pv["setup_label"] = df_pv["primary_setup"].map(
                {"oversold": "Oversold", "breakout_20d": "20d Breakout",
                 "flag": "Bull Flag", "bounce": "Bounce", "reclaimed_20d": "Reclaimed 20d"}
            ).fillna(df_pv["primary_setup"])
            fig3 = px.scatter(
                df_pv, x="price", y="volume", color="setup_label",
                hover_data=["symbol", "rsi"],
                color_discrete_map={
                    "Oversold": "#ef4444", "20d Breakout": "#22c55e",
                    "Bull Flag": "#3b82f6", "Bounce": "#f59e0b",
                    "Reclaimed 20d": "#a855f7",
                },
                labels={"price": "Price ($)", "volume": "Volume", "setup_label": "Setup"},
            )
            fig3.update_layout(
                margin=dict(t=10, b=10, l=10, r=10),
                height=400,
                font=dict(family="Inter"),
                yaxis=dict(type="log"),
            )
            fig3.update_traces(marker=dict(size=10, opacity=0.7, line=dict(width=1, color="white")))
            st.plotly_chart(fig3, use_container_width=True)

    else:
        st.info("No watchlist loaded yet. Go to **🔍 Scanner** and run a scan first.")


# ══════════════════════════════════════════════════════════════════════════════
#  AUTO SCANNER PAGE (India — Pro Scanner with Targets & SL)
# ══════════════════════════════════════════════════════════════════════════════

elif page == "🚀 Auto Scanner":

    # Custom CSS for signal cards
    st.markdown("""
    <style>
    .signal-header {
        padding: 1.2rem 1.5rem;
        border-radius: 12px;
        margin-bottom: 1.5rem;
        background: linear-gradient(135deg, #1a1a2e 0%, #16213e 100%);
        border: 1px solid #334155;
    }
    .signal-header h1 { margin: 0; font-size: 1.8rem; }
    .signal-header p  { margin: 0.3rem 0 0; opacity: 0.7; font-size: 0.95rem; }
    .buy-card {
        background: linear-gradient(135deg, #064e3b22, #06543622);
        border: 1px solid #10b981;
        border-radius: 10px;
        padding: 1rem 1.2rem;
        margin-bottom: 0.8rem;
    }
    .sell-card {
        background: linear-gradient(135deg, #7f1d1d22, #6b1a1a22);
        border: 1px solid #ef4444;
        border-radius: 10px;
        padding: 1rem 1.2rem;
        margin-bottom: 0.8rem;
    }
    .signal-badge-buy {
        background: #10b981; color: white; padding: 2px 10px;
        border-radius: 12px; font-weight: 700; font-size: 0.8rem;
    }
    .signal-badge-strongbuy {
        background: #059669; color: white; padding: 2px 10px;
        border-radius: 12px; font-weight: 700; font-size: 0.8rem;
    }
    .signal-badge-sell {
        background: #ef4444; color: white; padding: 2px 10px;
        border-radius: 12px; font-weight: 700; font-size: 0.8rem;
    }
    .signal-badge-strongsell {
        background: #dc2626; color: white; padding: 2px 10px;
        border-radius: 12px; font-weight: 700; font-size: 0.8rem;
    }
    .score-ring {
        display: inline-flex; align-items: center; justify-content: center;
        width: 42px; height: 42px; border-radius: 50%;
        font-weight: 700; font-size: 0.9rem;
    }
    .score-high   { border: 3px solid #10b981; color: #10b981; }
    .score-medium { border: 3px solid #f59e0b; color: #f59e0b; }
    .score-low    { border: 3px solid #ef4444; color: #ef4444; }
    .summary-stat {
        text-align: center; padding: 1rem;
        background: #1e293b; border-radius: 10px; border: 1px solid #334155;
    }
    .summary-stat h2 { margin: 0; font-size: 2rem; }
    .summary-stat p  { margin: 0; opacity: 0.6; font-size: 0.85rem; }
    .target-box {
        background: #1e293b; border-radius: 8px; padding: 0.6rem;
        text-align: center; border: 1px solid #334155;
    }
    .target-box .label { font-size: 0.7rem; opacity: 0.5; text-transform: uppercase; }
    .target-box .value { font-size: 1.05rem; font-weight: 600; }
    </style>
    """, unsafe_allow_html=True)

    st.markdown("""
    <div class="signal-header">
        <h1>🚀 Auto Scanner — NSE Buy/Sell Signals</h1>
        <p>15+ Indicators · Auto Entry, Stop-Loss & Targets · Intraday / Swing / Long-term</p>
    </div>
    """, unsafe_allow_html=True)

    # ── Controls ──
    col_mode, col_scope, col_filter = st.columns(3)
    with col_mode:
        scan_mode = st.selectbox("Horizon", ["All", "Intraday", "Swing", "Long-term"], index=0)
    with col_scope:
        scan_scope = st.selectbox("Scope", ["NIFTY 50", "NIFTY 100", "Full Universe (2000+)", "Custom"], index=0)
    with col_filter:
        min_score_auto = st.slider("Min score", 0, 100, 50, key="auto_min_score")

    if scan_scope == "Custom":
        custom_syms = st.text_input("Symbols (comma-separated)", placeholder="RELIANCE, TCS, INFY, HDFCBANK")
    else:
        custom_syms = ""

    col_price, col_vol, col_btn = st.columns([1, 1, 1])
    with col_price:
        auto_min_price = st.number_input("Min price (Rs.)", value=10.0, step=5.0, key="auto_price")
    with col_vol:
        auto_min_vol = st.number_input("Min volume", value=100000, step=50000, key="auto_vol")
    with col_btn:
        st.markdown("<br>", unsafe_allow_html=True)
        run_scan = st.button("🚀 Run Full Scan", key="run_auto_scan", type="primary", use_container_width=True)

    if run_scan:
        mode_arg = scan_mode.lower().replace("-", "").replace(" ", "")
        if mode_arg == "long-term" or mode_arg == "longterm":
            mode_arg = "longterm"

        args = [mode_arg, "--min-price", str(auto_min_price), "--min-volume", str(int(auto_min_vol)),
                "--min-score", str(min_score_auto), "--json"]

        if scan_scope == "Custom" and custom_syms:
            args += ["--symbols", custom_syms.replace(" ", "")]
        elif scan_scope == "NIFTY 50":
            from india_market import NIFTY_50
            args += ["--symbols", ",".join(NIFTY_50)]
        elif scan_scope == "NIFTY 100":
            from india_market import NIFTY_50, NIFTY_NEXT_50
            args += ["--symbols", ",".join(NIFTY_50 + NIFTY_NEXT_50)]

        with st.spinner("🔍 Scanning stocks... this may take 2-5 minutes."):
            code, out, err = run_tool("india_scanner_pro.py", args, timeout=900)

        # Extract JSON from output (scanner prints progress text before JSON)
        data = None
        if out:
            # Find the JSON object in the output
            json_start = out.find("{")
            if json_start >= 0:
                json_text = out[json_start:]
                try:
                    data = json.loads(json_text)
                except json.JSONDecodeError:
                    pass

        if data:
            signals_path = TRADER_DIR / "signals.json"
            os.makedirs(TRADER_DIR, exist_ok=True)
            with open(signals_path, "w", encoding="utf-8") as fh:
                json.dump(data, fh, indent=2)
            st.rerun()
        else:
            st.error("Scan failed. " + (err or out or "Unknown error")[:500])

    # ── Display saved results ──
    signals = load_json_file(TRADER_DIR / "signals.json")
    if signals:
        import plotly.graph_objects as go
        import plotly.express as px
        import pandas as pd

        # Count totals
        all_items = []
        for h in ["intraday", "swing", "longterm"]:
            for item in signals.get(h, []):
                item["_horizon"] = h
                all_items.append(item)

        total_buy = sum(1 for i in all_items if "BUY" in i.get("signal", ""))
        total_sell = sum(1 for i in all_items if "SELL" in i.get("signal", ""))
        top_score = max((i.get("score", 0) for i in all_items), default=0)

        # Summary bar
        s1, s2, s3, s4 = st.columns(4)
        with s1:
            st.markdown(f'<div class="summary-stat"><h2>{len(all_items)}</h2><p>Total Signals</p></div>', unsafe_allow_html=True)
        with s2:
            st.markdown(f'<div class="summary-stat"><h2 style="color:#10b981">{total_buy}</h2><p>BUY Signals</p></div>', unsafe_allow_html=True)
        with s3:
            st.markdown(f'<div class="summary-stat"><h2 style="color:#ef4444">{total_sell}</h2><p>SELL Signals</p></div>', unsafe_allow_html=True)
        with s4:
            st.markdown(f'<div class="summary-stat"><h2 style="color:#f59e0b">{top_score}</h2><p>Top Score</p></div>', unsafe_allow_html=True)

        st.markdown("")

        # Top pick highlight
        top_picks = [i for i in all_items if i.get("top_pick")]
        if top_picks:
            tp = top_picks[0]
            st.info(
                f"🏆 **Today's Top Pick: {tp.get('symbol', '')}** — "
                f"{tp.get('signal', '')} at Rs.{tp.get('entry', 0):,.2f} | "
                f"Quality Score: {tp.get('score', 0)}/100 | "
                f"R:R {tp.get('risk_reward', 'N/A')} | "
                f"Setup: {tp.get('setup', 'N/A')}"
            )

        # ── Tab view for each horizon ──
        horizon_map = {
            "intraday": ("Intraday", "5-min bars, same-day trades"),
            "swing":    ("Swing — Pullback Strategy", "Backtest-proven: 65.9% WR, 2.01 PF"),
            "longterm": ("Long-term", "Daily bars, hold weeks-months"),
        }
        available_horizons = [h for h in ["intraday", "swing", "longterm"] if signals.get(h)]
        if available_horizons:
            tab_labels = [f"{'⚡' if h=='intraday' else '📈' if h=='swing' else '🏦'} {horizon_map[h][0]} ({len(signals[h])})" for h in available_horizons]
            tabs = st.tabs(tab_labels)

            for tab, horizon in zip(tabs, available_horizons):
                with tab:
                    items = signals[horizon]
                    buys = sorted([i for i in items if "BUY" in i.get("signal", "")], key=lambda x: -x.get("score", 0))
                    sells = sorted([i for i in items if "SELL" in i.get("signal", "")], key=lambda x: x.get("score", 0))

                    if buys:
                        st.markdown(f"### 🟢 BUY Signals — {len(buys)} stocks")
                        # Summary table
                        buy_rows = []
                        for b in buys:
                            score = b.get("score", 0)
                            price = b.get("price", 0)
                            entry = b.get("entry", 0)
                            sl = b.get("sl", 0)
                            t1 = b.get("target1", 0)
                            t2 = b.get("target2", 0)
                            rr = b.get("risk_reward", "N/A")
                            risk_pct = abs(entry - sl) / entry * 100 if entry else 0
                            reward_pct = abs(t1 - entry) / entry * 100 if entry else 0
                            buy_rows.append({
                                "Symbol": b.get("symbol", ""),
                                "Signal": b.get("signal", ""),
                                "Score": score,
                                "Price (Rs.)": round(price, 2),
                                "Entry (Rs.)": round(entry, 2),
                                "Stop Loss (Rs.)": round(sl, 2),
                                "Target 1 (Rs.)": round(t1, 2),
                                "Target 2 (Rs.)": round(t2, 2),
                                "Risk %": round(risk_pct, 1),
                                "Reward %": round(reward_pct, 1),
                                "R:R": rr,
                                "Setup": b.get("setup", ""),
                            })
                        df_buy = pd.DataFrame(buy_rows)

                        # Color-code the dataframe
                        def style_signal(val):
                            if val == "STRONG_BUY":
                                return "background-color: #059669; color: white; font-weight: bold"
                            elif val == "BUY":
                                return "background-color: #10b98155; font-weight: bold"
                            return ""

                        st.dataframe(
                            df_buy,
                            hide_index=True,
                            use_container_width=True,
                            column_config={
                                "Score": st.column_config.ProgressColumn(
                                    "Score", min_value=0, max_value=100, format="%d",
                                ),
                                "Price (Rs.)": st.column_config.NumberColumn(format="%.2f"),
                                "Entry (Rs.)": st.column_config.NumberColumn(format="%.2f"),
                                "Stop Loss (Rs.)": st.column_config.NumberColumn(format="%.2f"),
                                "Target 1 (Rs.)": st.column_config.NumberColumn(format="%.2f"),
                                "Target 2 (Rs.)": st.column_config.NumberColumn(format="%.2f"),
                                "Risk %": st.column_config.NumberColumn(format="%.1f%%"),
                                "Reward %": st.column_config.NumberColumn(format="%.1f%%"),
                            },
                        )

                        # Detail cards for top picks
                        st.markdown("#### 📋 Top Picks — Detailed View")
                        for b in buys[:8]:
                            score = b.get("score", 0)
                            sig = b.get("signal", "BUY")
                            is_top = b.get("top_pick", False)
                            trend_label = b.get("trend", "")
                            pb_label = b.get("pullback", "")

                            icon = "🏆" if is_top else ("🔥" if score >= 80 else "✅")
                            label_extra = "  ⭐ TOP PICK" if is_top else ""
                            expanded_default = is_top or score >= 90

                            with st.expander(
                                f"{icon} {b.get('symbol', '')}  —  {sig}  |  Quality: {score}/100{label_extra}  |  Rs.{b.get('price', 0):,.2f}",
                                expanded=expanded_default
                            ):
                                if is_top:
                                    st.success("🏆 **TOP PICK** — Highest quality score. This stock has the strongest pullback-in-trend setup among all scanned.")

                                # Price & Signal row
                                m1, m2, m3, m4, m5 = st.columns(5)
                                with m1:
                                    st.metric("💰 Entry Price", f"Rs.{b.get('entry', 0):,.2f}")
                                with m2:
                                    entry_v = b.get("entry", 0)
                                    sl_v = b.get("sl", 0)
                                    sl_pct = abs(entry_v - sl_v) / entry_v * 100 if entry_v else 0
                                    st.metric("🛑 Stop Loss", f"Rs.{sl_v:,.2f}", delta=f"-{sl_pct:.1f}%", delta_color="inverse")
                                with m3:
                                    t1_v = b.get("target1", 0)
                                    t1_pct = abs(t1_v - entry_v) / entry_v * 100 if entry_v else 0
                                    st.metric("🎯 Target 1", f"Rs.{t1_v:,.2f}", delta=f"+{t1_pct:.1f}%")
                                with m4:
                                    t2_v = b.get("target2", 0)
                                    t2_pct = abs(t2_v - entry_v) / entry_v * 100 if entry_v else 0
                                    st.metric("🎯 Target 2", f"Rs.{t2_v:,.2f}", delta=f"+{t2_pct:.1f}%")
                                with m5:
                                    st.metric("⚖️ Risk : Reward", b.get("risk_reward", "N/A"))

                                # Quality breakdown
                                qb1, qb2, qb3, qb4 = st.columns(4)
                                with qb1:
                                    trend_icon = "🟢" if trend_label == "strong" else ("🟡" if trend_label == "moderate" else "⚪")
                                    st.markdown(f"**Trend:** {trend_icon} {trend_label.title() if trend_label else 'N/A'}")
                                with qb2:
                                    pb_icon = "🎯" if pb_label == "tight" else "📍"
                                    st.markdown(f"**Pullback:** {pb_icon} {pb_label.title() if pb_label else 'N/A'}")
                                with qb3:
                                    st.markdown(f"**RSI:** {b.get('rsi', 'N/A')}")
                                with qb4:
                                    vol_r = b.get("volume_ratio")
                                    st.markdown(f"**Volume:** {vol_r:.1f}x avg" if vol_r else "**Volume:** N/A")

                                info_cols = st.columns(3)
                                with info_cols[0]:
                                    st.markdown(f"**Sector:** {b.get('sector', 'N/A')}")
                                with info_cols[1]:
                                    st.markdown(f"**Setup:** {b.get('setup', 'N/A')}")
                                with info_cols[2]:
                                    rr_str = b.get("risk_reward", "N/A")
                                    st.markdown(f"**Risk %:** {b.get('risk_pct', 0):.1f}%")

                                reasons = b.get("reasons", [])
                                if reasons:
                                    st.markdown("**📝 Why this signal:**")
                                    for r in reasons:
                                        if "TOP PICK" in r:
                                            st.markdown(f"  🏆 {r}")
                                        else:
                                            st.markdown(f"  ✓ {r}")

                    if sells:
                        st.markdown(f"### 🔴 SELL Signals — {len(sells)} stocks")
                        sell_rows = []
                        for s in sells:
                            price = s.get("price", 0)
                            entry = s.get("entry", 0)
                            sl = s.get("sl", 0)
                            t1 = s.get("target1", 0)
                            sell_rows.append({
                                "Symbol": s.get("symbol", ""),
                                "Signal": s.get("signal", ""),
                                "Score": s.get("score", 0),
                                "Price (Rs.)": round(price, 2),
                                "Entry (Rs.)": round(entry, 2),
                                "Stop Loss (Rs.)": round(sl, 2),
                                "Target 1 (Rs.)": round(t1, 2),
                                "Setup": s.get("setup", ""),
                            })
                        df_sell = pd.DataFrame(sell_rows)
                        st.dataframe(
                            df_sell, hide_index=True, use_container_width=True,
                            column_config={
                                "Score": st.column_config.ProgressColumn(
                                    "Score", min_value=0, max_value=100, format="%d",
                                ),
                                "Price (Rs.)": st.column_config.NumberColumn(format="%.2f"),
                                "Entry (Rs.)": st.column_config.NumberColumn(format="%.2f"),
                                "Stop Loss (Rs.)": st.column_config.NumberColumn(format="%.2f"),
                                "Target 1 (Rs.)": st.column_config.NumberColumn(format="%.2f"),
                            },
                        )

                        for s in sells[:5]:
                            score_s = s.get("score", 0)
                            is_top_s = s.get("top_pick", False)
                            icon_s = "🏆" if is_top_s else "🔻"
                            label_s = "  ⭐ TOP PICK" if is_top_s else ""
                            with st.expander(f"{icon_s} {s.get('symbol', '')} — {s.get('signal', '')} | Quality: {score_s}/100{label_s}"):
                                if is_top_s:
                                    st.error("🏆 **TOP PICK** — Strongest short setup among all scanned.")
                                c1, c2, c3, c4 = st.columns(4)
                                with c1:
                                    st.metric("Entry", f"Rs.{s.get('entry', 0):,.2f}")
                                with c2:
                                    st.metric("Stop Loss", f"Rs.{s.get('sl', 0):,.2f}")
                                with c3:
                                    st.metric("Target 1", f"Rs.{s.get('target1', 0):,.2f}")
                                with c4:
                                    st.metric("R:R", s.get("risk_reward", "N/A"))
                                # Quality info
                                qi1, qi2, qi3 = st.columns(3)
                                with qi1:
                                    t_lbl = s.get("trend", "")
                                    st.markdown(f"**Trend:** {t_lbl.title() if t_lbl else 'N/A'}")
                                with qi2:
                                    st.markdown(f"**RSI:** {s.get('rsi', 'N/A')}")
                                with qi3:
                                    st.markdown(f"**Setup:** {s.get('setup', 'N/A')}")
                                reasons = s.get("reasons", [])
                                if reasons:
                                    for r in reasons:
                                        if "TOP PICK" in r:
                                            st.markdown(f"  🏆 {r}")
                                        else:
                                            st.markdown(f"  ✗ {r}")

        # ── Charts section ──
        st.markdown("---")
        st.markdown("### 📊 Signal Overview")
        chart_col1, chart_col2 = st.columns(2)

        with chart_col1:
            # Pie chart: BUY vs SELL distribution
            pie_data = {"BUY": total_buy, "SELL": total_sell}
            fig_pie = go.Figure(data=[go.Pie(
                labels=list(pie_data.keys()),
                values=list(pie_data.values()),
                marker_colors=["#10b981", "#ef4444"],
                hole=0.45,
                textinfo="label+value+percent",
                textfont_size=14,
            )])
            fig_pie.update_layout(
                title="Buy vs Sell Distribution",
                height=350, margin=dict(t=50, b=10, l=10, r=10),
                paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                font_color="white",
            )
            st.plotly_chart(fig_pie, use_container_width=True)

        with chart_col2:
            # Bar chart: signals per horizon
            bar_data = []
            for h in ["intraday", "swing", "longterm"]:
                items_h = signals.get(h, [])
                h_buy = sum(1 for i in items_h if "BUY" in i.get("signal", ""))
                h_sell = sum(1 for i in items_h if "SELL" in i.get("signal", ""))
                label = horizon_map[h][0]
                bar_data.append({"Horizon": label, "BUY": h_buy, "SELL": h_sell})
            df_bar = pd.DataFrame(bar_data)
            fig_bar = go.Figure()
            fig_bar.add_trace(go.Bar(name="BUY", x=df_bar["Horizon"], y=df_bar["BUY"], marker_color="#10b981"))
            fig_bar.add_trace(go.Bar(name="SELL", x=df_bar["Horizon"], y=df_bar["SELL"], marker_color="#ef4444"))
            fig_bar.update_layout(
                barmode="group", title="Signals by Horizon",
                height=350, margin=dict(t=50, b=10),
                paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                font_color="white", xaxis_title="", yaxis_title="Count",
            )
            st.plotly_chart(fig_bar, use_container_width=True)

        # Score distribution
        scores = [i.get("score", 0) for i in all_items if i.get("score")]
        if scores:
            fig_hist = go.Figure()
            buy_scores = [i.get("score", 0) for i in all_items if "BUY" in i.get("signal", "")]
            sell_scores = [i.get("score", 0) for i in all_items if "SELL" in i.get("signal", "")]
            if buy_scores:
                fig_hist.add_trace(go.Histogram(x=buy_scores, nbinsx=10, name="BUY", marker_color="#10b981", opacity=0.7))
            if sell_scores:
                fig_hist.add_trace(go.Histogram(x=sell_scores, nbinsx=10, name="SELL", marker_color="#ef4444", opacity=0.7))
            fig_hist.update_layout(
                barmode="overlay", title="Score Distribution",
                xaxis_title="Score", yaxis_title="Count",
                height=300, margin=dict(t=50, b=10),
                paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                font_color="white",
            )
            st.plotly_chart(fig_hist, use_container_width=True)

        # Top picks quick summary
        st.markdown("### 🏆 Top Picks Across All Horizons")
        top_all = sorted(all_items, key=lambda x: -x.get("score", 0))[:5]
        if top_all:
            cols = st.columns(len(top_all))
            for col, pick in zip(cols, top_all):
                with col:
                    score = pick.get("score", 0)
                    is_buy = "BUY" in pick.get("signal", "")
                    is_top = pick.get("top_pick", False)
                    horizon_emoji = "⚡" if pick.get("_horizon") == "intraday" else "📈" if pick.get("_horizon") == "swing" else "🏦"
                    border_color = "#10b981" if is_buy else "#ef4444"
                    score_color = "#10b981" if is_buy else "#ef4444"
                    sig_label = pick.get("signal", "")
                    top_badge = "🏆 " if is_top else ""
                    trend_label = pick.get("trend", "")
                    trend_tag = f'<div style="font-size:0.7rem; opacity:0.5;">{trend_label.title()} trend</div>' if trend_label else ""
                    st.markdown(f"""
                    <div style="text-align:center; padding:1rem; background:#1e293b; border-radius:10px; border:1px solid {border_color};">
                        <div style="font-size:1.3rem; font-weight:700;">{top_badge}{pick.get('symbol', '')}</div>
                        <div style="font-size:0.8rem; opacity:0.6;">{horizon_emoji} {pick.get('_horizon', '').title()} | {sig_label}</div>
                        {trend_tag}
                        <div style="font-size:1.8rem; font-weight:700; color:{score_color}; margin:0.5rem 0;">{score}</div>
                        <div style="font-size:0.75rem; opacity:0.5;">Quality Score</div>
                        <div style="margin-top:0.5rem; font-size:0.85rem;">Rs.{pick.get('price', 0):,.2f}</div>
                        <div style="font-size:0.75rem; color:{score_color};">R:R {pick.get('risk_reward', 'N/A')}</div>
                    </div>
                    """, unsafe_allow_html=True)

    else:
        st.markdown("""
        <div style="text-align:center; padding:3rem 1rem; background:#1e293b; border-radius:12px; border:1px dashed #475569; margin:2rem 0;">
            <div style="font-size:3rem;">🔍</div>
            <h3 style="margin:1rem 0 0.5rem;">No Scan Results Yet</h3>
            <p style="opacity:0.6;">Select your scope and horizon above, then click <b>🚀 Run Full Scan</b> to find trading signals.</p>
            <p style="opacity:0.4; font-size:0.85rem;">Tip: Start with NIFTY 50 for a quick scan (~2 min)</p>
        </div>
        """, unsafe_allow_html=True)

    st.markdown("---")
    st.caption("⚠️ Not financial advice. Signals are based on technical indicator rules — always do your own research before trading.")


# ══════════════════════════════════════════════════════════════════════════════
#  BACKTEST PAGE
# ══════════════════════════════════════════════════════════════════════════════

elif page == "📊 Backtest":

    st.markdown("""
    <div class="signal-header">
        <h1>📊 Historical Backtest Results</h1>
        <p>Walk-forward test on 1 year of data · No look-ahead bias · 0.1% brokerage</p>
    </div>
    """, unsafe_allow_html=True)

    # Load saved backtest results
    bt_swing = load_json_file(TRADER_DIR / "backtest_swing.json")
    bt_intra = load_json_file(TRADER_DIR / "backtest_intraday.json")

    if bt_swing or bt_intra:
        import plotly.graph_objects as go
        import pandas as pd

        for mode_key, bt_data, emoji in [("swing", bt_swing, "📈"), ("intraday", bt_intra, "⚡")]:
            if not bt_data or mode_key not in bt_data:
                continue
            s = bt_data[mode_key]

            st.markdown(f"### {emoji} {mode_key.title()} Trading Backtest")

            # Summary metrics
            pnl = s.get("total_pnl", 0)
            roi = s.get("roi_pct", 0)
            color = "#10b981" if pnl >= 0 else "#ef4444"

            m1, m2, m3, m4, m5 = st.columns(5)
            with m1:
                st.metric("Total Trades", s.get("total_trades", 0))
            with m2:
                st.metric("Win Rate", f"{s.get('win_rate_pct', 0):.1f}%")
            with m3:
                st.metric("Profit Factor", f"{s.get('profit_factor', 0):.2f}")
            with m4:
                st.metric("Net P&L", f"Rs.{pnl:+,.0f}", delta=f"{roi:+.1f}%",
                          delta_color="normal" if pnl >= 0 else "inverse")
            with m5:
                st.metric("Max Drawdown", f"{s.get('max_drawdown_pct', 0):.1f}%")

            # Verdict
            pf = s.get("profit_factor", 0)
            wr = s.get("win_rate_pct", 0)
            if pf >= 1.5 and wr >= 50:
                st.success(f"✅ **PROFITABLE** — Good edge detected (PF {pf:.2f}, WR {wr:.1f}%)")
            elif pf >= 1.0:
                st.warning(f"⚠️ **BREAKEVEN** — Marginal edge (PF {pf:.2f}, WR {wr:.1f}%)")
            else:
                st.error(f"❌ **UNPROFITABLE** — Negative edge (PF {pf:.2f}, WR {wr:.1f}%)")

            # Outcome breakdown
            oc = s.get("outcomes", {})
            total = s.get("total_trades", 1) or 1
            oc_data = pd.DataFrame([
                {"Outcome": "Target Hit", "Count": oc.get("t1_hit", 0), "Pct": f"{oc.get('t1_hit', 0)/total*100:.1f}%"},
                {"Outcome": "Stop-Loss Hit", "Count": oc.get("sl_hit", 0), "Pct": f"{oc.get('sl_hit', 0)/total*100:.1f}%"},
                {"Outcome": "Expired (Profit)", "Count": oc.get("expired_profit", 0), "Pct": f"{oc.get('expired_profit', 0)/total*100:.1f}%"},
                {"Outcome": "Expired (Loss)", "Count": oc.get("expired_loss", 0), "Pct": f"{oc.get('expired_loss', 0)/total*100:.1f}%"},
            ])
            st.dataframe(oc_data, hide_index=True, use_container_width=True)

            # Equity curve chart
            curve = s.get("equity_curve", [])
            if curve and len(curve) > 2:
                fig = go.Figure()
                fig.add_trace(go.Scatter(
                    y=curve, mode="lines",
                    line=dict(color="#10b981" if curve[-1] > curve[0] else "#ef4444", width=2),
                    fill="tozeroy", fillcolor="rgba(16,185,129,0.1)" if curve[-1] > curve[0] else "rgba(239,68,68,0.1)",
                ))
                fig.add_hline(y=s.get("initial_capital", 100000), line_dash="dash",
                              line_color="white", opacity=0.3)
                fig.update_layout(
                    title=f"{mode_key.title()} Equity Curve",
                    xaxis_title="Trade #", yaxis_title="Capital (Rs.)",
                    height=350, margin=dict(t=50, b=30),
                    paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                    font_color="white",
                )
                st.plotly_chart(fig, use_container_width=True)

            # Sample trades
            trades = s.get("trades", s.get("sample_trades", []))
            if trades:
                with st.expander(f"📋 Sample Trades ({len(trades)} shown)"):
                    df_t = pd.DataFrame(trades[:30])
                    st.dataframe(df_t, hide_index=True, use_container_width=True)

            st.markdown("---")

        # Run new backtest button
        st.markdown("### 🔄 Run New Backtest")
        bc1, bc2, bc3 = st.columns(3)
        with bc1:
            bt_mode = st.selectbox("Mode", ["swing", "intraday"], key="bt_mode")
        with bc2:
            bt_capital = st.number_input("Capital (Rs.)", value=100000, step=10000, key="bt_cap")
        with bc3:
            bt_risk = st.slider("Risk %", 1.0, 5.0, 2.0, 0.5, key="bt_risk")

        if st.button("🔄 Run Backtest", type="primary"):
            with st.spinner("Running backtest... this takes 30-60 seconds."):
                args = [bt_mode, "--capital", str(bt_capital), "--risk", str(bt_risk),
                        "--out", "trader/backtest_%s.json" % bt_mode, "--json"]
                code, out, err = run_tool("india_backtest.py", args, timeout=300)
            if code == 0:
                st.success("Backtest complete!")
                st.rerun()
            else:
                st.error("Backtest failed: " + (err or out)[:500])
    else:
        st.info("No backtest results yet. Click **Run Backtest** below.")
        if st.button("🔄 Run Swing Backtest", type="primary"):
            with st.spinner("Running swing backtest on 30 NIFTY stocks (~60 sec)..."):
                code, out, err = run_tool("india_backtest.py",
                    ["swing", "--capital", "100000", "--risk", "2",
                     "--out", "trader/backtest_swing.json", "--json"], timeout=300)
            if code == 0:
                st.success("Done!")
                st.rerun()

    st.caption("⚠️ Past performance does not guarantee future results. Backtest uses 0.1% brokerage estimate.")


# ══════════════════════════════════════════════════════════════════════════════
#  SCANNER PAGE
# ══════════════════════════════════════════════════════════════════════════════

elif page == "🔍 Scanner":

    scanner_script = "india_market.py" if is_india else "trader-scanner/scan.py"
    market_name = "NSE" if is_india else "NYSE/NASDAQ"
    currency = "₹" if is_india else "$"
    tz_label = "IST" if is_india else "ET"
    default_min_price = 10.0 if is_india else 5.0
    default_min_vol = 100_000 if is_india else 1_000_000
    market_hours = "9:15 AM – 3:30 PM IST" if is_india else "9:30 AM – 4:00 PM ET"

    st.markdown(f"""
    <div class="dash-header">
        <h1>🔍 Chart Scanner</h1>
        <p>Scan {market_name} charts for setups: breakouts, flags, oversold bounces</p>
    </div>
    """, unsafe_allow_html=True)

    tab1, tab2, tab3 = st.tabs(["📡 Universe", "📊 Daily Scan", "🔔 ORB Scan"])

    with tab1:
        st.markdown("##### Download Stock Universe")
        if is_india:
            st.caption("Fetches NSE-listed stocks (NIFTY 50 + Next 50 + popular large-caps)")
        else:
            st.caption("Fetches all US-listed common stocks from Nasdaq Trader (~6,000 symbols)")
        if st.button(f"🌐 Fetch {market_name} Universe", key="fetch_uni"):
            with st.spinner(f"Downloading {market_name} symbol lists..."):
                code, out, err = run_tool(scanner_script, ["universe"])
            if code == 0:
                st.success(out)
            else:
                st.error(f"Error: {err or out}")

        uni_path = TRADER_DIR / "universe.txt"
        if uni_path.exists():
            lines = uni_path.read_text(encoding="utf-8").strip().splitlines()
            st.markdown(f"**Current universe:** {len(lines):,} symbols")
            with st.expander("Preview (first 20)"):
                for line in lines[:20]:
                    parts = line.split("|", 1)
                    sym = parts[0]
                    name = parts[1] if len(parts) > 1 else ""
                    st.markdown(f"`{sym}` — {name}")

    with tab2:
        st.markdown("##### Daily Pre-Market Scan")
        st.caption(f"Scans {market_name} daily closes for 20-day breakouts, bull flags, oversold stocks, and bounces")

        col_a, col_b, col_c = st.columns(3)
        with col_a:
            min_price = st.number_input(f"Min price ({currency})", value=default_min_price, min_value=0.0, step=1.0)
        with col_b:
            min_volume = st.number_input("Min volume", value=default_min_vol, min_value=0, step=100_000)
        with col_c:
            show_n = st.number_input("Show top N", value=50, min_value=5, max_value=500, step=5)

        if is_india:
            quick_pick = st.selectbox("Quick pick", ["Full Universe", "NIFTY 50 only", "NIFTY 100", "Custom"], index=0)
        else:
            quick_pick = "Full Universe"

        if st.button("🚀 Run Daily Scan", key="daily_scan"):
            args = ["daily", "--min-price", str(min_price), "--min-volume", str(int(min_volume)),
                    "--show", str(show_n), "--json"]
            if is_india and quick_pick == "NIFTY 50 only":
                from india_market import NIFTY_50
                args += ["--symbols", ",".join(NIFTY_50)]
            elif is_india and quick_pick == "NIFTY 100":
                from india_market import NIFTY_50, NIFTY_NEXT_50
                args += ["--symbols", ",".join(NIFTY_50 + NIFTY_NEXT_50)]
            with st.spinner(f"Scanning {market_name}... this may take a few minutes."):
                code, out, err = run_tool(scanner_script, args, timeout=600)
            if code == 0:
                try:
                    data = json.loads(out)
                    n_hits = data.get("hits_count", len(data.get("hits", [])))
                    st.success(f"Scan complete! **{n_hits}** setups found from {data.get('scanned', '?')} charts.")
                    st.rerun()
                except json.JSONDecodeError:
                    st.success(out[:500])
                    st.rerun()
            else:
                st.error(f"Error: {err or out}")

        watchlist = load_json_file(TRADER_DIR / "watchlist.json")
        if watchlist and watchlist.get("mode") == "daily":
            hits = watchlist.get("hits", [])
            st.markdown(f"**Last scan:** {watchlist.get('as_of', '')} · {len(hits)} setups")

    with tab3:
        st.markdown("##### Opening Range Breakout (ORB)")
        st.caption(f"Intraday scan — works during market hours ({market_hours})")

        col_x, col_y = st.columns(2)
        with col_x:
            or_minutes = st.selectbox("Opening range", [15, 30, 60], index=0)
        with col_y:
            at_time = st.text_input(f"Cut clock at (HH:MM {tz_label})", placeholder="e.g. 10:15" if is_india else "e.g. 10:15")

        symbols_orb = st.text_input("Symbols (comma-separated, or leave blank for full universe)", key="orb_syms")

        if st.button("🔔 Run ORB Scan", key="orb_scan"):
            args = ["orb", "--or-minutes", str(or_minutes), "--json"]
            if at_time:
                args += ["--at", at_time]
            if symbols_orb:
                args += ["--symbols", symbols_orb]
            with st.spinner("Scanning for opening-range breakouts..."):
                code, out, err = run_tool(scanner_script, args, timeout=600)
            if code == 0:
                st.success("ORB scan complete!")
                try:
                    data = json.loads(out)
                    st.json(data)
                except json.JSONDecodeError:
                    st.text(out[:2000])
            else:
                st.warning(f"{err or out}")


# ══════════════════════════════════════════════════════════════════════════════
#  NEWS PAGE
# ══════════════════════════════════════════════════════════════════════════════

elif page == "📰 News Monitor":

    filing_type = "SEBI filings" if is_india else "SEC filings"
    placeholder_tickers = "RELIANCE, TCS, INFY" if is_india else "TSLA, AAPL, GOOGL"

    st.markdown(f"""
    <div class="dash-header">
        <h1>📰 News Monitor</h1>
        <p>Track breaking news and price moves for your watchlist</p>
    </div>
    """, unsafe_allow_html=True)

    tickers_input = st.text_input(
        "Tickers (comma-separated)",
        placeholder=placeholder_tickers,
        help="Leave blank to use watchlist"
    )

    if is_india:
        if st.button("📡 Fetch News", key="fetch_news"):
            if not tickers_input:
                st.warning("Enter tickers (e.g. RELIANCE, TCS, INFY)")
            else:
                args = ["news", "--tickers", tickers_input, "--json"]
                with st.spinner("Fetching headlines from Yahoo Finance India..."):
                    code, out, err = run_tool("india_market.py", args, timeout=120)

                if code == 0:
                    try:
                        data = json.loads(out)
                        items = data.get("items", [])
                        if items:
                            st.markdown(f"#### Headlines ({len(items)})")
                            for item in items[:50]:
                                st.markdown(f"📰 **{item.get('title', '')}**")
                                meta = f"*{item.get('source', '')}*"
                                if item.get("published"):
                                    meta += f" · {item['published']}"
                                meta += f" · {item.get('ticker', '')}"
                                st.caption(meta)
                                if item.get("link"):
                                    st.markdown(f"[Read more]({item['link']})")
                        else:
                            st.info("No headlines found for these tickers.")
                    except json.JSONDecodeError:
                        st.text(out[:3000])
                else:
                    st.error(f"{err or out}")
    else:
        col1, col2, col3 = st.columns(3)
        with col1:
            hours = st.slider("Lookback (hours)", 1, 96, 48)
        with col2:
            no_sec = st.checkbox("Skip SEC filings")
        with col3:
            show_moves = not st.checkbox("Hide price moves")

        if st.button("📡 Fetch News", key="fetch_news"):
            args = ["--hours", str(hours), "--json"]
            if tickers_input:
                args += ["--tickers"] + [t.strip() for t in tickers_input.split(",") if t.strip()]
            if no_sec:
                args.append("--no-sec")
            if not show_moves:
                args.append("--no-moves")

            with st.spinner("Fetching headlines, SEC filings, and price data..."):
                code, out, err = run_tool("trader-news/news.py", args, timeout=120)

            if code == 0:
                try:
                    data = json.loads(out)

                    # Price moves
                    moves = data.get("moves", [])
                    if moves:
                        st.markdown("#### Price Moves")
                        for m in moves:
                            sym = m.get("symbol", "?")
                            pct = m.get("pct", 0)
                            price = m.get("price", 0)
                            direction = "🟢" if pct >= 0 else "🔴"
                            moving_tag = " **MOVING**" if m.get("moving") else ""
                            st.markdown(f"{direction} **{sym}** {pct:+.1f}% → ${price:,.2f}{moving_tag}")

                    # News items
                    items = data.get("items", [])
                    if items:
                        st.markdown(f"#### Headlines & Filings ({len(items)})")
                        for item in items[:50]:
                            kind = item.get("kind", "headline")
                            icon = "📄" if kind == "filing" else "📰"
                            title = item.get("title", item.get("headline", ""))
                            source = item.get("source", "")
                            tags = ", ".join(item.get("tags", []))
                            time_str = item.get("published", item.get("time", ""))
                            tickers_str = ", ".join(item.get("tickers", []))

                            st.markdown(f"{icon} **{title}**")
                            meta = f"*{source}*"
                            if time_str:
                                meta += f" · {time_str}"
                            if tickers_str:
                                meta += f" · {tickers_str}"
                            if tags:
                                meta += f" · Tags: {tags}"
                            st.caption(meta)
                    else:
                        st.info("No new items in this window.")

                    notes = data.get("notes", [])
                    if notes:
                        for n in notes:
                            st.warning(n)

                except json.JSONDecodeError:
                    st.text(out[:3000])
            else:
                st.error(f"{err or out}")


# ══════════════════════════════════════════════════════════════════════════════
#  ANALYST PAGE
# ══════════════════════════════════════════════════════════════════════════════

elif page == "📊 Analyst":

    st.markdown("""
    <div class="dash-header">
        <h1>📊 Earnings Analyst</h1>
        <p>Read SEC filings: revenue, EPS, margins, and what changed quarter to quarter</p>
    </div>
    """, unsafe_allow_html=True)

    tickers_analyst = st.text_input(
        "Tickers to analyse",
        placeholder="TSLA, AAPL",
        help="Requires SEC User-Agent (set in config.json)"
    )

    col_a, col_b = st.columns(2)
    with col_a:
        quarters = st.slider("Quarters to show", 2, 12, 6)
    with col_b:
        as_json = st.checkbox("Raw JSON output", key="analyst_json")

    if st.button("📊 Analyse", key="run_analyst") and tickers_analyst:
        tickers_list = [t.strip().upper() for t in tickers_analyst.split(",") if t.strip()]
        args = tickers_list + ["--quarters", str(quarters), "--json"]

        with st.spinner("Fetching SEC XBRL data..."):
            code, out, err = run_tool("trader-analyst/facts.py", args, timeout=120)

        if code == 0:
            try:
                data = json.loads(out)
                for company in data:
                    ticker = company.get("ticker", "?")
                    result = company.get("result", {})
                    changes = company.get("changes", [])
                    filings = company.get("filings")

                    st.markdown(f"### {ticker} — {result.get('name', '')}")

                    # Quarters table
                    qs = result.get("quarters", [])
                    if qs:
                        import pandas as pd
                        df = pd.DataFrame(qs)
                        cols_order = ["period", "revenue", "net_income", "eps", "gross_margin", "operating_margin", "net_margin"]
                        cols_present = [c for c in cols_order if c in df.columns]
                        st.dataframe(df[cols_present], use_container_width=True, hide_index=True)

                    if changes:
                        st.markdown("**What changed:**")
                        for c in changes:
                            st.markdown(f"- {c}")

                    if filings:
                        with st.expander("Latest filings"):
                            st.json(filings)

                    stale = company.get("note")
                    if stale:
                        st.warning(stale)

            except json.JSONDecodeError:
                if as_json:
                    st.code(out[:5000])
                else:
                    st.text(out[:5000])
        else:
            st.error(f"{err or out}")

    # Show metrics file if it exists
    metrics = load_json_file(TRADER_DIR / "metrics.json") or load_json_file(BASE / "trader-analyst" / "metrics.example.json")
    if metrics:
        companies = metrics.get("companies", [])
        if companies:
            import pandas as pd
            st.markdown("---")
            st.markdown(f"#### Saved Metrics ({metrics.get('as_of', '')})")
            df_m = pd.DataFrame(companies)
            num_cols = ["revenue_ttm", "net_income_ttm", "eps_ttm", "revenue_growth_yoy",
                        "eps_growth_yoy", "gross_margin", "operating_margin", "net_margin"]
            for col in num_cols:
                if col in df_m.columns:
                    df_m[col] = pd.to_numeric(df_m[col], errors="coerce")
            st.dataframe(df_m, use_container_width=True, hide_index=True)


# ══════════════════════════════════════════════════════════════════════════════
#  PELOSI TRACKER PAGE
# ══════════════════════════════════════════════════════════════════════════════

elif page == "🏛️ Pelosi Tracker":

    st.markdown("""
    <div class="dash-header">
        <h1>🏛️ Congressional Trade Tracker</h1>
        <p>Public STOCK Act disclosures from the House Clerk, the minute they post</p>
    </div>
    """, unsafe_allow_html=True)

    col1, col2, col3 = st.columns(3)
    with col1:
        member = st.text_input("Member name", value="pelosi", help="Partial name match")
    with col2:
        ptr_year = st.number_input("Year", value=datetime.now().year, min_value=2020, max_value=2030)
    with col3:
        trade_type = st.selectbox("Filing type", ["All", "P (Periodic)", "A (Amendment)"])

    if st.button("🏛️ Search Disclosures", key="run_pelosi"):
        args = ["index", "--member", member, "--year", str(int(ptr_year)), "--json"]
        if trade_type.startswith("P"):
            args += ["--type", "P"]
        elif trade_type.startswith("A"):
            args += ["--type", "A"]

        with st.spinner("Fetching House Clerk index..."):
            code, out, err = run_tool("trader-pelosi/ptr.py", args, timeout=60)

        if code == 0:
            try:
                data = json.loads(out)
                if data:
                    st.success(f"Found **{len(data)}** filings")
                    for filing in data[:30]:
                        name = filing.get("name", "?")
                        district = filing.get("district", "")
                        filed = filing.get("filed", "")
                        doc_id = filing.get("doc_id", "")
                        url = filing.get("url", "")
                        ftype = filing.get("type_name", filing.get("type", ""))

                        st.markdown(f"**{name}** ({district})")
                        st.caption(f"Filed: {filed} · Type: {ftype} · Doc: {doc_id}")
                        if url:
                            st.markdown(f"[View filing]({url})")
                        st.markdown("---")
                else:
                    st.info("No matching filings found.")
            except json.JSONDecodeError:
                st.text(out[:3000])
        elif code == 1:
            st.info("No matching filings found.")
            if err:
                st.caption(err)
        else:
            st.error(f"{err or out}")


# ══════════════════════════════════════════════════════════════════════════════
#  SIGNALS & SCORING PAGE (India only)
# ══════════════════════════════════════════════════════════════════════════════

elif page == "🎯 Signals & Scoring":

    st.markdown("""
    <div class="dash-header">
        <h1>🎯 Multi-Timeframe Signals</h1>
        <p>Daily + Hourly + 5-min alignment scoring · STRONG BUY to STRONG SELL</p>
    </div>
    """, unsafe_allow_html=True)

    st.markdown("""
    **How scoring works:**
    - Analyses 3 timeframes: Daily (40% weight), Hourly (35%), 5-min (25%)
    - Each timeframe checks: trend vs 20-SMA, RSI, momentum
    - Score 0-100: above 70 = BUY/STRONG BUY, below 30 = SELL/STRONG SELL
    """)

    signal_tickers = st.text_input(
        "Tickers to analyse",
        placeholder="RELIANCE, TCS, INFY, HDFCBANK",
        key="signal_tickers",
    )

    col1, col2 = st.columns(2)
    with col1:
        min_score = st.slider("Min alignment score", 0, 100, 50)
    with col2:
        show_details = st.checkbox("Show detailed breakdown", value=True)

    if st.button("🎯 Generate Signals", key="gen_signals"):
        if not signal_tickers:
            st.warning("Enter tickers (e.g. RELIANCE, TCS, INFY)")
        else:
            tickers_list = [t.strip().upper() for t in signal_tickers.split(",") if t.strip()]
            args = ["signal", ",".join(tickers_list), "--json"]
            with st.spinner("Analysing multiple timeframes..."):
                code, out, err = run_tool("india_signals.py", args, timeout=180)

            if code == 0:
                try:
                    data = json.loads(out)
                    results = data if isinstance(data, list) else data.get("results", [data])

                    for r in results:
                        sym = r.get("symbol", "?")
                        signal = r.get("signal", "NEUTRAL")
                        score = r.get("score", 50)

                        signal_colors = {
                            "STRONG_BUY": "🟢🟢", "BUY": "🟢",
                            "NEUTRAL": "🟡",
                            "SELL": "🔴", "STRONG_SELL": "🔴🔴",
                        }
                        icon = signal_colors.get(signal, "🟡")

                        st.markdown(f"### {icon} {sym} — **{signal.replace('_', ' ')}** (Score: {score}/100)")

                        if show_details:
                            col_d, col_h, col_i = st.columns(3)
                            with col_d:
                                st.markdown(f"**Daily:** {r.get('daily_trend', '?')}")
                                st.caption(f"RSI: {r.get('daily_rsi', '?')}")
                            with col_h:
                                st.markdown(f"**Hourly:** {r.get('hourly_trend', '?')}")
                                st.caption(f"RSI: {r.get('hourly_rsi', '?')}")
                            with col_i:
                                st.markdown(f"**5-min:** {r.get('intraday_trend', '?')}")
                                st.caption(f"RSI: {r.get('intraday_rsi', '?')}")

                        reasons = r.get("reasons", [])
                        if reasons:
                            with st.expander("Why this signal?"):
                                for reason in reasons:
                                    st.markdown(f"- {reason}")
                        st.markdown("---")

                except json.JSONDecodeError:
                    st.text(out[:3000])
            else:
                if "No module" in str(err) or "cannot" in str(err).lower():
                    st.info("Signals module is being built. Try again in a moment.")
                else:
                    st.error(f"{err or out}")

    # FII/DII section
    st.markdown("---")
    st.markdown("#### FII/DII Institutional Flows")
    st.caption("Foreign & Domestic Institutional Investor activity")

    if st.button("📊 Fetch FII/DII Data", key="fetch_fii"):
        args = ["fii", "--json"]
        with st.spinner("Fetching institutional flow data..."):
            code, out, err = run_tool("india_signals.py", args, timeout=60)

        if code == 0:
            try:
                data = json.loads(out)
                signal = data.get("signal", {})
                st.markdown(f"**FII trend:** {signal.get('fii_trend', '?')} · **DII trend:** {signal.get('dii_trend', '?')}")
                st.markdown(f"**Overall:** {signal.get('signal', '?')}")

                flows = data.get("data", [])
                if flows:
                    import pandas as pd
                    df = pd.DataFrame(flows)
                    st.dataframe(df, use_container_width=True, hide_index=True)
            except json.JSONDecodeError:
                st.text(out[:3000])
        else:
            if "No module" in str(err):
                st.info("FII/DII module is being built. Try again in a moment.")
            else:
                st.error(f"{err or out}")


# ══════════════════════════════════════════════════════════════════════════════
#  SECTOR ROTATION PAGE (India only)
# ══════════════════════════════════════════════════════════════════════════════

elif page == "📊 Sector Rotation":

    st.markdown("""
    <div class="dash-header">
        <h1>📊 Sector Rotation</h1>
        <p>Which NIFTY sectors are strongest right now? Rotate into strength.</p>
    </div>
    """, unsafe_allow_html=True)

    days = st.slider("Performance period (days)", 1, 30, 5)

    if st.button("📊 Fetch Sector Performance", key="fetch_sectors"):
        args = ["sectors", "--days", str(days), "--json"]
        with st.spinner("Fetching NIFTY sector indices..."):
            code, out, err = run_tool("india_enhanced.py", args, timeout=120)

        if code == 0:
            try:
                data = json.loads(out)
                sectors = data if isinstance(data, list) else data.get("sectors", [])

                if sectors:
                    import plotly.graph_objects as go
                    import pandas as pd

                    df = pd.DataFrame(sectors)

                    st.markdown(f"#### Sector Ranking ({days}-day change)")

                    fig = go.Figure()
                    colors = ["#22c55e" if x >= 0 else "#ef4444" for x in df["change_pct"]]
                    fig.add_trace(go.Bar(
                        x=df["change_pct"],
                        y=df["sector"],
                        orientation="h",
                        marker_color=colors,
                        text=[f"{x:+.2f}%" for x in df["change_pct"]],
                        textposition="outside",
                    ))
                    fig.update_layout(
                        height=max(400, len(sectors) * 45),
                        margin=dict(t=10, b=10, l=10, r=60),
                        xaxis_title="% Change",
                        font=dict(family="Inter"),
                        yaxis=dict(autorange="reversed"),
                    )
                    st.plotly_chart(fig, use_container_width=True)

                    st.markdown("**Strongest sectors:** rotate into these for momentum trades")
                    for s in sectors[:3]:
                        st.markdown(f"🟢 **{s['sector']}** +{s['change_pct']:.2f}%")
                    if any(s["change_pct"] < 0 for s in sectors):
                        st.markdown("**Weakest sectors:** avoid or look for shorts")
                        for s in sectors[-3:]:
                            if s["change_pct"] < 0:
                                st.markdown(f"🔴 **{s['sector']}** {s['change_pct']:.2f}%")
                else:
                    st.info("No sector data available.")
            except json.JSONDecodeError:
                st.text(out[:3000])
        else:
            if "No module" in str(err):
                st.info("Sector module is being built. Try again in a moment.")
            else:
                st.error(f"{err or out}")


# ══════════════════════════════════════════════════════════════════════════════
#  VWAP & LEVELS PAGE (India only)
# ══════════════════════════════════════════════════════════════════════════════

elif page == "📐 VWAP & Levels":

    st.markdown("""
    <div class="dash-header">
        <h1>📐 VWAP & Support/Resistance</h1>
        <p>Key price levels, pivot points, and VWAP for any NSE stock</p>
    </div>
    """, unsafe_allow_html=True)

    level_ticker = st.text_input("Ticker", placeholder="RELIANCE", key="level_ticker")

    tab_vwap, tab_levels = st.tabs(["📈 VWAP", "📐 Support / Resistance"])

    with tab_vwap:
        st.markdown("**VWAP** (Volume Weighted Average Price) — the institutional benchmark")
        st.caption("Price above VWAP = bullish, below = bearish. Institutions use VWAP to gauge fair value.")

        if st.button("📈 Calculate VWAP", key="calc_vwap") and level_ticker:
            args = ["vwap", level_ticker.strip().upper(), "--json"]
            with st.spinner("Fetching intraday data..."):
                code, out, err = run_tool("india_enhanced.py", args, timeout=60)

            if code == 0:
                try:
                    data = json.loads(out)
                    vwap = data.get("vwap")
                    price = data.get("price")
                    signal = data.get("signal", "")

                    col1, col2, col3 = st.columns(3)
                    with col1:
                        st.metric("Current Price", f"Rs.{price:,.2f}" if price else "N/A")
                    with col2:
                        st.metric("VWAP", f"Rs.{vwap:,.2f}" if vwap else "N/A")
                    with col3:
                        if signal == "above_vwap":
                            st.metric("Signal", "Above VWAP", delta="Bullish")
                        else:
                            st.metric("Signal", "Below VWAP", delta="Bearish", delta_color="inverse")

                except json.JSONDecodeError:
                    st.text(out[:3000])
            else:
                if "No module" in str(err):
                    st.info("VWAP module is being built. Try again in a moment.")
                else:
                    st.error(f"{err or out}")

    with tab_levels:
        st.markdown("**Support & Resistance** — key price levels from historical pivots")

        if st.button("📐 Find Levels", key="calc_levels") and level_ticker:
            args = ["levels", level_ticker.strip().upper(), "--json"]
            with st.spinner("Analysing price levels..."):
                code, out, err = run_tool("india_enhanced.py", args, timeout=60)

            if code == 0:
                try:
                    data = json.loads(out)
                    pivots = data.get("pivots", {})
                    sr = data.get("support_resistance", {})

                    if pivots:
                        st.markdown("#### Classic Pivot Points")
                        col1, col2, col3 = st.columns(3)
                        with col1:
                            st.markdown("**Resistance**")
                            for key in ["R3", "R2", "R1"]:
                                val = pivots.get(key)
                                if val:
                                    st.markdown(f"**{key}:** Rs.{val:,.2f}")
                        with col2:
                            pp = pivots.get("PP")
                            if pp:
                                st.markdown(f"**Pivot (PP):** Rs.{pp:,.2f}")
                        with col3:
                            st.markdown("**Support**")
                            for key in ["S1", "S2", "S3"]:
                                val = pivots.get(key)
                                if val:
                                    st.markdown(f"**{key}:** Rs.{val:,.2f}")

                    supports = sr.get("support", [])
                    resistances = sr.get("resistance", [])

                    if supports or resistances:
                        st.markdown("#### Historical Support/Resistance Zones")
                        col_s, col_r = st.columns(2)
                        with col_s:
                            st.markdown("**Support zones:**")
                            for s in supports[:5]:
                                st.markdown(f"- Rs.{s:,.2f}")
                        with col_r:
                            st.markdown("**Resistance zones:**")
                            for r in resistances[:5]:
                                st.markdown(f"- Rs.{r:,.2f}")

                except json.JSONDecodeError:
                    st.text(out[:3000])
            else:
                if "No module" in str(err):
                    st.info("Levels module is being built. Try again in a moment.")
                else:
                    st.error(f"{err or out}")


# ══════════════════════════════════════════════════════════════════════════════
#  SETTINGS PAGE
# ══════════════════════════════════════════════════════════════════════════════

elif page == "⚙️ Settings":

    st.markdown("""
    <div class="dash-header">
        <h1>⚙️ Trading Configuration</h1>
        <p>Budget, risk limits, broker settings — all from config.json</p>
    </div>
    """, unsafe_allow_html=True)

    config_path = TRADER_DIR / "config.json"
    config = load_json_file(config_path)
    example = load_json_file(BASE / "trader-budget" / "config.example.json")
    cfg = config or example or {}

    currency_sym = "₹" if is_india else "$"
    default_budget = 100000 if is_india else 5000
    default_max_loss = 1000 if is_india else 50
    default_daily_loss = 3000 if is_india else 150
    default_before = "09:20" if is_india else "09:45"
    default_after = "15:15" if is_india else "15:30"
    default_flat = "15:25" if is_india else "15:55"

    st.markdown("#### Budget & Position Sizing")
    col1, col2, col3 = st.columns(3)
    with col1:
        budget = st.number_input(f"Budget ({currency_sym})", value=cfg.get("budget", default_budget), step=500)
        max_pos = st.number_input("Max position (%)", value=cfg.get("max_position_pct", 75), step=5)
    with col2:
        max_loss = st.number_input(f"Max loss per trade ({currency_sym})", value=cfg.get("max_loss_per_trade_usd", default_max_loss), step=10)
        max_daily = st.number_input(f"Max daily loss ({currency_sym})", value=cfg.get("max_daily_loss_usd", default_daily_loss), step=25)
    with col3:
        max_trades = st.number_input("Max trades/day", value=cfg.get("max_trades_per_day", 3), step=1)
        min_rr = st.number_input("Min reward:risk", value=cfg.get("min_reward_risk", 1.0), step=0.5)

    tz_note = " (IST)" if is_india else " (ET)"
    st.markdown(f"#### Trading Windows{tz_note}")
    col4, col5, col6 = st.columns(3)
    with col4:
        no_before = st.text_input("No entries before", value=cfg.get("no_entries_before", default_before))
    with col5:
        no_after = st.text_input("No entries after", value=cfg.get("no_entries_after", default_after))
    with col6:
        flat_by = st.text_input("Flat by", value=cfg.get("flat_by", default_flat))

    st.markdown("#### Safety")
    col7, col8 = st.columns(2)
    with col7:
        paper = st.toggle("Paper trading", value=cfg.get("paper", True))
        require_stop = st.toggle("Require stop-loss", value=cfg.get("require_stop", True))
        pdt_guard = st.toggle("PDT guard", value=cfg.get("pdt_guard", False))
    with col8:
        allow_short = st.toggle("Allow short selling", value=cfg.get("allow_short", False))
        allow_options = st.toggle("Allow options", value=cfg.get("allow_options", False))
        allow_margin = st.toggle("Allow margin", value=cfg.get("allow_margin", False))

    if is_india:
        st.markdown("#### Broker")
        broker_options = ["zerodha", "groww", "angelone", "upstox", "fyers", "paper"]
        current_broker = cfg.get("broker", "zerodha")
        broker_idx = broker_options.index(current_broker) if current_broker in broker_options else 0
        broker = st.selectbox("Broker", broker_options, index=broker_idx)
    else:
        st.markdown("#### SEC / Broker")
        sec_ua = st.text_input("SEC User-Agent", value=cfg.get("sec_user_agent", "Your Name you@example.com"),
                               help="Required for SEC filings. Format: 'Your Name you@email.com'")
        broker = st.selectbox("Broker", ["alpaca", "ibkr"], index=0 if cfg.get("broker", "alpaca") == "alpaca" else 1)
    blocked = st.text_input("Blocked tickers", value=", ".join(cfg.get("blocked", [])),
                            help="Comma-separated list of tickers to never trade")

    if st.button("💾 Save Configuration", key="save_config"):
        new_config = {
            "budget": budget,
            "cash_buffer_pct": cfg.get("cash_buffer_pct", 10),
            "max_position_pct": max_pos,
            "max_order_usd": cfg.get("max_order_usd", 4000),
            "min_order_usd": cfg.get("min_order_usd", 5),
            "max_loss_per_trade_usd": max_loss,
            "max_daily_loss_usd": max_daily,
            "max_trades_per_day": max_trades,
            "max_orders_per_day": cfg.get("max_orders_per_day", 10),
            "min_reward_risk": min_rr,
            "require_stop": require_stop,
            "no_entries_before": no_before,
            "no_entries_after": no_after,
            "flat_by": flat_by,
            "fractional": cfg.get("fractional", False),
            "broker": broker,
            "paper": paper,
            "blocked": [t.strip().upper() for t in blocked.split(",") if t.strip()],
            "allow_options": allow_options,
            "allow_margin": allow_margin,
            "allow_short": allow_short,
            "pdt_guard": pdt_guard,
            "market": "india" if is_india else "us",
            "currency": "INR" if is_india else "USD",
        }
        if not is_india:
            new_config["sec_user_agent"] = sec_ua
        os.makedirs(TRADER_DIR, exist_ok=True)
        with open(config_path, "w", encoding="utf-8") as fh:
            json.dump(new_config, fh, indent=2)
            fh.write("\n")
        st.success("Configuration saved to `trader/config.json`")
        st.rerun()

    # Show current file
    if config:
        with st.expander("Raw config.json"):
            st.json(config)
