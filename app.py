import hashlib
import json
from typing import Dict, List, Optional, Tuple

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import streamlit as st
import yfinance as yf

st.set_page_config(page_title="60 分K 價位重疊與支撐壓力回測器", layout="wide")

DEFAULT_WATCHLIST = ["2330.TW", "2471.TW", "1802.TW", "3037.TW", "QQQ"]

KNOWN_STOCK_NAMES: Dict[str, str] = {
    "2330": "台積電",
    "2308": "台達電",
    "2454": "聯發科",
    "3037": "欣興",
    "3189": "景碩",
    "6510": "精測",
    "3491": "昇達科",
    "2471": "資通",
    "1802": "台玻",
    "0050": "元大台灣50",
    "2317": "鴻海",
    "2412": "中華電",
    "AAPL": "蘋果",
    "NVDA": "輝達",
    "TSLA": "特斯拉",
    "MSFT": "微軟",
    "QQQ": "那斯達克100 ETF",
    "VOO": "標普500 ETF",
    "SPY": "標普500 ETF",
}

FALLBACK_USERS: Dict[str, Dict[str, str]] = {
    "oscar": {
        "display_name": "Oscar",
        "password_hash": hashlib.sha256("1234".encode("utf-8")).hexdigest(),
    },
    "guest": {
        "display_name": "訪客帳號",
        "password_hash": hashlib.sha256("1234".encode("utf-8")).hexdigest(),
    },
}


def _hash_password(password: str) -> str:
    return hashlib.sha256(password.encode("utf-8")).hexdigest()


def _load_users() -> Dict[str, Dict[str, str]]:
    users: Dict[str, Dict[str, str]] = {}
    try:
        if "auth_users" in st.secrets:
            raw_users = dict(st.secrets["auth_users"])
            for username, info in raw_users.items():
                u = str(username).strip().lower()
                info_dict = dict(info)
                pwd_hash = str(info_dict.get("password_hash", "")).strip()
                if not pwd_hash and "password" in info_dict:
                    pwd_hash = _hash_password(str(info_dict["password"]))
                if u and pwd_hash:
                    users[u] = {
                        "display_name": str(info_dict.get("display_name", u)),
                        "password_hash": pwd_hash,
                    }
    except Exception:
        pass
    return users if users else FALLBACK_USERS


def _verify_login(
    username: str, password: str, users: Dict[str, Dict[str, str]]
) -> Optional[Tuple[str, str]]:
    u = username.strip().lower()
    if not u or not password:
        return None
    record = users.get(u)
    if not record:
        return None
    if _hash_password(password) == record["password_hash"]:
        return u, record.get("display_name", u)
    return None


def normalize_ticker(raw_ticker: str) -> str:
    t = raw_ticker.strip().upper()
    if t.isdigit() and 4 <= len(t) <= 6:
        return f"{t}.TW"
    return t


@st.cache_data(ttl=86400)
def get_stock_label(ticker: str) -> str:
    clean_ticker = normalize_ticker(ticker)
    base_code = clean_ticker.replace(".TW", "").replace(".TWO", "")

    if base_code in KNOWN_STOCK_NAMES:
        return f"{KNOWN_STOCK_NAMES[base_code]} {base_code}"

    try:
        info = yf.Ticker(clean_ticker).info or {}
        name = info.get("longName") or info.get("shortName") or ""
        if name:
            return f"{name} ({clean_ticker})"
    except Exception:
        pass

    return clean_ticker


# ---------------------------------------------------------------------------
# 自選股儲存層：支援 Google Sheets（跨裝置永久保存）與網址參數備援
# ---------------------------------------------------------------------------
def _has_gsheets_config() -> bool:
    try:
        return "gsheets" in st.secrets and "gcp_service_account" in st.secrets
    except Exception:
        return False


