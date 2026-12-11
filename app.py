import hashlib
import json
from typing import Dict, List, Optional, Tuple

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import streamlit as st
import yfinance as yf

st.set_page_config(page_title="60 分K 價位重疊策略分析器", layout="wide")

DEFAULT_WATCHLIST = ["2330.TW", "2308.TW", "2454.TW", "3037.TW", "QQQ"]

KNOWN_STOCK_NAMES: Dict[str, str] = {
    "2330": "台積電",
    "2308": "台達電",
    "2454": "聯發科",
    "3037": "欣興",
    "3189": "景碩",
    "6510": "精測",
    "3491": "昇達科",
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

# 預設示範帳號（密碼皆為 1234，建議上線前改為自己的帳號密碼或放到 st.secrets）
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
    """
    優先從 st.secrets["auth_users"] 讀取使用者帳號與雜湊密碼，
    未設定時使用 FALLBACK_USERS。
    """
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
    """回傳例如 '台積電 2330' 或 '欣興 3037' 的顯示名稱"""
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
# 自選股儲存層：支援 Google Sheets（跨裝置永久保存）與 Session/網址備援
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
# 行情抓取與 60 分K 價位重疊策略邏輯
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
        "請先在左側邊欄輸入帳號密碼登入，即可使用你的獨立自選股清單與 60 分K 價位重疊策略分析器。"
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
    "新增股票代號", placeholder="例如 2330 或 AAPL", key=f"new_sym_{current_user}"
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
# 主畫面：60 分K 價位重疊策略分析器
# ---------------------------------------------------------------------------
st.title("📈 60 分K 價位重疊策略分析器")
st.caption(f"目前使用者：{current_display}（`{current_user}`）｜自選股清單已與個人帳號綁定")

col_t, col_d, col_b = st.columns([2, 1, 1])
with col_t:
    raw_input_ticker = st.text_input("查詢股票代號", value=selected_watch)
with col_d:
    days = st.number_input("回看天數", min_value=1, max_value=365, value=20, step=1)
with col_b:
    bin_size = st.number_input(
        "價位區間寬度（bin_size）", min_value=0.01, value=5.0, step=0.5
    )

run_btn = st.button("🚀 執行分析", type="primary")

ticker = normalize_ticker(raw_input_ticker)
stock_label = get_stock_label(ticker)

if run_btn or ticker:
    if not ticker:
        st.warning("請先輸入或選擇股票代號。")
    else:
        with st.spinner(f"正在抓取 {stock_label}（{ticker}）近 {days} 天 60 分K 資料..."):
            df = fetch_60m_data(ticker, int(days))

        if df.empty:
            st.error(f"查無 {stock_label}（{ticker}）的 60 分K 資料，請確認代號是否正確或稍後再試。")
        else:
            latest_price = float(df["close"].iloc[-1])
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
                st.info("目前參數下沒有重疊區間，請調整 `bin_size` 或回看天數。")
            else:
                st.dataframe(overlap_df, use_container_width=True, hide_index=True)