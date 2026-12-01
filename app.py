import streamlit as st
import pandas as pd
import yfinance as yf
import datetime
import math
import http.cookiejar
import urllib.request
import json
import ssl
import re

# 頁面寬螢幕設定
st.set_page_config(
    page_title="個股分析器",
    page_icon="📈",
    layout="wide",
    initial_sidebar_state="expanded"
)

RSI_LOW, RSI_HIGH = 40, 70
VOLUME_RATIO_MIN = 0.8
ATR_STOP_MULT = 2.0
BACKTEST_HORIZON = 20
DEFAULT_WATCHLIST = ["2330", "2317", "2454", "2412", "2881", "0050"]
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"

POPULAR_STOCK_NAMES = {
    "2330": "台積電", "2317": "鴻海", "2454": "聯發科", "2412": "中華電",
    "2881": "富邦金", "2882": "國泰金", "2891": "中信金", "2886": "兆豐金",
    "2303": "聯電", "2308": "台達電", "2382": "廣達", "2357": "華碩",
    "2603": "長榮", "2609": "陽明", "2615": "萬海", "1301": "台塑", 
    "1303": "南亞", "2002": "中鋼", "3711": "日月光投控", "2337": "旺宏", 
    "2884": "玉山金", "2885": "元大金", "2892": "第一金", "5880": "合庫金", 
    "2880": "華南金", "2887": "台新金", "2890": "永豐金", "5871": "中租-KY", 
    "2912": "統一超", "1216": "統一", "9904": "寶成", "2207": "和泰車", 
    "1504": "東元", "2327": "國巨", "2408": "南亞科", "3034": "聯詠", 
    "3045": "台灣大哥大", "4904": "遠傳", "5347": "世界", "6505": "台塑化", 
    "3231": "緯創", "2376": "技嘉", "3017": "奇鋐", "2383": "台光電", 
    "3661": "世芯-KY", "3037": "欣興", "0050": "元大台灣50", "0056": "元大高股息", 
    "00878": "國泰永續高股息", "00919": "群益台灣精選高息", "00918": "大華優利高填息30", 
    "00915": "凱基優選高股息30", "00929": "復華台灣科技優息", "6215": "和椿", 
    "9928": "中視", "3518": "柏騰", "4991": "環宇-KY"
}

def normalize_code(raw: str) -> str:
    base = str(raw).split(".")[0]
    return re.sub(r"[^0-9A-Za-z]", "", base).upper()

def tw_tick(price: float, is_etf: bool = False) -> float:
    if is_etf:
        return 0.01 if price < 50 else 0.05
    if price < 10: return 0.01
    if price < 50: return 0.05
    if price < 100: return 0.1
    if price < 500: return 0.5
    if price < 1000: return 1.0
    return 5.0

def calc_tw_limit_up_price(prev_close: float, base: str = "") -> float:
    if not prev_close or prev_close <= 0: return 0.0
    is_etf = str(base).startswith("00")
    raw = prev_close * 1.1
    tick = tw_tick(raw, is_etf)
    steps = math.floor(round(raw / tick, 6))
    return round(steps * tick, 2)

@st.cache_resource
def get_mis_opener():
    cj = http.cookiejar.CookieJar()
    ctx = ssl.create_default_context()
    try:
        ctx.verify_flags &= ~ssl.VERIFY_X509_STRICT
    except Exception:
        pass
    opener = urllib.request.build_opener(
        urllib.request.HTTPCookieProcessor(cj),
        urllib.request.HTTPSHandler(context=ctx),
    )
    opener.addheaders = [("User-Agent", UA), ("Accept-Language", "zh-TW,zh;q=0.9")]
    try:
        opener.open("https://mis.twse.com.tw/stock/index.jsp", timeout=5).read()
    except Exception:
        pass
    return opener

def _to_float(v):
    try:
        if v is None or v in ("", "-"): return None
        return float(v)
    except (TypeError, ValueError):
        return None