def _get_gsheets_worksheet():
    import gspread
    from google.oauth2.service_account import Credentials

    scopes = [
        "https://www.googleapis.com/auth/spreadsheets",
        "https://www.googleapis.com/auth/drive",
    ]
    sa_info = dict(st.secrets["gcp_service_account"])
    creds = Credentials.from_service_account_info(sa_info, scopes=scopes)
    client = gspread.authorize(creds)

    gs_cfg = dict(st.secrets["gsheets"])
    sheet_url = str(gs_cfg.get("spreadsheet_url", "")).strip()
    sheet_key = str(gs_cfg.get("spreadsheet_key", "")).strip()
    worksheet_name = str(gs_cfg.get("worksheet_name", "watchlists")).strip() or "watchlists"

    if sheet_url:
        sh = client.open_by_url(sheet_url)
    elif sheet_key:
        sh = client.open_by_key(sheet_key)
    else:
        raise ValueError("缺少 spreadsheet_url 或 spreadsheet_key")

    try:
        ws = sh.worksheet(worksheet_name)
    except gspread.WorksheetNotFound:
        ws = sh.add_worksheet(title=worksheet_name, rows=200, cols=5)
        ws.append_row(["username", "tickers_json"])
    return ws


def load_user_watchlist(username: str) -> List[str]:
    if _has_gsheets_config():
        try:
            ws = _get_gsheets_worksheet()
            records = ws.get_all_records()
            for row in records:
                if str(row.get("username", "")).strip().lower() == username:
                    raw_tickers = row.get("tickers_json", "[]")
                    parsed = (
                        json.loads(raw_tickers)
                        if isinstance(raw_tickers, str)
                        else list(raw_tickers)
                    )
                    clean = [normalize_ticker(str(t)) for t in parsed if str(t).strip()]
                    return clean if clean else DEFAULT_WATCHLIST.copy()
        except Exception as exc:
            st.sidebar.warning(f"讀取雲端自選股失敗，改用網址參數：{exc}")

    raw_q = st.query_params.get("watch", "")
    q_list = [normalize_ticker(s) for s in str(raw_q).split(",") if s.strip()]
    return q_list if q_list else DEFAULT_WATCHLIST.copy()


def save_user_watchlist(username: str, tickers: List[str]) -> None:
    clean = [normalize_ticker(t) for t in tickers if t.strip()]
    if not clean:
        clean = DEFAULT_WATCHLIST.copy()

    try:
        st.query_params["watch"] = ",".join(clean)
    except Exception:
        pass

    if _has_gsheets_config():
        try:
            ws = _get_gsheets_worksheet()
            records = ws.get_all_records()
            target_row_idx = None
            for idx, row in enumerate(records, start=2):
                if str(row.get("username", "")).strip().lower() == username:
                    target_row_idx = idx
                    break

            payload = json.dumps(clean, ensure_ascii=False)
            if target_row_idx is not None:
                ws.update_cell(target_row_idx, 2, payload)
            else:
                ws.append_row([username, payload])
        except Exception as exc:
            st.sidebar.warning(f"儲存至 Google Sheets 失敗：{exc}")


# ---------------------------------------------------------------------------
# 行情抓取與策略 1：60 分K 價位重疊策略
# ---------------------------------------------------------------------------
@st.cache_data(ttl=300)
def fetch_60m_data(ticker: str, days: int) -> pd.DataFrame:
    symbol = normalize_ticker(ticker)
    period_days = min(max(days, 1), 730)
    df = yf.download(
        tickers=symbol,
        period=f"{period_days}d",
        interval="60m",
        auto_adjust=False,
        progress=False,
    )
    if df is None or df.empty:
        return pd.DataFrame()

    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)

    df = df.rename(columns=str.lower)
    needed = [c for c in ["open", "high", "low", "close", "volume"] if c in df.columns]
    df = df[needed].dropna(subset=["high", "low", "close"]).copy()
    df.index = pd.to_datetime(df.index)
    return df


