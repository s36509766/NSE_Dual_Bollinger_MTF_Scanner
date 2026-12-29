#!/usr/bin/env python3
"""
NSE Multi-Timeframe Dual Bollinger Band Scanner
Free data: official NSE CM security master + Yahoo Finance via yfinance.
Signals use completed candles only. Timezone: Asia/Kolkata.
"""
from __future__ import annotations

import os, re, io, json, time, math, logging, warnings
from datetime import datetime, timedelta, time as dtime
from zoneinfo import ZoneInfo
from concurrent.futures import ThreadPoolExecutor, as_completed

import numpy as np
import pandas as pd
import requests
import yfinance as yf

warnings.filterwarnings("ignore")
IST = ZoneInfo("Asia/Kolkata")
NOW = datetime.now(IST)
DATE_STR = NOW.strftime("%d-%m-%Y")
API_URL = os.environ["APPS_SCRIPT_WEB_APP_URL"]
API_TOKEN = os.environ["API_TOKEN"]
WORKERS = max(1, min(8, int(os.getenv("SCAN_WORKERS", "5"))))
KEYWORDS = re.compile(r"BEES|ETF|GOLD|LIQUID|CASE|SILVER|LIQ", re.I)
NSE_MASTER = "https://nsearchives.nseindia.com/content/cm/{name}"
HEADERS = {"User-Agent": "Mozilla/5.0", "Accept": "*/*", "Connection": "keep-alive"}
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

TABS = [
    "Dashboard", "Monthly Setup", "Weekly Setup", "Daily Setup",
    "Multi-Timeframe Setup", "Weekly Reversal", "Daily Reversal",
    "Hourly Reversal", "Breakout Watchlist", "Confirmed Breakout", "Errors"
]
COLS = ["Date","Symbol","CMP","Signal","Strategy","Monthly Status","Weekly Status",
        "Daily Status","Hourly Status","RSI Daily","RSI Hourly","BB Position",
        "Double Bottom","Candle Pattern","Trendline Status","Volume vs Avg %",
        "Breakout Price","TradingView","Notes"]

def fetch_nse_universe():
    """Fetch the latest available official NSE CM security master."""
    session = requests.Session()
    session.headers.update(HEADERS)
    today = NOW.date()
    last_error = None
    for offset in range(0, 12):
        d = today - timedelta(days=offset)
        if d.weekday() >= 5:
            continue
        fname = f"NSE_CM_security_{d.strftime('%d%m%Y')}.csv.gz"
        url = NSE_MASTER.format(name=fname)
        try:
            r = session.get(url, timeout=25)
            if r.status_code != 200 or len(r.content) < 1000:
                continue
            df = pd.read_csv(io.BytesIO(r.content), compression="gzip")
            cols = {str(c).strip().upper(): c for c in df.columns}
            symcol = next((cols[k] for k in ("SYMBOL","TCKRSYMB","TICKER") if k in cols), None)
            seriescol = next((cols[k] for k in ("SERIES","SCTYSRS","SECURITY SERIES") if k in cols), None)
            if not symcol or not seriescol:
                # NSE security master normally exposes SYMBOL and SERIES.
                raise ValueError(f"Unexpected NSE master columns: {list(df.columns)[:15]}")
            df[symcol] = df[symcol].astype(str).str.strip().str.upper()
            df[seriescol] = df[seriescol].astype(str).str.strip().str.upper()
            # Strict EQ series only; no BE or other series.
            df = df[df[seriescol] == "EQ"]
            df = df[~df[symcol].str.contains(KEYWORDS, na=False)]
            df = df[~df[symcol].str.endswith("-RE", na=False)]
            symbols = sorted(set(df[symcol].dropna()))
            if symbols:
                logging.info("NSE master %s; eligible EQ symbols: %d", d, len(symbols))
                return symbols
        except Exception as e:
            last_error = str(e)
            logging.warning("Master attempt %s failed: %s", d, e)
    raise RuntimeError(f"Could not fetch official NSE EQ security master. Last error: {last_error}")

def _flatten_yf(df):
    if df is None or df.empty:
        return pd.DataFrame()
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    df.columns = [str(c).strip().title() for c in df.columns]
    needed = ["Open","High","Low","Close","Volume"]
    if not set(needed).issubset(df.columns):
        return pd.DataFrame()
    df = df[needed].copy()
    df = df[~df.index.duplicated(keep="last")].sort_index()
    idx = pd.to_datetime(df.index)
    if idx.tz is None:
        idx = idx.tz_localize("UTC")
    df.index = idx.tz_convert(IST)
    df = df.apply(pd.to_numeric, errors="coerce").dropna(subset=["Open","High","Low","Close"])
    return df

