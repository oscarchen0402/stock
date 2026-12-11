import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import streamlit as st
import yfinance as yf

plt.rcParams["axes.unicode_minus"] = False

st.set_page_config(page_title="60分K 價位重疊策略分析器", layout="wide")
st.title("60 分K 價位重疊策略分析器")
st.caption("統計近 N 個交易日 60 分K 各價位區間的重疊次數（High-Low、Body、Open、Close）")


def _calc_range_overlap(
    lows: pd.Series,
    highs: pd.Series,
    bin_size: float,
    total_bars: int,
    min_bound: float,
    max_bound: float,
) -> dict:
    start_p = np.floor(min_bound / bin_size) * bin_size
    end_p = np.ceil(max_bound / bin_size) * bin_size
    levels = np.round(np.arange(start_p, end_p + bin_size * 0.5, bin_size), 4)
    counts = np.zeros(len(levels), dtype=int)

    for lo, hi in zip(lows, highs):
        lo_bin = np.round(np.floor(lo / bin_size) * bin_size, 4)
        hi_bin = np.round(np.floor(hi / bin_size) * bin_size, 4)
        hit_mask = (levels >= lo_bin) & (levels <= hi_bin)
        counts[hit_mask] += 1

    freq_df = pd.DataFrame({
        "price_level": levels,
        "overlap_count": counts,
        "overlap_ratio": counts / total_bars,
    })

    max_count = int(freq_df["overlap_count"].max())
    top_prices = freq_df[freq_df["overlap_count"] == max_count]["price_level"].tolist()
    sorted_df = freq_df.sort_values(
        by=["overlap_count", "price_level"], ascending=[False, True]
    ).reset_index(drop=True)

    return {
        "max_count": max_count,
        "top_prices": top_prices,
        "df": freq_df,
        "sorted_table": sorted_df,
    }


@st.cache_data(ttl=300)
def fetch_60m_data(ticker: str) -> pd.DataFrame:
    df = yf.download(ticker, period="1mo", interval="60m", auto_adjust=False, progress=False)
    if df is None or df.empty:
        return pd.DataFrame()

    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    df.columns = [str(c).lower() for c in df.columns]

    idx = pd.to_datetime(df.index)
    if idx.tz is None:
        idx = idx.tz_localize("UTC").tz_convert("Asia/Taipei")
    else:
        idx = idx.tz_convert("Asia/Taipei")
    df.index = idx
    df = df.dropna(subset=["open", "high", "low", "close"]).sort_index()
    return df