def _calc_range_overlap(df: pd.DataFrame, bin_size: float) -> pd.DataFrame:
    if df.empty or bin_size <= 0:
        return pd.DataFrame(
            columns=["price_bin", "bin_low", "bin_high", "bin_mid", "overlap_count", "overlap_pct"]
        )

    low_min = float(df["low"].min())
    high_max = float(df["high"].max())

    start_edge = np.floor(low_min / bin_size) * bin_size
    end_edge = (np.floor(high_max / bin_size) + 1.0) * bin_size
    edges = np.arange(start_edge, end_edge + bin_size * 0.5, bin_size)

    rows = []
    total_bars = len(df)
    highs = df["high"].to_numpy(dtype=float)
    lows = df["low"].to_numpy(dtype=float)

    for i in range(len(edges) - 1):
        b_low = float(edges[i])
        b_high = float(edges[i + 1])
        b_mid = (b_low + b_high) / 2.0
        count = int(np.sum((highs >= b_low) & (lows <= b_high)))
        if count > 0:
            rows.append(
                {
                    "price_bin": f"{b_low:.2f} ~ {b_high:.2f}",
                    "bin_low": b_low,
                    "bin_high": b_high,
                    "bin_mid": b_mid,
                    "overlap_count": count,
                    "overlap_pct": round((count / total_bars) * 100.0, 2) if total_bars else 0.0,
                }
            )

    result = pd.DataFrame(rows)
    if not result.empty:
        result = result.sort_values(
            by=["overlap_count", "bin_mid"], ascending=[False, True]
        ).reset_index(drop=True)
    return result


def build_overlap_figure(
    stock_label: str,
    df: pd.DataFrame,
    overlap_df: pd.DataFrame,
    current_price: float,
) -> plt.Figure:
    fig, (ax_price, ax_hist) = plt.subplots(
        1,
        2,
        figsize=(12, 5),
        sharey=True,
        gridspec_kw={"width_ratios": [2.4, 1.2], "wspace": 0.05},
    )

    x_idx = np.arange(len(df))
    ax_price.plot(x_idx, df["close"].to_numpy(dtype=float), label="Close (60m)", linewidth=1.4)
    ax_price.axhline(
        current_price, linestyle="--", linewidth=1.1, label=f"Latest: {current_price:.2f}"
    )
    ax_price.set_title(f"{stock_label} - 60m Close & Price Overlap")
    ax_price.set_xlabel("Bar Index")
    ax_price.set_ylabel("Price")
    ax_price.grid(True, alpha=0.25)
    ax_price.legend(loc="best")

    if not overlap_df.empty:
        ax_hist.barh(
            overlap_df["bin_mid"].to_numpy(dtype=float),
            overlap_df["overlap_count"].to_numpy(dtype=float),
            height=(overlap_df["bin_high"] - overlap_df["bin_low"]).to_numpy(dtype=float) * 0.85,
            alpha=0.8,
        )
        ax_hist.axhline(current_price, linestyle="--", linewidth=1.1)
    ax_hist.set_title("Overlap Count")
    ax_hist.set_xlabel("Bars")
    ax_hist.grid(True, alpha=0.25)

    fig.tight_layout()
    return fig


# ---------------------------------------------------------------------------
# 策略 2（來自 Notebook）：近 N 日 60 分K 高低點 Top 5 與雙向回測／資金損益試算
# ---------------------------------------------------------------------------
def _filter_recent_trading_days(df: pd.DataFrame, trading_days: int) -> Tuple[pd.DataFrame, List]:
    working = df.copy()
    working.index = pd.to_datetime(working.index)
    working["trade_date"] = working.index.date
    recent_dates = sorted(working["trade_date"].unique())[-max(1, int(trading_days)) :]
    recent_df = working[working["trade_date"].isin(recent_dates)].copy()
    return recent_df, recent_dates


def _build_top5_by_column(
    df_recent: pd.DataFrame,
    col_name: str,
    round_decimals: Optional[int] = None,
    ascending_tie_price: bool = True,
) -> pd.DataFrame:
    working_df = df_recent.copy()
    decimals = 2 if round_decimals is None else int(round_decimals)
    working_df["target_price"] = working_df[col_name].round(decimals)

    records = []
    for price, group in working_df.groupby("target_price"):
        hit_times = [pd.Timestamp(ts).strftime("%Y-%m-%d %H:%M") for ts in group.index]
        records.append(
            {
                "price": float(price),
                "touch_count": int(len(group)),
                "hit_times": ", ".join(hit_times),
            }
        )

    if not records:
        return pd.DataFrame(columns=["rank", "price", "touch_count", "hit_times"])

    result_df = pd.DataFrame(records)
    result_df = (
        result_df.sort_values(
            by=["touch_count", "price"],
            ascending=[False, ascending_tie_price],
        )
        .head(5)
        .reset_index(drop=True)
    )
    result_df.insert(0, "rank", result_df.index + 1)
    return result_df