def remove_incomplete_daily(df):
    if df.empty:
        return df
    # Yahoo daily bars are date-stamped at session start. Retain only dates
    # strictly before today's local date; after-close same-day bars may be delayed.
    return df[df.index.date < NOW.date()]

def remove_incomplete_hourly(df):
    if df.empty:
        return df
    # Exclude current trading day's bars: scanner runs after close, but Yahoo
    # can publish a partial final bar. Use only bars from prior sessions.
    return df[df.index.date < NOW.date()]

def resample_ohlcv(df, rule):
    if df.empty:
        return pd.DataFrame()
    agg = {"Open":"first","High":"max","Low":"min","Close":"last","Volume":"sum"}
    out = df.resample(rule, label="right", closed="right").agg(agg).dropna(subset=["Close"])
    # Resampling completed daily candles: discard the current unfinished period.
    if rule == "W-FRI":
        current_period_end = pd.Timestamp(NOW.date(), tz=IST)
        # The current week is incomplete until Friday's session has closed.
        if NOW.weekday() < 4 or (NOW.weekday() == 4 and NOW.time() < dtime(16, 0)):
            out = out[out.index < current_period_end]
        else:
            out = out[out.index <= current_period_end + pd.Timedelta(days=3)]
    elif rule == "ME":
        current_month = NOW.strftime("%Y-%m")
        out = out[out.index.strftime("%Y-%m") != current_month]
    return out

def indicators(df):
    if df.empty or len(df) < 25:
        return None
    x = df.copy()
    close = x["Close"]
    mid = close.rolling(20).mean()
    sd = close.rolling(20).std(ddof=0)
    x["BB_MID"] = mid
    x["BB_UPPER"] = mid + 2 * sd
    x["BB_LOWER"] = mid - 2 * sd
    delta = close.diff()
    gain = delta.clip(lower=0).ewm(alpha=1/14, adjust=False).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1/14, adjust=False).mean()
    rs = gain / loss.replace(0, np.nan)
    x["RSI"] = 100 - (100 / (1 + rs))
    x["VOL_AVG20"] = x["Volume"].rolling(20).mean()
    return x.dropna(subset=["BB_MID","BB_UPPER","BB_LOWER"])

def near(value, level, pct=0.025):
    return bool(pd.notna(value) and pd.notna(level) and level != 0 and abs(value-level)/abs(level) <= pct)

def candle_pattern(df):
    if len(df) < 3:
        return ""
    a, b, c = df.iloc[-3], df.iloc[-2], df.iloc[-1]
    # Outside candle followed by inside candle; current candle is inside prior range.
    outside = b["High"] > a["High"] and b["Low"] < a["Low"]
    inside = c["High"] <= b["High"] and c["Low"] >= b["Low"]
    if outside and inside and c["Close"] > c["Open"]:
        return "OUTSIDE-INSIDE BULLISH"
    # Bullish engulfing.
    if (b["Close"] < b["Open"] and c["Close"] > c["Open"] and
        c["Open"] <= b["Close"] and c["Close"] >= b["Open"]):
        return "BULLISH ENGULFING"
    if c["Close"] > c["Open"] and c["Close"] > b["High"]:
        return "BULLISH RANGE BREAK"
    return ""

def double_bottom(df):
    """Mechanical approximate double-bottom: two local lows 5-40 bars apart."""
    if len(df) < 45:
        return False, np.nan
    lows = df["Low"].tail(50).to_numpy(dtype=float)
    pivots = []
    for i in range(2, len(lows)-2):
        if lows[i] <= min(lows[i-2:i]) and lows[i] <= min(lows[i+1:i+3]):
            pivots.append(i)
    if len(pivots) < 2:
        return False, np.nan
    p2 = pivots[-1]
    for p1 in reversed(pivots[:-1]):
        gap = p2-p1
        if 5 <= gap <= 40:
            l1, l2 = lows[p1], lows[p2]
            if abs(l1-l2)/max(l1,l2) <= 0.03:
                neckline = float(df["High"].tail(50).to_numpy()[p1:p2+1].max())
                return True, neckline
    return False, np.nan

def trendline_breakout(df):
    """Break above a descending resistance line built from recent pivot highs."""
    if len(df) < 35:
        return False, np.nan
    h = df["High"].tail(80).to_numpy(dtype=float)
    piv = []
    for i in range(2, len(h)-2):
        if h[i] >= max(h[i-2:i]) and h[i] > max(h[i+1:i+3]):
            piv.append(i)
    if len(piv) < 2:
        return False, np.nan
    i1, i2 = piv[-2], piv[-1]
    if h[i2] >= h[i1] or i2 == i1:
        return False, np.nan
    slope = (h[i2]-h[i1])/(i2-i1)
    projected = h[i2] + slope*((len(h)-1)-i2)
    last = float(df["Close"].iloc[-1])
    prev = float(df["Close"].iloc[-2])
    return bool(last > projected and prev <= projected), float(projected)