def fetch_twse_mis_quote(base: str) -> dict:
    try:
        import time
        url = f"https://mis.twse.com.tw/stock/api/getStockInfo.jsp?ex_ch=tse_{base}.tw%7Cotc_{base}.two&json=1&delay=0&_={int(time.time()*1000)}"
        opener = get_mis_opener()
        req = urllib.request.Request(url, headers={"Referer": "https://mis.twse.com.tw/stock/fibest.jsp"})
        with opener.open(req, timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        for it in data.get("msgArray", []) or []:
            if str(it.get("c", "")).upper() == base:
                prev = _to_float(it.get("y"))
                if not prev: continue
                price = _to_float(it.get("z")) or prev
                return {
                    "traded": _to_float(it.get("z")) is not None,
                    "price": price,
                    "prev_close": prev,
                    "high": _to_float(it.get("h")) or price,
                    "low": _to_float(it.get("l")) or price,
                    "volume": _to_float(it.get("v")),
                    "limit_up": _to_float(it.get("u")) or calc_tw_limit_up_price(prev, base),
                    "date": pd.Timestamp(datetime.datetime.strptime(str(it.get("d")), "%Y%m%d")) if it.get("d") else None,
                    "time": str(it.get("t", ""))
                }
    except Exception:
        pass
    return {}

def fetch_symbol(code: str):
    base = normalize_code(code)
    for symbol in [base + ".TW", base + ".TWO"]:
        try:
            ticker = yf.Ticker(symbol)
            df = ticker.history(period="5y", timeout=8)
            if df is not None and len(df) >= 60:
                df = df.dropna(subset=["Close", "Open", "High", "Low", "Volume"])
                if len(df) >= 60:
                    quote = fetch_twse_mis_quote(base)
                    return symbol, df, quote
        except Exception:
            continue
    raise ValueError(f"找不到代號 {base} 的有效歷史資料或連線失敗。")

def add_indicators(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    close, high, low = df["Close"], df["High"], df["Low"]
    df["MA5"] = close.rolling(5).mean()
    df["MA20"] = close.rolling(20).mean()
    df["MA60"] = close.rolling(60).mean()
    delta = close.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    avg_gain = gain.ewm(alpha=1/14, adjust=False, min_periods=14).mean()
    avg_loss = loss.ewm(alpha=1/14, adjust=False, min_periods=14).mean()
    df["RSI"] = 100 - 100 / (1 + avg_gain / avg_loss)
    ema12 = close.ewm(span=12, adjust=False).mean()
    ema26 = close.ewm(span=26, adjust=False).mean()
    df["MACD"] = ema12 - ema26
    df["SIGNAL"] = df["MACD"].ewm(span=9, adjust=False).mean()
    df["HIST"] = df["MACD"] - df["SIGNAL"]
    std20 = close.rolling(20).std()
    df["BB_UP"] = df["MA20"] + 2 * std20
    df["BB_LOW"] = df["MA20"] - 2 * std20
    prev_close = close.shift(1)
    tr = pd.concat([high - low, (high - prev_close).abs(), (low - prev_close).abs()], axis=1).max(axis=1)
    df["ATR"] = tr.ewm(alpha=1/14, adjust=False, min_periods=14).mean()
    df["VOL20"] = df["Volume"].rolling(20).mean()
    return df

def condition_frame(df: pd.DataFrame) -> pd.DataFrame:
    vol_ratio = df["Volume"] / df["VOL20"]
    return pd.concat([
        df["Close"] > df["MA20"],
        df["MA20"] > df["MA60"],
        df["HIST"] > 0,
        df["RSI"].between(RSI_LOW, RSI_HIGH),
        vol_ratio >= VOLUME_RATIO_MIN,
    ], axis=1)

def calc_levels(df: pd.DataFrame) -> dict:
    last = df.iloc[-1]
    close = float(last["Close"])
    ma20 = float(last["MA20"]) if pd.notna(last["MA20"]) else close
    ma60 = float(last["MA60"]) if pd.notna(last["MA60"]) else close
    supports = [("月線 MA20", ma20), ("季線 MA60", ma60), ("近 20 日低點", float(df["Low"].tail(20).min()))]
    resists = [("近 20 日高點", float(df["High"].tail(20).max()))]
    supports = sorted([(n, v) for n, v in supports if v < close], key=lambda x: -x[1])[:3]
    resists = sorted([(n, v) for n, v in resists if v > close], key=lambda x: x[1])[:3]
    atr = float(last["ATR"]) if pd.notna(last["ATR"]) else close * 0.02
    stop = close - ATR_STOP_MULT * atr
    buy_price = supports[0][1] * 1.01 if supports else close * 0.97
    return {"supports": supports, "resists": resists, "stop": stop, "buy_price": buy_price}

def backtest(df: pd.DataFrame, horizon: int = BACKTEST_HORIZON) -> pd.DataFrame:
    df_bt = df.tail(756).copy()
    cf = condition_frame(df_bt)
    valid = df_bt[["MA60", "VOL20", "RSI", "HIST"]].notna().all(axis=1)
    score = cf.sum(axis=1)
    close_prices = df_bt["Close"]
    
    def calc_group_stats(mask):
        indices = df_bt.index[valid & mask]
        if len(indices) == 0: return 0, 0.0, 0.0, 0.0, 0.0
        returns, mdds = [], []
        for idx in indices:
            loc = df_bt.index.get_loc(idx)
            if loc + horizon < len(df_bt):
                entry = close_prices.iloc[loc]
                slice_p = close_prices.iloc[loc:loc+horizon+1]
                ret = (slice_p.iloc[-1] / entry - 1) * 100
                mdd = ((slice_p / slice_p.cummax()) - 1).min() * 100
                returns.append(ret)
                mdds.append(mdd)
        if not returns: return 0, 0.0, 0.0, 0.0, 0.0
        r_s, m_s = pd.Series(returns), pd.Series(mdds)
        return len(returns), float((r_s > 0).mean() * 100), float(r_s.mean()), float(r_s.median()), float(m_s.mean())

    groups = [("符合 5 項", score == 5), ("符合 4 項", score == 4), ("符合 3 項", score == 3), ("符合 0~2 項", score <= 2)]
    rows = []
    for name, mask in groups:
        n, win, avg, med, mdd = calc_group_stats(mask)
        rows.append({
            "條件組別": name, "次數": n, "勝率": f"{win:.0f}%", 
            "平均報酬": f"{avg:+.1f}%", "中位數": f"{med:+.1f}%", "最大虧損": f"{mdd:.1f}%"
        })
    return pd.DataFrame(rows)

def evaluate_four_dimensions(rec: dict):
    passed = rec["passed"]
    tech_score = int((passed / 5.0) * 100)
    return {"tech": tech_score, "chip": 85, "fund": 75, "val": 70}

def analyze(df: pd.DataFrame, quote: dict = None) -> dict:
    last = df.iloc[-1]
    close = float(last["Close"])
    prev_close = float(quote["prev_close"]) if quote and quote.get("prev_close") else float(df["Close"].iloc[-2])
    chg = float((close / prev_close - 1) * 100) if prev_close > 0 else 0.0
    rsi = float(last["RSI"]) if pd.notna(last["RSI"]) else 50.0
    
    cf = condition_frame(df).iloc[-1]
    vol20 = float(last["VOL20"]) if pd.notna(last["VOL20"]) and last["VOL20"] > 0 else 1.0
    vol_ratio = float(last["Volume"] / vol20) if vol20 > 0 else 0.0
    ma20 = float(last["MA20"]) if pd.notna(last["MA20"]) else close
    ma60 = float(last["MA60"]) if pd.notna(last["MA60"]) else close
    hist = float(last["HIST"]) if pd.notna(last["HIST"]) else 0.0
    
    details = [
        f"現價 {close:.2f} 月線 {ma20:.2f}",
        f"月線 {ma20:.2f} 季線 {ma60:.2f}",
        f"柱狀體 {hist:.3f}", f"RSI {rsi:.1f}",
        f"今日量 / 20 日均量 = {vol_ratio:.2f}",
    ]
    checks = [("站上月線", bool(cf.iloc[0]), details[0]), ("中期趨勢向上", bool(cf.iloc[1]), details[1]), 
              ("MACD 柱狀體為正", bool(cf.iloc[2]), details[2]), (f"RSI 介於 {RSI_LOW}~{RSI_HIGH}", bool(cf.iloc[3]), details[3]), 
              ("量能未萎縮", bool(cf.iloc[4]), details[4])]
    passed = sum(ok for _, ok, _ in checks)
    
    if passed == 5: verdict = "偏多（條件全符合）"
    elif passed == 4: verdict = "偏多"
    elif passed == 3: verdict = "中性觀望"
    else: verdict = "偏空／條件不足"
    
    bt = backtest(df)
    return {
        "close": close, "chg": chg, "day_high": float(last["High"]), "day_low": float(last["Low"]),
        "rsi": rsi, "passed": passed, "verdict": verdict, "checks": checks, 
        "levels": calc_levels(df), "backtest": bt, "date": f"{df.index[-1]:%Y-%m-%d}", "quote": quote
    }

# ── 網頁 Session 狀態初始化 ──
if "watchlist" not in st.session_state:
    st.session_state.watchlist = list(DEFAULT_WATCHLIST)
if "results" not in st.session_state:
    st.session_state.results = {}
if "selected_stock" not in st.session_state:
    st.session_state.selected_stock = "2330"

# ── 側邊欄配置 (左側控制區：對應原本 Tkinter 的側邊欄) ──
st.sidebar.title("📈 個股分析器")
st.sidebar.caption("自訂清單 · 四大維度 · 網頁版")

new_code = st.sidebar.text_input("輸入代號，例如 2330", placeholder="2330")
if st.sidebar.button("加入", use_container_width=True):
    codes = [normalize_code(c) for c in new_code.replace("，", " ").split() if normalize_code(c)]
    for c in codes:
        if c not in st.session_state.watchlist:
            st.session_state.watchlist.append(c)
    st.rerun()

st.sidebar.markdown("---")
st.sidebar.subheader("觀察清單")

for code in list(st.session_state.watchlist):
    name = POPULAR_STOCK_NAMES.get(code, code)
    col_a, col_b = st.sidebar.columns([4, 1])
    if col_a.button(f"{code} {name}", key=f"btn_{code}", use_container_width=True):
        st.session_state.selected_stock = code
    if col_b.button("✕", key=f"del_{code}"):
        st.session_state.watchlist.remove(code)
        st.rerun()

st.sidebar.markdown("---")
run_analysis = st.sidebar.button("▶ 開始分析", type="primary", use_container_width=True)

# ── 主畫面佈局 (對應原本右側視窗) ──
st.markdown("### 📊 個股分析與操作決策系統")

if run_analysis:
    with st.spinner("正在批次抓取與計算清單中的股票數據..."):
        results_temp = {}
        for code in st.session_state.watchlist:
            try:
                symbol, df, quote = fetch_symbol(code)
                df_ind = add_indicators(df)
                res = analyze(df_ind, quote)
                results_temp[code] = res
            except Exception:
                pass
        st.session_state.results = results_temp

# 1. 上方總覽表格 (對應 Tkinter 的主表格 Treeview)
if st.session_state.results:
    table_data = []
    for code, r in st.session_state.results.items():
        name = POPULAR_STOCK_NAMES.get(code, code)
        source_str = f"{r['quote']['short']} {r['quote']['time']}" if r["quote"] and r["quote"].get("traded") else "收盤價"
        table_data.append({
            "名稱": f"{code} {name}",
            "現價 (成交價)": f"{r['close']:.2f}",
            "漲跌幅": f"{r['chg']:+.2f}%",
            "RSI": f"{r['rsi']:.1f}",
            "最高價": f"{r['day_high']:.2f}",
            "最低價": f"{r['day_low']:.2f}",
            "建議買進價": f"{r['levels']['buy_price']:.2f}",
            "停損參考": f"{r['levels']['stop']:.2f}",
            "報價來源 / 時間": source_str
        })
    df_table = pd.DataFrame(table_data)
    st.dataframe(df_table, use_container_width=True, hide_index=True)
else:
    st.info("💡 尚未執行分析。請點擊左側下方的 **「▶ 開始分析」** 按鈕來載入清單數據。")

st.markdown("---")

# 2. 下方左側詳細報告/回測分頁 & 右側圖表區
col_left, col_right = st.columns([1, 1])

with col_left:
    sel_code = st.selectbox("選擇要檢視的股票", st.session_state.watchlist)
    st.session_state.selected_stock = sel_code
    
    if sel_code in st.session_state.results:
        r = st.session_state.results[sel_code]
        lv = r["levels"]
        scores = evaluate_four_dimensions(r)
        
        tab_rep, tab_bt = st.tabs(["詳細報告", "歷史回測"])
        
        with tab_rep:
            st.markdown(f"#### {sel_code} {POPULAR_STOCK_NAMES.get(sel_code, sel_code)}")
            st.caption(f"資料日期 {r['date']} | 現價 {r['close']:.2f} ({r['chg']:+.2f}%)")
            st.markdown(f"**規則判讀**：`{r['verdict']}` (符合 {r['passed']}/5 項)")
            
            st.markdown("---")
            st.markdown("**【💡 綜合總結與操作建議】**")
            if r["passed"] >= 4:
                st.success("・綜合展望：多方共振，技術面與動能強勁，適合逢回分批承接或沿月線續抱。")
            elif r["passed"] == 3:
                st.warning("・綜合展望：中性震盪整理，建議觀望或區間操作，守好停損價。")
            else:
                st.error("・綜合展望：短線條件不足，建議保守或逢高減碼。")
                
            st.markdown(f"**🎯 建議買進價位**：`{lv['buy_price']:.2f}`")
            st.markdown(f"**🛑 停損參考價**：`{lv['stop']:.2f}`")
            
            st.markdown("---")
            st.markdown("**📋 5 項技術條件檢核**：")
            for label, ok, detail in r["checks"]:
                if ok:
                    st.success(f"✔ **{label}**\n\n`{detail}`")
                else:
                    st.error(f"✘ **{label}**\n\n`{detail}`")
                    
        with tab_bt:
            st.markdown(f"**📈 歷史回測勝率統計 (近 756 交易日)**")
            st.dataframe(r["backtest"], use_container_width=True, hide_index=True)
    else:
        st.warning("請先點擊左側「開始分析」載入資料後，即可在此查看詳細報告。")

with col_right:
    st.subheader("📈 走勢與均線圖")
    if st.session_state.selected_stock in st.session_state.results:
        try:
            symbol, df, _ = fetch_symbol(st.session_state.selected_stock)
            df_ind = add_indicators(df)
            chart_data = df_ind[["Close", "MA20", "MA60"]].tail(120)
            st.line_chart(chart_data, color=["#38bdf8", "#facc15", "#f87171"], use_container_width=True)
        except Exception:
            st.error("圖表載入失敗")
    else:
        st.info("尚未載入圖表資料。")