"""시세·수급 데이터 수집 (pykrx, 한국거래소 데이터)."""
import time
from datetime import datetime, timedelta, timezone

import pandas as pd
from pykrx import stock

KST = timezone(timedelta(hours=9))


def log(tag, msg):
    print(f"[{tag}] {msg}", flush=True)


def latest_business_day():
    today = datetime.now(KST).strftime("%Y%m%d")
    return stock.get_nearest_business_day_in_a_week(today, prev=True)


def business_days(end, n):
    start = (datetime.strptime(end, "%Y%m%d") - timedelta(days=int(n * 1.7) + 10)).strftime("%Y%m%d")
    days = [d.strftime("%Y%m%d") for d in stock.get_previous_business_days(fromdate=start, todate=end)]
    return days[-n:]


def market_panel(days):
    """영업일별 전 종목 시세를 모아 종가·고가·저가·거래대금·등락률 표로 만든다."""
    frames = {}
    for i, d in enumerate(days):
        for attempt in range(3):
            try:
                df = stock.get_market_ohlcv(d, market="ALL")
                if df is not None and len(df):
                    frames[d] = df
                break
            except Exception as e:  # 일시 오류 재시도
                log("data", f"{d} 재시도 {attempt + 1}: {e}")
                time.sleep(2)
        time.sleep(0.2)
        if i % 10 == 0:
            log("data", f"시세 수집 {i + 1}/{len(days)}")
    if not frames:
        raise RuntimeError("시세 데이터를 받지 못했습니다 (KRX 접속 차단 가능성)")
    days = sorted(frames)

    def pivot(col):
        return pd.DataFrame({d: frames[d][col] for d in days if col in frames[d]}).T

    return {
        "days": days,
        "open": pivot("시가"),
        "close": pivot("종가"),
        "high": pivot("고가"),
        "low": pivot("저가"),
        "value": pivot("거래대금"),
        "chg": pivot("등락률"),
    }


def names(tickers):
    out = {}
    for t in tickers:
        try:
            out[t] = stock.get_market_ticker_name(t)
        except Exception:
            out[t] = t
    return out


def sectors(date):
    """종목별 업종명 (실패하면 빈 값)."""
    out = {}
    for m in ("KOSPI", "KOSDAQ"):
        try:
            df = stock.get_market_sector_classifications(date, m)
            for t, row in df.iterrows():
                out[t] = {"sector": row.get("업종명", ""), "market": m}
        except Exception as e:
            log("data", f"업종 분류 실패 {m}: {e}")
    return out


def investor_flow(ticker, start, end):
    """일별 외국인·기관 순매수 금액(원). 컬럼: foreign, inst"""
    for attempt in range(3):
        try:
            df = stock.get_market_trading_value_by_date(start, end, ticker)
            out = pd.DataFrame(index=df.index)
            out["foreign"] = df.get("외국인합계", 0)
            out["inst"] = df.get("기관합계", 0)
            return out
        except Exception as e:
            log("flow", f"{ticker} 재시도 {attempt + 1}: {e}")
            time.sleep(2)
    return None
