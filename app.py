import streamlit as st
import pandas as pd
import yfinance as yf
import math
import http.cookiejar
import urllib.request
import json
import ssl
import re
import time
import os
from datetime import datetime, timedelta, timezone
from matplotlib.figure import Figure
from matplotlib import rcParams, font_manager

# 自動下載並支援中文字型 (避免圖表中文變方塊)
@st.cache_resource
def setup_chinese_font():
    font_path = "NotoSansCJKtc-Regular.otf"
    if not os.path.exists(font_path):
        url = "https://github.com/googlefonts/noto-cjk/raw/main/Sans/OTF/TraditionalChinese/NotoSansCJKtc-Regular.otf"
        try:
            urllib.request.urlretrieve(url, font_path)
        except Exception:
            return
    if os.path.exists(font_path):
        font_manager.fontManager.addfont(font_path)
        prop = font_manager.FontProperties(fname=font_path)
        rcParams["font.sans-serif"] = [prop.get_name(), "DejaVu Sans"]
        rcParams["axes.unicode_minus"] = False

setup_chinese_font()

# 頁面寬螢幕設定
st.set_page_config(
    page_title="個股分析器",
    page_icon="📈",
    layout="wide",
    initial_sidebar_state="expanded"
)

# 注入自訂 CSS：精準放大 5 項技術條件、警示框文字與數字至 26px
st.markdown("""
<style>
    /* 調整上方總覽表格的文字與數字大小為 22px */
    div.stDataFrame th, div.stDataFrame td {
        font-size: 22px !important;
    }
    
    /* 核心修改：精準放大 st.success / st.error 框內的文字與細節說明（包含 span） */
    div.stSuccess *, div.stError *, div.stInfo * {
        font-size: 26px !important;
    }
    
    /* 調整一般報告內的段落與清單文字大小為 24px */
    div.stMarkdown p, div.stMarkdown li {
        font-size: 24px !important;
    }
    
    /* 確保 DataFrame 內部儲存格文字大小 */
    [data-testid="stDataFrame"] div {
        font-size: 22px !important;
    }
</style>
""", unsafe_allow_html=True)

RSI_LOW, RSI_HIGH = 40, 70
VOLUME_RATIO_MIN = 0.8
ATR_STOP_MULT = 2.0
BACKTEST_HORIZON = 20
DEFAULT_WATCHLIST = ["2330", "2317", "2454", "2412", "2881", "0050"]
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
BG_DARK = "#242424"
BG_PANEL = "#2b2b2b"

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

CONDITION_LABELS = [
    "站上月線", "中期趨勢向上", "MACD 柱狀體為正",
    f"RSI 介於 {RSI_LOW}~{RSI_HIGH}", "量能未萎縮",
]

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
    if not prev_close or prev_close <= 0:
        return 0.0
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
        opener.open("https://mis.twse.com.tw/stock/index.jsp", timeout=6).read()
    except Exception:
        pass
    return opener

def _to_float(v):
    try:
        if v is None or v in ("", "-"):
            return None
        return float(v)
    except (TypeError, ValueError):
        return None

def fetch_twse_mis_quote(base: str) -> dict:
    ex_ch = f"tse_{base}.tw%7Cotc_{base}.two"
    url = f"https://mis.twse.com.tw/stock/api/getStockInfo.jsp?ex_ch={ex_ch}&json=1&delay=0&_={int(time.time()*1000)}"
    try:
        opener = get_mis_opener()
        req = urllib.request.Request(url, headers={"Referer": "https://mis.twse.com.tw/stock/fibest.jsp"})
        with opener.open(req, timeout=6) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        for it in data.get("msgArray", []) or []:
            if str(it.get("c", "")).upper() == base:
                prev = _to_float(it.get("y"))
                if not prev:
                    continue
                price = _to_float(it.get("z"))
                traded = price is not None
                if not traded:
                    price = prev
                high = _to_float(it.get("h"))
                low = _to_float(it.get("l"))
                qdate = None
                try:
                    qdate = pd.Timestamp(datetime.strptime(str(it.get("d")), "%Y%m%d"))
                except Exception:
                    pass
                return {
                    "source": "證交所 MIS（官方即時）",
                    "short": "證交所",
                    "traded": traded,
                    "price": price,
                    "prev_close": prev,
                    "open": _to_float(it.get("o")),
                    "high": high if high is not None else (price if traded else None),
                    "low": low if low is not None else (price if traded else None),
                    "volume": _to_float(it.get("v")),
                    "limit_up": _to_float(it.get("u")) or calc_tw_limit_up_price(prev, base),
                    "date": qdate,
                    "time": str(it.get("t", "")),
                }
    except Exception:
        pass
    return {}