def build_overlap_figure(
    recent_df: pd.DataFrame,
    ticker: str,
    days: int,
    bin_size: float,
    hl_res: dict,
    body_res: dict,
    open_res: dict,
    close_res: dict,
) -> plt.Figure:
    total_bars = len(recent_df)
    bar_h = max(bin_size * 0.85, 0.08)
    fig, axes = plt.subplots(1, 4, figsize=(20, 7), sharey=True)

    ax_p = axes[0]
    x_idx = np.arange(total_bars)
    ax_p.plot(x_idx, recent_df["close"], marker="o", markersize=4, label="Close")
    ax_p.fill_between(
        x_idx, recent_df["low"], recent_df["high"], alpha=0.2, label="High-Low Range"
    )

    for i, p in enumerate(hl_res["top_prices"]):
        ax_p.axhline(
            p, linestyle="--", linewidth=1.2, color="tab:blue", label="HL Top" if i == 0 else None
        )
    for i, p in enumerate(body_res["top_prices"]):
        ax_p.axhline(
            p, linestyle=":", linewidth=1.4, color="tab:orange", label="Body Top" if i == 0 else None
        )
    for i, p in enumerate(open_res["top_prices"]):
        ax_p.axhline(
            p, linestyle="-.", linewidth=1.1, color="tab:green", label="Open Top" if i == 0 else None
        )
    for i, p in enumerate(close_res["top_prices"]):
        ax_p.axhline(
            p,
            linestyle="-",
            linewidth=1.0,
            alpha=0.7,
            color="tab:red",
            label="Close Top" if i == 0 else None,
        )

    step = max(1, total_bars // 6)
    ax_p.set_xticks(x_idx[::step])
    ax_p.set_xticklabels(
        [recent_df.index[i].strftime("%m-%d %H:%M") for i in x_idx[::step]],
        rotation=25,
        ha="right",
    )
    ax_p.set_title(f"{ticker} 60m (Last {days}D)")
    ax_p.set_ylabel("Price")
    ax_p.grid(True, alpha=0.35)
    ax_p.legend(loc="best", fontsize=8)

    ax_hl = axes[1]
    ax_hl.barh(
        hl_res["df"]["price_level"], hl_res["df"]["overlap_count"], height=bar_h, color="tab:blue"
    )
    ax_hl.set_title(f"High-Low Range (Max: {hl_res['max_count']})")
    ax_hl.set_xlabel("Bars Count")
    ax_hl.grid(True, alpha=0.35)

    ax_bd = axes[2]
    ax_bd.barh(
        body_res["df"]["price_level"],
        body_res["df"]["overlap_count"],
        height=bar_h,
        color="tab:orange",
    )
    ax_bd.set_title(f"Open-Close Body (Max: {body_res['max_count']})")
    ax_bd.set_xlabel("Bars Count")
    ax_bd.grid(True, alpha=0.35)

    ax_oc = axes[3]
    ax_oc.barh(
        open_res["df"]["price_level"],
        open_res["df"]["overlap_count"],
        height=bar_h * 0.45,
        color="tab:green",
        alpha=0.85,
        label="Open",
    )
    ax_oc.barh(
        close_res["df"]["price_level"] + bin_size * 0.45,
        close_res["df"]["overlap_count"],
        height=bar_h * 0.45,
        color="tab:red",
        alpha=0.75,
        label="Close",
    )
    ax_oc.set_title(f"Open (Max:{open_res['max_count']}) / Close (Max:{close_res['max_count']})")
    ax_oc.set_xlabel("Bars Count")
    ax_oc.grid(True, alpha=0.35)
    ax_oc.legend(loc="best", fontsize=8)

    plt.tight_layout()
    return fig


with st.form("strategy_form"):
    c1, c2, c3, c4 = st.columns([2, 1, 1, 1])
    with c1:
        ticker = st.text_input("股票代號", value="2337.TW", help="台股加 .TW 或 .TWO，美股直接輸入代號").strip().upper()
    with c2:
        days = st.number_input("交易天數（days）", min_value=1, max_value=20, value=5, step=1)
    with c3:
        bin_size = st.number_input(
            "價位間距（bin_size）",
            min_value=0.01,
            max_value=50.0,
            value=0.1,
            step=0.05,
            format="%.2f",
        )
    with c4:
        st.write("")
        st.write("")
        submitted = st.form_submit_button("執行分析", use_container_width=True)

if submitted or "last_query" in st.session_state:
    if submitted:
        st.session_state["last_query"] = (ticker, int(days), float(bin_size))

    q_ticker, q_days, q_bin = st.session_state["last_query"]
    if not q_ticker:
        st.warning("請先輸入股票代號。")
    else:
        with st.spinner(f"正在下載 {q_ticker} 60 分K資料..."):
            df = fetch_60m_data(q_ticker)

        if df.empty:
            st.error("查無資料，請確認股票代號是否正確、yfinance 是否有資料，或稍後再試。")
        else:
            trading_days = df.index.normalize().unique()
            target_days = trading_days[-q_days:]
            recent_df = df[df.index.normalize().isin(target_days)].copy()
            total_bars = len(recent_df)

            if total_bars == 0:
                st.warning("所選交易天數內沒有可用 K 線。")
            else:
                st.info(
                    f"納入 {len(target_days)} 個交易日（{[str(d.date()) for d in target_days]}），"
                    f"共 {total_bars} 根 60 分K（{recent_df.index.min()} ~ {recent_df.index.max()}）"
                )

                overall_min = float(recent_df["low"].min())
                overall_max = float(recent_df["high"].max())

                hl_res = _calc_range_overlap(
                    recent_df["low"], recent_df["high"], q_bin, total_bars, overall_min, overall_max
                )
                body_low = np.minimum(recent_df["open"], recent_df["close"])
                body_high = np.maximum(recent_df["open"], recent_df["close"])
                body_res = _calc_range_overlap(
                    body_low, body_high, q_bin, total_bars, overall_min, overall_max
                )
                open_res = _calc_range_overlap(
                    recent_df["open"], recent_df["open"], q_bin, total_bars, overall_min, overall_max
                )
                close_res = _calc_range_overlap(
                    recent_df["close"], recent_df["close"], q_bin, total_bars, overall_min, overall_max
                )

                m1, m2, m3, m4 = st.columns(4)
                m1.metric("High-Low 最高次數", f"{hl_res['max_count']} / {total_bars}")
                m1.caption(f"價位：{hl_res['top_prices']}")

                m2.metric("Body 最高次數", f"{body_res['max_count']} / {total_bars}")
                m2.caption(f"價位：{body_res['top_prices']}")

                m3.metric("Open 最高次數", f"{open_res['max_count']} / {total_bars}")
                m3.caption(f"價位：{open_res['top_prices']}")

                m4.metric("Close 最高次數", f"{close_res['max_count']} / {total_bars}")
                m4.caption(f"價位：{close_res['top_prices']}")

                fig = build_overlap_figure(
                    recent_df, q_ticker, q_days, q_bin, hl_res, body_res, open_res, close_res
                )
                st.pyplot(fig, use_container_width=True)
                plt.close(fig)

                tab1, tab2, tab3, tab4 = st.tabs([
                    "High-Low 排行",
                    "Body 排行",
                    "Open 排行",
                    "Close 排行",
                ])
                with tab1:
                    st.dataframe(hl_res["sorted_table"], use_container_width=True)
                with tab2:
                    st.dataframe(body_res["sorted_table"], use_container_width=True)
                with tab3:
                    st.dataframe(open_res["sorted_table"], use_container_width=True)
                with tab4:
                    st.dataframe(close_res["sorted_table"], use_container_width=True)