def build_top5_figure(
    stock_label: str, low_df: pd.DataFrame, high_df: pd.DataFrame
) -> plt.Figure:
    fig, axes = plt.subplots(1, 2, figsize=(13, 4.8))

    if not low_df.empty:
        axes[0].barh(
            low_df["price"].map(lambda v: f"{v:.2f}").iloc[::-1],
            low_df["touch_count"].iloc[::-1],
            alpha=0.85,
        )
    axes[0].set_title(f"{stock_label} - Low Top 5 (Support)")
    axes[0].set_xlabel("Touch Count")
    axes[0].set_ylabel("Price")
    axes[0].grid(True, alpha=0.25)

    if not high_df.empty:
        axes[1].barh(
            high_df["price"].map(lambda v: f"{v:.2f}").iloc[::-1],
            high_df["touch_count"].iloc[::-1],
            alpha=0.85,
        )
    axes[1].set_title(f"{stock_label} - High Top 5 (Resistance)")
    axes[1].set_xlabel("Touch Count")
    axes[1].set_ylabel("Price")
    axes[1].grid(True, alpha=0.25)

    fig.tight_layout()
    return fig


def run_combined_backtest_with_pnl(
    df_recent: pd.DataFrame,
    stop_loss_pct: float = 0.015,
    total_capital: float = 1_000_000.0,
    cost_pct: float = 0.003,
    round_decimals: Optional[int] = None,
) -> Tuple[List[float], List[float], pd.DataFrame, Dict[str, float]]:
    decimals = 2 if round_decimals is None else int(round_decimals)
    high_counts = df_recent["high"].round(decimals).value_counts()
    low_counts = df_recent["low"].round(decimals).value_counts()

    resistance_levels = sorted([float(x) for x in high_counts.head(5).index.tolist()])
    support_levels = sorted([float(x) for x in low_counts.head(5).index.tolist()])

    trades_detail = []
    for idx, row in df_recent.iterrows():
        time_str = pd.Timestamp(idx).strftime("%Y-%m-%d %H:%M")
        h_val = float(row["high"])
        l_val = float(row["low"])
        c_val = float(row["close"])

        matched = False
        # 做空觸發（觸及壓力關卡）
        for res_price in resistance_levels:
            if h_val >= res_price and l_val <= res_price:
                sl_price = res_price * (1.0 + stop_loss_pct)
                if h_val >= sl_price:
                    exit_price = sl_price
                    pnl_pct = -stop_loss_pct
                    result = "停損 (FAIL)"
                else:
                    exit_price = c_val
                    pnl_pct = (res_price - exit_price) / res_price
                    result = "獲利 (WIN)" if pnl_pct > 0 else "微虧/平盤 (FAIL)"

                trades_detail.append(
                    {
                        "時間": time_str,
                        "交易類型": "做空 (SHORT)",
                        "觸發價格": round(res_price, 2),
                        "設定停損價": round(sl_price, 2),
                        "出場價": round(exit_price, 2),
                        "該K棒高/低價": f"H: {h_val:.2f} / L: {l_val:.2f}",
                        "該K棒收盤價": round(c_val, 2),
                        "報酬率": round(pnl_pct * 100.0, 2),
                        "交易結果": result,
                        "單筆損益(元)": (pnl_pct - cost_pct) * total_capital,
                        "_pnl_pct": pnl_pct,
                    }
                )
                matched = True
                break

        # 同根 K 棒若未觸發做空，再檢查做多觸發（觸及支撐關卡）
        if not matched:
            for supp_price in support_levels:
                if l_val <= supp_price and h_val >= supp_price:
                    sl_price = supp_price * (1.0 - stop_loss_pct)
                    if l_val <= sl_price:
                        exit_price = sl_price
                        pnl_pct = -stop_loss_pct
                        result = "停損 (FAIL)"
                    else:
                        exit_price = c_val
                        pnl_pct = (exit_price - supp_price) / supp_price
                        result = "獲利 (WIN)" if pnl_pct > 0 else "微損/平盤 (FAIL)"

                    trades_detail.append(
                        {
                            "時間": time_str,
                            "交易類型": "做多 (LONG)",
                            "觸發價格": round(supp_price, 2),
                            "設定停損價": round(sl_price, 2),
                            "出場價": round(exit_price, 2),
                            "該K棒高/低價": f"H: {h_val:.2f} / L: {l_val:.2f}",
                            "該K棒收盤價": round(c_val, 2),
                            "報酬率": round(pnl_pct * 100.0, 2),
                            "交易結果": result,
                            "單筆損益(元)": (pnl_pct - cost_pct) * total_capital,
                            "_pnl_pct": pnl_pct,
                        }
                    )
                    break

    trades_df = pd.DataFrame(trades_detail)
    if trades_df.empty:
        summary = {
            "total_trades": 0,
            "long_count": 0,
            "short_count": 0,
            "win_count": 0,
            "fail_count": 0,
            "win_rate": 0.0,
            "net_win_count": 0,
            "total_cost": 0.0,
            "total_pnl": 0.0,
        }
        return resistance_levels, support_levels, trades_df, summary

    total_trades = len(trades_df)
    long_count = int((trades_df["交易類型"] == "做多 (LONG)").sum())
    short_count = int((trades_df["交易類型"] == "做空 (SHORT)").sum())
    win_count = int(trades_df["交易結果"].str.startswith("獲利").sum())
    fail_count = int(total_trades - win_count)
    win_rate = (win_count / total_trades) * 100.0 if total_trades else 0.0
    net_win_count = int((trades_df["_pnl_pct"] > cost_pct).sum())
    total_cost = total_trades * total_capital * cost_pct
    total_pnl = float(trades_df["單筆損益(元)"].sum())

    summary = {
        "total_trades": total_trades,
        "long_count": long_count,
        "short_count": short_count,
        "win_count": win_count,
        "fail_count": fail_count,
        "win_rate": win_rate,
        "net_win_count": net_win_count,
        "total_cost": total_cost,
        "total_pnl": total_pnl,
    }
    return resistance_levels, support_levels, trades_df.drop(columns=["_pnl_pct"]), summary