def fetch_yahoo_chart_quote(symbol: str) -> dict:
    base = symbol.split(".")[0]
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?range=1d&interval=1m&_={int(time.time()*1000)}"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=6) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        meta = data["chart"]["result"][0]["meta"]
        price = _to_float(meta.get("regularMarketPrice"))
        prev = _to_float(meta.get("chartPreviousClose")) or _to_float(meta.get("previousClose"))
        ts = meta.get("regularMarketTime")
        if not price or not prev or not ts:
            return {}
        local = datetime.fromtimestamp(ts, tz=timezone.utc) + timedelta(hours=8)
        vol = _to_float(meta.get("regularMarketVolume"))
        return {
            "source": "Yahoo chart API（備援，可能延遲）",
            "short": "Yahoo(延遲)",
            "traded": True,
            "price": price,
            "prev_close": prev,
            "open": None,
            "high": _to_float(meta.get("regularMarketDayHigh")),
            "low": _to_float(meta.get("regularMarketDayLow")),
            "volume": (vol / 1000.0) if vol else None,
            "limit_up": calc_tw_limit_up_price(prev, base),
            "date": pd.Timestamp(local.date()),
            "time": f"{local:%H:%M:%S}",
        }
    except Exception:
        return {}

def fetch_official_realtime_quote(base: str, symbol: str) -> dict:
    q = fetch_twse_mis_quote(base)
    if q.get("traded"):
        return q
    yq = fetch_yahoo_chart_quote(symbol)
    if yq:
        return yq
    return q

def quote_badge(q: dict) -> str:
    if not q or not q.get("traded"):
        return "無即時報價"
    short = q.get("short", "")
    t = q.get("time", "")
    return f"{short} {t}".strip()

def merge_quote_into_daily(df: pd.DataFrame, quote: dict) -> pd.DataFrame:
    if not quote or not quote.get("traded") or not quote.get("price"):
        return df
    df = df.copy()
    price = float(quote["price"])
    qdate = quote.get("date")
    last_date = df.index[-1].date()

    if qdate is None or qdate.date() == last_date:
        i = len(df) - 1
        df.iloc[i, df.columns.get_loc("Close")] = price
        if quote.get("high") is not None:
            df.iloc[i, df.columns.get_loc("High")] = max(float(df["High"].iloc[i]), float(quote["high"]), price)
        else:
            df.iloc[i, df.columns.get_loc("High")] = max(float(df["High"].iloc[i]), price)
        if quote.get("low") is not None:
            df.iloc[i, df.columns.get_loc("Low")] = min(float(df["Low"].iloc[i]), float(quote["low"]), price)
        else:
            df.iloc[i, df.columns.get_loc("Low")] = min(float(df["Low"].iloc[i]), price)
        if qdate is not None and quote.get("volume") is not None:
            df.iloc[i, df.columns.get_loc("Volume")] = float(quote["volume"]) * 1000
    elif qdate.date() > last_date:
        ts = pd.Timestamp(qdate.date())
        if df.index.tz is not None:
            ts = ts.tz_localize(df.index.tz)
        row = {c: 0.0 for c in df.columns}
        row["Open"] = quote.get("open") or price
        row["High"] = quote.get("high") or price
        row["Low"] = quote.get("low") or price
        row["Close"] = price
        row["Volume"] = float(quote.get("volume") or 0) * 1000
        new = pd.DataFrame([row], index=pd.DatetimeIndex([ts], name=df.index.name))
        df = pd.concat([df, new])
    return df

@st.cache_data(ttl=86400)
def lookup_stock_name(base: str) -> str:
    if base in POPULAR_STOCK_NAMES:
        return POPULAR_STOCK_NAMES[base]
    try:
        for suffix in (".TW", ".TWO"):
            url = f"https://tw.stock.yahoo.com/quote/{base}{suffix}"
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=3) as resp:
                html = resp.read().decode("utf-8", errors="ignore")
                match = re.search(r"<title>([^<]+)</title>", html)
                if match:
                    title = match.group(1)
                    name_match = re.search(r"^([^(]+)\(", title)
                    if name_match:
                        c_name = name_match.group(1).strip()
                        if c_name and any('\u4e00' <= c <= '\u9fff' for c in c_name):
                            return c_name
    except Exception:
        pass
    return base