def status_for_tf(df, timeframe):
    x = indicators(df)
    if x is None or len(x) < 2:
        return "INSUFFICIENT DATA", False, False, np.nan
    c = x.iloc[-1]
    prev = x.iloc[-2]
    close, low = float(c["Close"]), float(c["Low"])
    mid, lower, upper = float(c["BB_MID"]), float(c["BB_LOWER"]), float(c["BB_UPPER"])
    # HTF trend / support: price above or reclaiming 20-period middle band,
    # or a recent upper-band trend pullback holding the middle band.
    support = (close >= mid * 0.985 and low <= mid * 1.025)
    trend = close >= mid and mid >= float(prev["BB_MID"]) * 0.995
    # LTF reversal: tested lower band and closed back above it.
    lower_reclaim = low <= lower * 1.02 and close > lower
    return ("MIDDLE BAND SUPPORT" if support else ("ABOVE MIDDLE BAND" if trend else "NO SUPPORT"),
            support or trend, lower_reclaim, float(c["RSI"]))

def volume_pct(df):
    x = indicators(df)
    if x is None:
        return np.nan
    avg = x.iloc[-1]["VOL_AVG20"]
    if not avg or pd.isna(avg):
        return np.nan
    return round((float(x.iloc[-1]["Volume"])/float(avg)-1)*100, 2)

def analyse(symbol):
    err = []
    try:
        ticker = f"{symbol}.NS"
        daily_raw = yf.download(ticker, period="10y", interval="1d", auto_adjust=False,
                                progress=False, threads=False, timeout=20)
        daily = remove_incomplete_daily(_flatten_yf(daily_raw))
        if len(daily) < 80:
            return {"error": f"{symbol}: insufficient daily history ({len(daily)} bars)"}
        weekly = resample_ohlcv(daily, "W-FRI")
        monthly = resample_ohlcv(daily, "ME")
        # Yahoo intraday history is limited; hourly confirmation is a recent-window filter.
        hourly_raw = yf.download(ticker, period="60d", interval="1h", auto_adjust=False,
                                 progress=False, threads=False, timeout=20)
        hourly = remove_incomplete_hourly(_flatten_yf(hourly_raw))

        mstat, mok, _, mrsi = status_for_tf(monthly, "Monthly")
        wstat, wok, wlower, wrsi = status_for_tf(weekly, "Weekly")
        dstat, dok, dlower, drsi = status_for_tf(daily, "Daily")
        hstat, hok, hlower, hrsi = status_for_tf(hourly, "Hourly") if len(hourly) >= 35 else ("INSUFFICIENT HOURLY DATA", False, False, np.nan)

        dind = indicators(daily)
        last = dind.iloc[-1]
        cmpv = float(last["Close"])
        pattern = candle_pattern(daily)
        db, neckline = double_bottom(daily)
        tl, tlprice = trendline_breakout(daily)
        vol = volume_pct(daily)
        rsi40 = pd.notna(drsi) and 38 <= drsi <= 48
        hourly_reversal = hlower and pd.notna(hrsi) and hrsi >= 35 and cmpv >= float(daily["Close"].iloc[-2])
        daily_reversal = dlower and (rsi40 or (pd.notna(drsi) and drsi > 40)) and bool(pattern or db)
        weekly_reversal = wlower and (pd.notna(wrsi) and wrsi >= 35)
        # Monthly/weekly/daily aligned setup; all are separate states, not a guaranteed trade.
        mtf_setup = mok and wok and dok
        setup = mok or wok or dok
        breakout_watch = db or tl or (pattern and dlower)
        volume_confirm = pd.notna(vol) and vol >= 20
        breakout_confirmed = tl and cmpv > (tlprice or 0) and volume_confirm and (pd.notna(drsi) and drsi > 50)
        signal = "NO SIGNAL"
        if breakout_confirmed:
            signal = "CONFIRMED BREAKOUT"
        elif breakout_watch:
            signal = "BREAKOUT WATCH"
        elif hourly_reversal:
            signal = "HOURLY REVERSAL CONFIRMATION"
        elif daily_reversal:
            signal = "DAILY REVERSAL CONFIRMATION"
        elif weekly_reversal:
            signal = "WEEKLY REVERSAL WATCH"
        elif mtf_setup:
            signal = "MULTI-TIMEFRAME SETUP"
        elif setup:
            signal = "EARLY SETUP"

        tv = f'=HYPERLINK("https://in.tradingview.com/chart/?symbol=NSE%3A{symbol}","CHART")'
        row = {"Date":DATE_STR,"Symbol":symbol,"CMP":round(cmpv,2),"Signal":signal,
               "Strategy":"DUAL BOLLINGER MTF","Monthly Status":mstat,"Weekly Status":wstat,
               "Daily Status":dstat,"Hourly Status":hstat,"RSI Daily":round(float(drsi),2) if pd.notna(drsi) else "",
               "RSI Hourly":round(float(hrsi),2) if pd.notna(hrsi) else "",
               "BB Position":"LOWER BAND RECLAIM" if dlower else ("MIDDLE BAND SUPPORT" if dok else "OTHER"),
               "Double Bottom":"YES" if db else "NO","Candle Pattern":pattern or "NONE",
               "Trendline Status":"BREAKOUT" if tl else "NOT CONFIRMED",
               "Volume vs Avg %":vol if pd.notna(vol) else "",
               "Breakout Price":round(float(tlprice),2) if pd.notna(tlprice) else (round(float(neckline),2) if pd.notna(neckline) else ""),
               "TradingView":tv,
               "Notes":f"RSI40 support: {'YES' if rsi40 else 'NO'}; Volume confirmation: {'YES' if volume_confirm else 'NO'}"}
        return {"row":row,"flags":{"monthly":mok,"weekly":wok,"daily":dok,"mtf":mtf_setup,
                "weekly_rev":weekly_reversal,"daily_rev":daily_reversal,"hourly_rev":hourly_reversal,
                "breakout_watch":breakout_watch,"breakout":breakout_confirmed}}
    except Exception as e:
        return {"error":f"{symbol}: {type(e).__name__}: {e}"}