# ---------------------------------------------------------------------------
# 側邊欄：帳密登入與每人獨立自選股管理
# ---------------------------------------------------------------------------
users_db = _load_users()

if "auth_user" not in st.session_state:
    st.session_state.auth_user = None
if "auth_display_name" not in st.session_state:
    st.session_state.auth_display_name = ""

st.sidebar.header("🔐 帳號登入")

if st.session_state.auth_user is None:
    with st.sidebar.form("login_form"):
        input_user = st.text_input("帳號", placeholder="例如：oscar 或 guest")
        input_pwd = st.text_input("密碼", type="password", placeholder="請輸入密碼")
        submitted = st.form_submit_button("登入", use_container_width=True)

    if submitted:
        verified = _verify_login(input_user, input_pwd, users_db)
        if verified:
            st.session_state.auth_user, st.session_state.auth_display_name = verified
            st.session_state.watchlist = load_user_watchlist(st.session_state.auth_user)
            st.rerun()
        else:
            st.sidebar.error("帳號或密碼錯誤，請再試一次。")

    if "auth_users" not in st.secrets:
        st.sidebar.caption(
            "示範帳號：`oscar` / `guest`，密碼皆為 `1234`（可在 Streamlit Secrets 設定 `auth_users`）。"
        )
    st.info(
        "請先在左側邊欄輸入帳號密碼登入，即可使用你的獨立自選股清單與 60 分K 分析／回測功能。"
    )
    st.stop()