def fetch_symbol(code: str):
    base = normalize_code(code)
    for symbol in [base + ".TW", base + ".TWO"]:
        try:
            ticker = yf.Ticker(symbol)
            df = ticker.history(period="5y", timeout=8)
            if df is not None and len(df) >= 120:
                df = df.dropna(subset=["Close", "Open", "High", "Low", "Volume"])
                if len(df) >= 120:
                    quote = fetch_official_realtime_quote(base, symbol)
                    df = merge_quote_into_daily(df, quote)
                    return symbol, df, quote
        except Exception:
            continue
    raise ValueError(f"找不到代號 {base} 的有效歷史資料（需至少 120 筆日K）。")

def fetch_intraday_data(symbol: str, quote: dict = None):
    try:
        ticker = yf.Ticker(symbol)
        df_intra = ticker.history(period="1d", interval="1m", timeout=5)
        if df_intra is None or len(df_intra) == 0:
            df_intra = ticker.history(period="5d", interval="5m", timeout=5)
        if df_intra is not None and len(df_intra) > 0:
            df_intra = df_intra.dropna(subset=["Close", "Volume"]).copy()
            if quote and quote.get("traded") and quote.get("price") and len(df_intra) > 0:
                qdate = quote.get("date")
                if qdate is None or df_intra.index[-1].date() == qdate.date():
                    p = float(quote["price"])
                    i = len(df_intra) - 1
                    df_intra.iloc[i, df_intra.columns.get_loc("Close")] = p
                    df_intra.iloc[i, df_intra.columns.get_loc("High")] = max(float(df_intra["High"].iloc[i]), p)
                    df_intra.iloc[i, df_intra.columns.get_loc("Low")] = min(float(df_intra["Low"].iloc[i]), p)
            return df_intra
    except Exception:
        pass
    return None

def get_fundamentals(symbol: str, close: float):
    try:
        info = yf.Ticker(symbol).info or {}
    except Exception:
        return None
    def num(key):
        v = info.get(key)
        return float(v) if isinstance(v, (int, float)) and not pd.isna(v) else None
    def pct(key):
        v = num(key)
        return v * 100 if v is not None else None
    div_rate = num("trailingAnnualDividendRate") or num("dividendRate")
    data = {
        "本益比 (PE)": num("trailingPE"),
        "預估本益比": num("forwardPE"),
        "股價淨值比 (PB)": num("priceToBook"),
        "現金殖利率 %": (div_rate / close * 100) if div_rate and close else None,
        "ROE %": pct("returnOnEquity"),
        "每股盈餘 EPS": num("trailingEps"),
        "營收成長 %": pct("revenueGrowth"),
        "淨利率 %": pct("profitMargins"),
    }
    return None if all(v is None for v in data.values()) else data

