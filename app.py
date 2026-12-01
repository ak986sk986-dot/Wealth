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

# 頁面設定（必須放在所有 streamlit 指令的最前面）
st.set_page_config(
    page_title="個股分析與操作決策系統",
    page_icon="📈",
    layout="wide",
    initial_sidebar_state="expanded"
)

RSI_LOW, RSI_HIGH = 40, 70
VOLUME_RATIO_MIN = 0.8
ATR_STOP_MULT = 2.0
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
    url = f"https://mis.twse.com.tw/stock/api/getStockInfo.jsp?ex_ch=tse_{base}.tw%7Cotc_{base}.two&json=1&delay=0&_={int(time.time()*1000)}" if 'time' in globals() else ""
    # 簡單用標準 urllib 抓取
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
            df = ticker.history(period="2y", timeout=6)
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

def analyze(df: pd.DataFrame, quote: dict = None) -> dict:
    last = df.iloc[-1]
    close = float(last["Close"])
    prev_close = float(quote["prev_close"]) if quote and quote.get("prev_close") else float(df["Close"].iloc[-2])
    chg = float((close / prev_close - 1) * 100) if prev_close > 0 else 0.0
    rsi = float(last["RSI"]) if pd.notna(last["RSI"]) else 50.0
    cf = condition_frame(df).iloc[-1]
    checks = [("站上月線", bool(cf.iloc[0])), ("中期趨勢向上", bool(cf.iloc[1])), 
              ("MACD 柱狀體為正", bool(cf.iloc[2])), (f"RSI 介於 {RSI_LOW}~{RSI_HIGH}", bool(cf.iloc[3])), 
              ("量能未萎縮", bool(cf.iloc[4]))]
    passed = sum(ok for _, ok in checks)
    verdict = "偏多（條件全符合）" if passed == 5 else ("偏多" if passed >= 4 else ("中性觀望" if passed >= 3 else "偏空／條件不足"))
    return {
        "close": close, "chg": chg, "rsi": rsi, "passed": passed, "verdict": verdict,
        "checks": checks, "levels": calc_levels(df), "date": f"{df.index[-1]:%Y-%m-%d}"
    }

# ── Streamlit 網頁介面UI ──
st.title("📈 雲端個股分析與操作決策系統")
st.markdown("支援全台股即時分析、分批買進價位、停損參考與技術指標檢視。")

st.sidebar.header("🔍 查詢設定")
input_code = st.sidebar.text_input("輸入台股代號", "2330")
run_btn = st.sidebar.button("開始分析", type="primary")

if run_btn or input_code:
    code = normalize_code(input_code)
    if code:
        with st.spinner(f"正在抓取並分析 {code} 的資料..."):
            try:
                symbol, df, quote = fetch_symbol(code)
                df_ind = add_indicators(df)
                res = analyze(df_ind, quote)
                base = symbol.split(".")[0]
                s_name = POPULAR_STOCK_NAMES.get(base, base)

                # 顯示核心指標
                col1, col2, col3, col4 = st.columns(4)
                col1.metric("股票名稱", f"{base} {s_name}")
                col2.metric("現價", f"{res['close']:.2f}", f"{res['chg']:+.2f}%")
                col3.metric("RSI 指標", f"{res['rsi']:.1f}")
                col4.metric("符合條件", f"{res['passed']} / 5 項")

                st.markdown("---")
                
                # 建議買進與停損
                lv = res["levels"]
                st.subheader("🎯 操作決策與關鍵價位")
                st.info(f"**綜合判讀結果**：{res['verdict']}")
                
                m1, m2, m3 = st.columns(3)
                m1.metric("建議買進價位", f"{lv['buy_price']:.2f}")
                m2.metric("參考停損價", f"{lv['stop']:.2f}", delta_color="inverse")
                if lv["resists"]:
                    m3.metric("上方壓力", f"{lv['resists'][0][1]:.2f}")
                
                # 5項條件明細
                st.markdown("### 📋 5 項技術條件檢核")
                for label, ok in res["checks"]:
                    if ok:
                        st.success(f"✔ {label}")
                    else:
                        st.error(f"✘ {label}")

                # 繪製簡單互動圖表
                st.markdown("### 📊 近期走勢與月均線")
                chart_data = df_ind[["Close", "MA20", "MA60"]].tail(120)
                st.line_chart(chart_data)

            except Exception as e:
                st.error(f"分析發生錯誤：{e}")