current_user = st.session_state.auth_user
current_display = st.session_state.auth_display_name

st.sidebar.success(f"已登入：{current_display}（`{current_user}`）")
if st.sidebar.button("登出", use_container_width=True):
    st.session_state.auth_user = None
    st.session_state.auth_display_name = ""
    st.session_state.pop("watchlist", None)
    st.rerun()

if "watchlist" not in st.session_state or st.session_state.get("watchlist_owner") != current_user:
    st.session_state.watchlist = load_user_watchlist(current_user)
    st.session_state.watchlist_owner = current_user

st.sidebar.divider()
st.sidebar.subheader("📌 我的自選股清單")

selected_watch = st.sidebar.selectbox(
    "從自選股快速切換",
    options=st.session_state.watchlist,
    key=f"watch_select_{current_user}",
)

new_symbol = st.sidebar.text_input(
    "新增股票代號", placeholder="例如 2330 或 2471", key=f"new_sym_{current_user}"
)
col_add, col_del = st.sidebar.columns(2)

if col_add.button("➕ 加入", use_container_width=True):
    sym = normalize_ticker(new_symbol)
    if sym and sym not in st.session_state.watchlist:
        st.session_state.watchlist.append(sym)
        save_user_watchlist(current_user, st.session_state.watchlist)
        st.rerun()

if col_del.button("🗑️ 移除選中", use_container_width=True):
    if len(st.session_state.watchlist) > 1 and selected_watch in st.session_state.watchlist:
        st.session_state.watchlist.remove(selected_watch)
        save_user_watchlist(current_user, st.session_state.watchlist)
        st.rerun()

st.sidebar.caption("目前清單：" + ", ".join(st.session_state.watchlist))
if _has_gsheets_config():
    st.sidebar.caption("☁️ 已啟用 Google Sheets 跨裝置同步")
else:
    st.sidebar.caption("🔗 未設定 Google Sheets，目前同步於網址參數（`?watch=...`）")


# ---------------------------------------------------------------------------
# 主畫面
# ---------------------------------------------------------------------------
st.title("📈 60 分K 價位重疊與支撐壓力回測器")
st.caption(f"目前使用者：{current_display}（`{current_user}`）｜自選股清單已與個人帳號綁定")

col_t, col_d, col_b = st.columns([2, 1, 1])
with col_t:
    raw_input_ticker = st.text_input("查詢股票代號", value=selected_watch)
with col_d:
    days = st.number_input("抓取天數（60m）", min_value=5, max_value=60, value=30, step=5)
with col_b:
    bin_size = st.number_input(
        "重疊區間寬度（bin_size）", min_value=0.01, value=5.0, step=0.5
    )

st.button("🚀 執行分析", type="primary")

ticker = normalize_ticker(raw_input_ticker)
stock_label = get_stock_label(ticker)

if not ticker:
    st.warning("請先輸入或選擇股票代號。")
    st.stop()

with st.spinner(f"正在抓取 {stock_label}（{ticker}）近 {days} 天 60 分K 資料..."):
    df = fetch_60m_data(ticker, int(days))

if df.empty:
    st.error(f"查無 {stock_label}（{ticker}）的 60 分K 資料，請確認代號是否正確或稍後再試。")
    st.stop()

latest_price = float(df["close"].iloc[-1])

tab_overlap, tab_top5_bt = st.tabs(
    ["📊 60 分K 價位重疊分析", "🎯 高低點 Top 5 支撐壓力 & 雙向回測"]
)

with tab_overlap:
    overlap_df = _calc_range_overlap(df, float(bin_size))
    st.subheader(f"📊 {stock_label}（{ticker}）")

    m1, m2, m3 = st.columns(3)
    m1.metric("最新收盤價（60m）", f"{latest_price:.2f}")
    m2.metric("有效 60 分K 根數", f"{len(df)}")
    if not overlap_df.empty:
        top_row = overlap_df.iloc[0]
        m3.metric(
            "最高重疊區間",
            f"{top_row['price_bin']}（{int(top_row['overlap_count'])} 根）",
        )
    else:
        m3.metric("最高重疊區間", "無資料")

    fig = build_overlap_figure(stock_label, df, overlap_df, latest_price)
    st.pyplot(fig, use_container_width=True)
    plt.close(fig)

    st.subheader("📋 價位重疊統計排行")
    if overlap_df.empty:
        st.info("目前參數下沒有重疊區間，請調整 `bin_size` 或抓取天數。")
    else:
        st.dataframe(overlap_df, use_container_width=True, hide_index=True)