def add_indicators(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    close, high, low = df["Close"], df["High"], df["Low"]
    df["MA5"] = close.rolling(5).mean()
    df["MA20"] = close.rolling(20).mean()
    df["MA60"] = close.rolling(60).mean()
    delta = close.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    avg_gain = gain.ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()
    avg_loss = loss.ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()
    df["RSI"] = 100 - 100 / (1 + avg_gain / avg_loss)
    ema12 = close.ewm(span=12, adjust=False).mean()
    ema26 = close.ewm(span=26, adjust=False).mean()
    df["MACD"] = ema12 - ema26
    df["SIGNAL"] = df["MACD"].ewm(span=9, adjust=False).mean()
    df["HIST"] = df["MACD"] - df["SIGNAL"]
    low9 = low.rolling(9).min()
    high9 = high.rolling(9).max()
    rsv = (close - low9) / (high9 - low9) * 100
    df["K"] = rsv.ewm(alpha=1 / 3, adjust=False).mean()
    df["D"] = df["K"].ewm(alpha=1 / 3, adjust=False).mean()
    std20 = close.rolling(20).std()
    df["BB_UP"] = df["MA20"] + 2 * std20
    df["BB_LOW"] = df["MA20"] - 2 * std20
    prev_close = close.shift(1)
    tr = pd.concat([high - low, (high - prev_close).abs(), (low - prev_close).abs()], axis=1).max(axis=1)
    df["ATR"] = tr.ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()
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

def dedupe_levels(levels):
    seen, out = set(), []
    for name, price in levels:
        if pd.isna(price):
            continue
        key = round(float(price), 1)
        if key not in seen:
            seen.add(key)
            out.append((name, float(price)))
    return out

def calc_levels(df: pd.DataFrame) -> dict:
    last = df.iloc[-1]
    close = float(last["Close"])
    ma20 = float(last["MA20"]) if pd.notna(last["MA20"]) else close
    ma60 = float(last["MA60"]) if pd.notna(last["MA60"]) else close
    bb_low = float(last["BB_LOW"]) if pd.notna(last["BB_LOW"]) else close * 0.95
    bb_up = float(last["BB_UP"]) if pd.notna(last["BB_UP"]) else close * 1.05
    
    sup_candidates = [
        ("月線 MA20", ma20), ("季線 MA60", ma60),
        ("近 20 日低點", float(df["Low"].tail(20).min())), ("近 60 日低點", float(df["Low"].tail(60).min())),
        ("布林下軌", bb_low),
    ]
    res_candidates = [
        ("近 20 日高點", float(df["High"].tail(20).max())), ("近 60 日高點", float(df["High"].tail(60).max())),
        ("近一年高點", float(df["High"].tail(252).max())), ("布林上軌", bb_up),
    ]
    supports = dedupe_levels(sorted([(n, float(v)) for n, v in sup_candidates if pd.notna(v) and v < close], key=lambda x: -x[1]))[:3]
    resists = dedupe_levels(sorted([(n, float(v)) for n, v in res_candidates if pd.notna(v) and v > close], key=lambda x: x[1]))[:3]
    
    atr = float(last["ATR"]) if pd.notna(last["ATR"]) else close * 0.02
    stop = close - ATR_STOP_MULT * atr
    buy_price_val = supports[0][1] * 1.01 if supports else close * 0.97
    return {"supports": supports, "resists": resists, "atr": atr, "stop": stop, "buy_price": buy_price_val}

def evaluate_four_dimensions(rec: dict, fund: dict):
    passed = rec["passed"]
    vol_ratio = rec["aux"]["vol_ratio"]
    tech_score = int((passed / 5.0) * 100)
    chip_score = 85 if 0.9 <= vol_ratio <= 2.0 else (75 if vol_ratio > 2.0 else 50)
    
    fund_score = 70
    roe = fund.get("ROE %") if fund else None
    rev_growth = fund.get("營收成長 %") if fund else None
    if roe is not None:
        if roe > 15: fund_score += 15
        elif roe < 5: fund_score -= 15
    if rev_growth is not None:
        if rev_growth > 10: fund_score += 15
        elif rev_growth < 0: fund_score -= 15
    fund_score = max(30, min(100, fund_score)) if fund else 60
    
    val_score = 70
    pe = fund.get("本益比 (PE)") if fund else None
    yield_pct = fund.get("現金殖利率 %") if fund else None
    if pe is not None:
        if 10 <= pe <= 20: val_score += 15
        elif pe > 30: val_score -= 20
    if yield_pct is not None and yield_pct > 5:
        val_score += 15
    val_score = max(30, min(100, val_score)) if fund else 60
    
    return {"tech": tech_score, "chip": chip_score, "fund": fund_score, "val": val_score}

def backtest(df: pd.DataFrame, horizon: int = BACKTEST_HORIZON) -> dict:
    df_bt = df.tail(756).copy()
    cf = condition_frame(df_bt)
    valid = df_bt[["MA60", "VOL20", "RSI", "HIST"]].notna().all(axis=1)
    score = cf.sum(axis=1)
    close_prices = df_bt["Close"]
    
    def calc_group_stats(mask):
        indices = df_bt.index[valid & mask]
        if len(indices) == 0:
            return 0, 0.0, 0.0, 0.0, 0.0
        returns, mdds = [], []
        for idx in indices:
            loc = df_bt.index.get_loc(idx)
            if loc + horizon < len(df_bt):
                entry = close_prices.iloc[loc]
                future_slice = close_prices.iloc[loc : loc + horizon + 1]
                ret = (future_slice.iloc[-1] / entry - 1) * 100
                mdd = ((future_slice / future_slice.cummax()) - 1).min() * 100
                returns.append(ret)
                mdds.append(mdd)
        if not returns:
            return 0, 0.0, 0.0, 0.0, 0.0
        r_s, m_s = pd.Series(returns), pd.Series(mdds)
        return len(returns), float((r_s > 0).mean() * 100), float(r_s.mean()), float(r_s.median()), float(m_s.mean())

    groups = [
        ("符合 5 項", score == 5),
        ("符合 4 項", score == 4),
        ("符合 3 項", score == 3),
        ("符合 0~2 項", score <= 2),
        ("所有交易日", pd.Series(True, index=df_bt.index)),
    ]
    rows = []
    for name, mask in groups:
        n, win, avg, med, mdd = calc_group_stats(mask)
        rows.append({
            "條件組別": name, "次數": n, "勝率": f"{win:.0f}%",
            "平均": f"{avg:+.1f}%", "中位數": f"{med:+.1f}%", "最大虧損": f"{mdd:.1f}%"
        })
    span_str = f"{df_bt.index[0]:%Y-%m-%d} ~ {df_bt.index[-1]:%Y-%m-%d}" if len(df_bt) > 0 else ""
    return {"rows": pd.DataFrame(rows), "span": span_str}

def analyze(df: pd.DataFrame, quote: dict = None) -> dict:
    last = df.iloc[-1]
    close = float(last["Close"])
    if quote and quote.get("traded") and quote.get("prev_close"):
        prev_close = float(quote["prev_close"])
    else:
        prev_close = float(df["Close"].iloc[-2]) if len(df) > 1 else close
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
    checks = [(CONDITION_LABELS[i], bool(cf.iloc[i]), details[i]) for i in range(5)]
    passed = sum(ok for _, ok, _ in checks)
    verdict = "偏多（條件全符合）" if passed == 5 else ("偏多" if passed >= 4 else ("中性觀望" if passed >= 3 else "偏空／條件不足"))
    
    return {
        "close": close, "chg": chg, "day_high": float(last["High"]), "day_low": float(last["Low"]),
        "rsi": rsi, "passed": passed, "verdict": verdict, "checks": checks,
        "levels": calc_levels(df), "aux": {"vol_ratio": vol_ratio, "ma20": ma20},
        "backtest": backtest(df), "date": f"{df.index[-1]:%Y-%m-%d}", "prev_close": prev_close
    }

def build_intraday_figure(rec: dict) -> Figure:
    quote = rec.get("quote") or {}
    base = rec["code"]
    s_name = rec["name"]

    d = rec.get("intra_df")
    is_intraday = d is not None and len(d) > 0
    if not is_intraday:
        d = rec["df"].tail(30)

    n = len(d)
    xs = list(range(n))
    close_prices = d["Close"].values
    volumes = d["Volume"].values if "Volume" in d.columns else [100] * n

    current_price = float(rec["close"])
    
    min_price = float(d["Low"].min()) if "Low" in d.columns else float(close_prices.min())
    max_price = float(d["High"].max()) if "High" in d.columns else float(close_prices.max())

    prev_close = float(rec.get("prev_close") or close_prices[0])
    exact_limit_up = quote.get("limit_up") or calc_tw_limit_up_price(prev_close, base)
    is_limit_up = bool(exact_limit_up and exact_limit_up > 0 and round(current_price, 2) >= round(exact_limit_up, 2))

    fig = Figure(figsize=(6.8, 4.6), dpi=120, facecolor=BG_PANEL)
    gs = fig.add_gridspec(2, 1, height_ratios=[4, 1], hspace=0.06)
    ax1 = fig.add_subplot(gs[0])
    ax2 = fig.add_subplot(gs[1], sharex=ax1)

    for ax in (ax1, ax2):
        ax.set_facecolor(BG_DARK)
        ax.tick_params(colors="#aaaaaa", labelsize=8)
        for spine in ax.spines.values():
            spine.set_color("#444444")
        ax.grid(color="#3a3a3a", linewidth=0.5)

    title_tag = " [漲停]" if is_limit_up else ""
    ax1.set_title(
        f"{base} {s_name}   現價: {current_price:.2f}{title_tag}",
        color="#ff5555" if is_limit_up else "#ffffff",
        fontsize=11, loc="left", fontweight="bold"
    )
    ax1.plot(xs, close_prices, color="#ff5555" if is_limit_up else "#38bdf8", linewidth=1.4, label="成交價")
    ax1.tick_params(labelbottom=False)

    p_min = min(float(close_prices.min()), min_price, current_price)
    p_max = max(float(close_prices.max()), max_price, current_price)
    margin = max((p_max - p_min) * 0.15, 0.5)
    ax1.set_ylim(p_min - margin, p_max + margin)

    ax1.axhline(current_price, color="#ff5555" if is_limit_up else "#38bdf8", linestyle=":", linewidth=1, alpha=0.8)
    ax1.axhline(min_price, color="#f87171", linestyle=":", linewidth=1, alpha=0.8)
    ax1.axhline(max_price, color="#fbbf24", linestyle=":", linewidth=1, alpha=0.8)

    if is_limit_up:
        current_label_text = f"漲停 {current_price:.2f}"
        current_box_color = "#cc0000"
        current_line_color = "#ff3333"
    else:
        current_label_text = f"現價 {current_price:.2f}"
        current_box_color = "#2a2a2a"
        current_line_color = "#38bdf8"

    ax1.annotate(
        current_label_text,
        xy=(n - 1, close_prices[-1]), xycoords=('data', 'data'),
        xytext=(1.02, 0.72), textcoords='axes fraction',
        color="#ffffff" if is_limit_up else "#38bdf8", fontsize=9.5, fontweight="bold",
        bbox=dict(boxstyle="round,pad=0.35", fc=current_box_color, ec=current_line_color, alpha=0.95),
        arrowprops=dict(arrowstyle="-", color=current_line_color, lw=1.2, shrinkA=0, shrinkB=4)
    )

    ax1.annotate(
        f"最低 {min_price:.2f}",
        xy=(n - 1, min_price), xycoords=('data', 'data'),
        xytext=(1.02, 0.25), textcoords='axes fraction',
        color="#f87171", fontsize=9.5, fontweight="bold",
        bbox=dict(boxstyle="round,pad=0.35", fc="#2a2a2a", ec="#f87171", alpha=0.95),
        arrowprops=dict(arrowstyle="-", color="#f87171", lw=1, shrinkA=0, shrinkB=4)
    )

    ax1.annotate(
        f"最高 {max_price:.2f}",
        xy=(n - 1, max_price), xycoords=('data', 'data'),
        xytext=(1.02, 0.94), textcoords='axes fraction',
        color="#fbbf24", fontsize=9.5, fontweight="bold",
        bbox=dict(boxstyle="round,pad=0.35", fc="#2a2a2a", ec="#fbbf24", alpha=0.95),
        arrowprops=dict(arrowstyle="-", color="#fbbf24", lw=1, shrinkA=0, shrinkB=4)
    )

    if len(close_prices) > 1:
        up_down = [close_prices[i] >= (close_prices[i-1] if i > 0 else close_prices[0]) for i in range(n)]
    else:
        up_down = [True] * n
    colors = ["#f87171" if is_up else "#4ade80" for is_up in up_down]

    ax2.bar(xs, volumes, color=colors, width=0.8)
    ax2.set_ylabel("Vol", color="#aaaaaa", fontsize=8)
    ax2.tick_params(labelleft=False)

    if hasattr(d.index, "strftime"):
        ticks = sorted({0, n // 4, n // 2, (3 * n) // 4, n - 1})
        fmt = "%H:%M" if is_intraday else "%m/%d"
        ax2.set_xticks(ticks)
        ax2.set_xticklabels([d.index[i].strftime(fmt) for i in ticks])

    fig.subplots_adjust(left=0.09, right=0.76, top=0.90, bottom=0.12)
    return fig

# ── Session 狀態初始化 ──
if "watchlist" not in st.session_state:
    st.session_state.watchlist = list(DEFAULT_WATCHLIST)
if "records" not in st.session_state:
    st.session_state.records = {}
if "selected_stock" not in st.session_state:
    st.session_state.selected_stock = DEFAULT_WATCHLIST[0]

# ── 側邊欄 (左側控制區) ──
st.sidebar.title("📈 個股分析器")
st.sidebar.caption("自訂清單 · 四大維度 · 自動刷新")

new_code = st.sidebar.text_input("輸入代號，例如 2330", placeholder="支援多檔以空白分隔")
if st.sidebar.button("加入", use_container_width=True):
    added = [normalize_code(t) for t in new_code.replace(",", " ").replace("，", " ").split() if normalize_code(t)]
    for sym in added:
        if sym not in st.session_state.watchlist:
            st.session_state.watchlist.append(sym)
    st.rerun()

st.sidebar.markdown("---")
st.sidebar.subheader("觀察清單")

for code in list(st.session_state.watchlist):
    name = lookup_stock_name(code)
    col_a, col_b = st.sidebar.columns([4, 1])
    if col_a.button(f"{code} {name}", key=f"sel_{code}", use_container_width=True):
        st.session_state.selected_stock = code
    if col_b.button("✕", key=f"del_{code}"):
        st.session_state.watchlist.remove(code)
        if code in st.session_state.records:
            del st.session_state.records[code]
        st.rerun()

st.sidebar.markdown("---")
btn_run = st.sidebar.button("▶  開始分析", type="primary", use_container_width=True)

# 匯出 CSV 按鈕
if st.session_state.records:
    csv_rows = []
    for code, r in st.session_state.records.items():
        lv = r["levels"]
        scores = r["scores"]
        csv_rows.append({
            "名稱": f"{code} {r['name']}", "資料日期": r["date"],
            "現價": round(r["close"], 2), "漲跌幅%": round(r["chg"], 2), "建議買進價": round(lv["buy_price"], 2),
            "基本面評分": scores["fund"], "估值面評分": scores["val"],
            "籌碼面評分": scores["chip"], "技術面評分": scores["tech"],
            "符合條件數": f"{r['passed']}/5", "規則判讀": r["verdict"],
            "停損參考": round(lv["stop"], 2),
            "最近支撐": round(lv["supports"][0][1], 2) if lv["supports"] else "",
            "最近壓力": round(lv["resists"][0][1], 2) if lv["resists"] else "",
        })
    csv_bytes = pd.DataFrame(csv_rows).to_csv(index=False, encoding="utf-8-sig").encode("utf-8-sig")
    st.sidebar.download_button(
        label="匯出 CSV",
        data=csv_bytes,
        file_name=f"個股分析_{datetime.now():%Y%m%d}.csv",
        mime="text/csv",
        use_container_width=True
    )

# ── 主畫面佈局 ──
if btn_run:
    if not st.session_state.watchlist:
        st.warning("請先加入至少一檔股票代號。")
    else:
        progress_bar = st.progress(0)
        status_text = st.empty()
        new_records = {}
        errors = []
        total = len(st.session_state.watchlist)
        
        for i, code in enumerate(st.session_state.watchlist, 1):
            status_text.text(f"正在分析 {code}（{i}/{total}）...")
            try:
                symbol, df, quote = fetch_symbol(code)
                df_ind = add_indicators(df)
                res = analyze(df_ind, quote)
                fund = get_fundamentals(symbol, res["close"])
                scores = evaluate_four_dimensions(res, fund)
                intra_df = fetch_intraday_data(symbol, quote)
                s_name = lookup_stock_name(code)
                
                new_records[code] = {
                    "code": code, "symbol": symbol, "name": s_name,
                    "df": df_ind, "intra_df": intra_df, "quote": quote,
                    "fundamentals": fund, "scores": scores, **res
                }
            except Exception as e:
                errors.append(f"・{code}：{e}")
            progress_bar.progress(i / total)
            
        st.session_state.records = new_records
        if new_records and st.session_state.selected_stock not in new_records:
            st.session_state.selected_stock = list(new_records.keys())[0]
        status_text.text(f"完成：{len(new_records)}/{total} 檔成功 ({datetime.now():%Y-%m-%d %H:%M:%S})")
        if errors:
            st.warning("部分股票分析失敗：\n" + "\n".join(errors))

# 1. 上方總覽表格
if st.session_state.records:
    sorted_recs = sorted(st.session_state.records.values(), key=lambda r: (-r["passed"], r["code"]))
    table_data = []
    for r in sorted_recs:
        table_data.append({
            "名稱": f"{r['code']} {r['name']}",
            "現價 (成交價)": f"{r['close']:.2f}",
            "漲跌幅": f"{r['chg']:+.2f}%",
            "RSI": f"{r['rsi']:.1f}",
            "最高價": f"{r['day_high']:.2f}",
            "最低價": f"{r['day_low']:.2f}",
            "建議買進價": f"{r['levels']['buy_price']:.2f}",
            "停損參考": f"{r['levels']['stop']:.2f}",
            "報價來源 / 時間": quote_badge(r.get("quote")),
        })
    st.dataframe(pd.DataFrame(table_data), use_container_width=True, hide_index=True)
else:
    st.info("按下左側「▶ 開始分析」即可載入清單數據與技術分析報告。")

st.markdown("---")

# 2. 下方左右分割：詳細報告 / 歷史回測 vs 走勢圖標註版
col_left, col_right = st.columns([1.05, 1])

with col_left:
    options = list(st.session_state.records.keys()) if st.session_state.records else st.session_state.watchlist
    if options:
        default_idx = options.index(st.session_state.selected_stock) if st.session_state.selected_stock in options else 0
        sel_code = st.selectbox("選擇檢視個股", options, index=default_idx, format_func=lambda c: f"{c} {lookup_stock_name(c)}")
        st.session_state.selected_stock = sel_code

    if st.session_state.selected_stock in st.session_state.records:
        rec = st.session_state.records[st.session_state.selected_stock]
        tab_report, tab_bt = st.tabs(["詳細報告", "歷史回測"])
        
        with tab_report:
            close, lv, scores = rec["close"], rec["levels"], rec["scores"]
            st.markdown(f"#### {rec['symbol']}  {rec['name']}")
            q = rec.get("quote") or {}
            src_info = f"{q.get('source', '')} {q.get('time', '')}" if q.get("traded") else "目前無最新成交（可能尚未開盤），顯示最近一個交易日收盤"
            st.caption(f"資料日期 {rec['date']} 現價 {close:.2f}（{rec['chg']:+.2f}%） | 報價來源：{src_info}")
            st.markdown(f"**規則判讀**：`{rec['verdict']}` 符合 **{rec['passed']} / 5** 項")
            
            st.markdown("##### 【💡 綜合總結與未來走勢評估】")
            avg_score = (scores["fund"] + scores["val"] + scores["chip"] + scores["tech"]) / 4
            if avg_score >= 75 and rec["passed"] >= 4:
                st.success("・綜合展望：【極佳・多方共振】四大維度表現穩健，技術面與資金動能強勁，未來有機會延續多頭走勢，適合逢回慢慢買進或沿月線續抱。\n\n**操作總結：【建議續抱 / 逢回分批買進】**")
            elif avg_score >= 60 and rec["passed"] >= 3:
                st.info("・綜合展望：【中性・震盪整理】多空力道拉鋸，基本面與技術面表現平穩，建議採取觀望或區間操作，守好停損價。\n\n**操作總結：【建議續抱 / 中性觀望】**")
            else:
                st.error("・綜合展望：【保守・短線轉弱】技術面條件不足或估值/基本面偏弱，短線下檔風險較高，不宜過度追價。\n\n**操作總結：【建議保守、逢高減碼或售出】**")
                
            supports, resists = lv["supports"], lv["resists"]
            if supports:
                st.markdown(f"**🎯 建議買進區間**：`{supports[0][1]*0.98:.2f} ~ {supports[0][1]*1.02:.2f}` （參考依據：以最近支撐「{supports[0][0]}」附近分批承接為佳）")
            else:
                st.markdown(f"**🎯 建議買進區間**：`{close*0.95:.2f} ~ {close*0.98:.2f}` （參考依據：分批拉回承接）")

            st.markdown("##### 【四大維度評分細節】")
            c1, c2 = st.columns(2)
            c1.write(f"・基本面（公司體質）：**{scores['fund']}/100**")
            c1.write(f"・估值面（價格合理）：**{scores['val']}/100**")
            c2.write(f"・籌碼面（資金動向）：**{scores['chip']}/100**")
            c2.write(f"・技術面（進出時機）：**{scores['tech']}/100**")

            st.markdown("##### 【5 項技術條件】")
            for label, ok, detail in rec["checks"]:
                if ok:
                    st.success(f"✔ **{label}** — `{detail}`")
                else:
                    st.error(f"✘ **{label}** — `{detail}`")

            st.markdown("##### 【關鍵價位與風險】")
            if resists:
                for name, price in reversed(resists):
                    st.write(f"🔺 壓力 `{price:.2f}` {name}（`{(price / close - 1) * 100:+.1f}%`）")
            else:
                st.caption("壓力：近一年高點附近，上方無明確壓力參考")
            st.markdown(f"🔵 **現價 `{close:.2f}`**")
            if supports:
                for name, price in supports:
                    st.write(f"🔻 支撐 `{price:.2f}` {name}（`{(price / close - 1) * 100:+.1f}%`）")
            else:
                st.caption("支撐：下方無明確支撐參考")
            st.error(f"🛑 停損參考 `{lv['stop']:.2f}`（現價 − {ATR_STOP_MULT:g}×ATR，`{(lv['stop'] / close - 1) * 100:+.1f}%`）")

        with tab_bt:
            bt = rec["backtest"]
            st.caption(f"歷史回測：{rec['code']} {rec['name']}（區間: {bt['span']}，持有 {BACKTEST_HORIZON} 交易日）")
            st.dataframe(bt["rows"], use_container_width=True, hide_index=True)
    else:
        st.info("分析完成後，請在此檢視詳細報告與歷史回測。")

with col_right:
    if st.session_state.selected_stock in st.session_state.records:
        rec = st.session_state.records[st.session_state.selected_stock]
        fig = build_intraday_figure(rec)
        st.pyplot(fig, use_container_width=True)
    else:
        st.subheader("📈 分時與技術走勢圖")
        st.info("尚未載入圖表資料。")