def blank_tabs():
    return {name: [] for name in TABS}

def main():
    symbols = fetch_nse_universe()
    results, errors = [], []
    logging.info("Starting scan: %d symbols; workers=%d", len(symbols), WORKERS)
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        futures = {pool.submit(analyse, s):s for s in symbols}
        done = 0
        for f in as_completed(futures):
            done += 1
            result = f.result()
            if "error" in result:
                errors.append({"Date":DATE_STR,"Symbol":futures[f],"Error":result["error"]})
            else:
                results.append(result)
            if done % 100 == 0:
                logging.info("Progress %d/%d", done, len(symbols))
    tabs = blank_tabs()
    def put(tab, item): tabs[tab].append(item["row"])
    for item in results:
        flags = item["flags"]
        if flags["monthly"]: put("Monthly Setup", item)
        if flags["weekly"]: put("Weekly Setup", item)
        if flags["daily"]: put("Daily Setup", item)
        if flags["mtf"]: put("Multi-Timeframe Setup", item)
        if flags["weekly_rev"]: put("Weekly Reversal", item)
        if flags["daily_rev"]: put("Daily Reversal", item)
        if flags["hourly_rev"]: put("Hourly Reversal", item)
        if flags["breakout_watch"]: put("Breakout Watchlist", item)
        if flags["breakout"]: put("Confirmed Breakout", item)
    tabs["Errors"] = errors
    tabs["Dashboard"] = [
        {"Date":DATE_STR,"Metric":"Eligible NSE EQ Symbols","Value":len(symbols)},
        {"Date":DATE_STR,"Metric":"Successfully Analysed","Value":len(results)},
        {"Date":DATE_STR,"Metric":"Errors","Value":len(errors)},
        {"Date":DATE_STR,"Metric":"Monthly Setup","Value":len(tabs["Monthly Setup"])},
        {"Date":DATE_STR,"Metric":"Weekly Setup","Value":len(tabs["Weekly Setup"])},
        {"Date":DATE_STR,"Metric":"Daily Setup","Value":len(tabs["Daily Setup"])},
        {"Date":DATE_STR,"Metric":"Multi-Timeframe Setup","Value":len(tabs["Multi-Timeframe Setup"])},
        {"Date":DATE_STR,"Metric":"Weekly Reversal","Value":len(tabs["Weekly Reversal"])},
        {"Date":DATE_STR,"Metric":"Daily Reversal","Value":len(tabs["Daily Reversal"])},
        {"Date":DATE_STR,"Metric":"Hourly Reversal","Value":len(tabs["Hourly Reversal"])},
        {"Date":DATE_STR,"Metric":"Breakout Watchlist","Value":len(tabs["Breakout Watchlist"])},
        {"Date":DATE_STR,"Metric":"Confirmed Breakout","Value":len(tabs["Confirmed Breakout"])},
        {"Date":DATE_STR,"Metric":"Candle Policy","Value":"Latest completed candles only"},
        {"Date":DATE_STR,"Metric":"Universe","Value":"Official NSE EQ only; ETF keywords and -RE excluded"},
    ]
    payload = {"token":API_TOKEN,"date":DATE_STR,"tabs":tabs,"columns":COLS}
    response = requests.post(API_URL, json=payload, timeout=120)
    response.raise_for_status()
    logging.info("Sheet updated: HTTP %s; analysed=%d; errors=%d", response.status_code, len(results), len(errors))

if __name__ == "__main__":
    main()