with tab_top5_bt:
    st.subheader(f"🎯 {stock_label}（{ticker}）近 N 日高低點 Top 5 與雙向回測")

    c1, c2, c3, c4 = st.columns(4)
    with c1:
        trading_days = st.number_input(
            "統計交易日數（trading_days）", min_value=1, max_value=20, value=5, step=1
        )
    with c2:
        stop_loss_pct_input = st.number_input(
            "單邊硬停損比例（%）", min_value=0.1, max_value=20.0, value=1.5, step=0.1
        )
    with c3:
        total_capital = st.number_input(
            "試算資金部位（元）", min_value=10000.0, value=1_000_000.0, step=100000.0
        )
    with c4:
        cost_pct_input = st.number_input(
            "單筆交易成本估算（%）", min_value=0.0, max_value=5.0, value=0.3, step=0.05
        )

    df_recent, recent_dates = _filter_recent_trading_days(df, int(trading_days))
    if df_recent.empty:
        st.warning(f"{stock_label} 在最近 {int(trading_days)} 個交易日內沒有可用的 60 分K 資料。")
    else:
        st.caption(
            f"納入統計交易日（共 {len(recent_dates)} 天）：{recent_dates[0]} 至 {recent_dates[-1]}｜"
            f"60 分K 根數：{len(df_recent)} 根"
        )

        low_top5 = _build_top5_by_column(
            df_recent=df_recent,
            col_name="low",
            round_decimals=2,
            ascending_tie_price=True,
        )
        high_top5 = _build_top5_by_column(
            df_recent=df_recent,
            col_name="high",
            round_decimals=2,
            ascending_tie_price=False,
        )

        fig_top5 = build_top5_figure(stock_label, low_top5, high_top5)
        st.pyplot(fig_top5, use_container_width=True)
        plt.close(fig_top5)

        col_low, col_high = st.columns(2)
        with col_low:
            st.markdown("#### 最低價 Top 5（潛在支撐）")
            st.dataframe(low_top5, use_container_width=True, hide_index=True)
        with col_high:
            st.markdown("#### 最高價 Top 5（潛在壓力）")
            st.dataframe(high_top5, use_container_width=True, hide_index=True)

        st.divider()
        st.markdown("#### 💰 雙向綜合回測與資金損益試算")

        res_levels, supp_levels, trades_df, summary = run_combined_backtest_with_pnl(
            df_recent=df_recent,
            stop_loss_pct=float(stop_loss_pct_input) / 100.0,
            total_capital=float(total_capital),
            cost_pct=float(cost_pct_input) / 100.0,
            round_decimals=2,
        )

        st.write(f"**排序後壓力關卡（Resistance Levels）：** `{res_levels}`")
        st.write(f"**排序後支撐關卡（Support Levels）：** `{supp_levels}`")

        s1, s2, s3, s4 = st.columns(4)
        s1.metric("總交易次數", f"{summary['total_trades']} 次")
        s2.metric("雙向勝率（WIN）", f"{summary['win_rate']:.2f} %")
        s3.metric("實質獲利次數（扣成本）", f"{summary['net_win_count']} 次")
        s4.metric("累計總損益（含成本）", f"{summary['total_pnl']:,.0f} 元")

        st.caption(
            f"做多觸發：{summary['long_count']} 次｜做空觸發：{summary['short_count']} 次｜"
            f"估計交易總成本：{summary['total_cost']:,.0f} 元"
        )

        if trades_df.empty:
            st.info("目前參數與區間內沒有觸發回測進場訊號。")
        else:
            st.dataframe(trades_df, use_container_width=True, hide_index=True)