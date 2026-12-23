"""과거 검증: 최근 N거래일 동안 매일 필터를 다시 돌려, 상승 점수별 이후 수익률을 집계한다.

- 신호일 종가에 샀다고 가정 → 1·3·5거래일 뒤 종가 수익률 (수수료·세금 제외)
- 과거 뉴스는 알 수 없어 뉴스 항목은 점수에서 뺀다 (규칙 기반 점수 기준)
- 비교 기준: 같은 날 거래대금 30억 이상 전체 종목의 평균 수익률
"""
import json
import os
import time
from datetime import datetime

import numpy as np
import pandas as pd
from pykrx import stock

from . import config as C
from . import data, engine
from .data import KST, log
from .scenario import rule_score

TEST_DAYS = 120
VERSION = 6
HORIZONS = (1, 3, 5)
OUT = os.path.join(os.path.dirname(__file__), "..", "docs", "data", "backtest.json")
OUT_SIG = os.path.join(os.path.dirname(__file__), "..", "docs", "data", "backtest_signals.json")


def needs_update(max_age_days=7):
    try:
        with open(OUT, encoding="utf-8") as f:
            js = json.load(f)
        if js.get("version") != VERSION:
            return True
        made = datetime.strptime(js["generated_at"], "%Y-%m-%d %H:%M").replace(tzinfo=KST)
        return (datetime.now(KST) - made).days >= max_age_days
    except Exception:
        return True


def daily_flows(days):
    """일별 전 종목 외국인·기관 순매수 금액 (행: 날짜, 열: 종목)."""
    fr, inst = {}, {}
    for i, d in enumerate(days):
        for who, box in (("외국인", fr), ("기관합계", inst)):
            for attempt in range(3):
                try:
                    df = stock.get_market_net_purchases_of_equities(d, d, "ALL", who)
                    box[d] = pd.to_numeric(df["순매수거래대금"], errors="coerce")
                    break
                except Exception as e:
                    log("bt", f"{d} {who} 재시도 {attempt + 1}: {e}")
                    time.sleep(2)
            time.sleep(0.15)
        if i % 10 == 0:
            log("bt", f"수급 수집 {i + 1}/{len(days)}")
    return pd.DataFrame(fr).T.fillna(0), pd.DataFrame(inst).T.fillna(0)


def stats_from(fmat, imat, t, upto):
    """engine.flow_stats와 같은 형식의 요약 (upto 날짜까지 최근 20일)."""
    if t not in fmat.columns:
        return None
    f = pd.DataFrame({"foreign": fmat[t], "inst": imat[t] if t in imat.columns else 0}).loc[:upto]
    return engine.flow_stats(f)


def summarize(rows):
    if not rows:
        return None
    out = {"n": len(rows)}
    for h in HORIZONS:
        r = np.array([x[f"r{h}"] for x in rows if x.get(f"r{h}") is not None])
        ex = np.array([x[f"r{h}"] - x[f"b{h}"] for x in rows if x.get(f"r{h}") is not None])
        if len(r):
            out[f"d{h}"] = {"n": int(len(r)), "avg": round(float(r.mean()), 2), "median": round(float(np.median(r)), 2),
                           "win": round(float((r > 0).mean() * 100), 1), "excess": round(float(ex.mean()), 2)}
    return out


def main():
    t0 = time.time()
    end = os.environ.get("COF_DATE") or data.latest_business_day()
    total = C.LOOKBACK_DAYS + TEST_DAYS + max(HORIZONS)
    days = data.business_days(end, total)
    log("bt", f"기간 {days[0]}~{days[-1]} ({len(days)}일)")
    panel = data.market_panel(days)
    days = panel["days"]
    test_days = days[C.LOOKBACK_DAYS - 1: len(days) - max(HORIZONS)]
    test_days = test_days[-TEST_DAYS:]
    flow_days = days[days.index(test_days[0]) - C.SWING_FLOW_DAYS + 1: days.index(test_days[-1]) + 1]
    fmat, imat = daily_flows(flow_days)
    secs = data.sectors(end)
    close = panel["close"].apply(pd.to_numeric, errors="coerce")
    nm_cache = {}

    signals = []
    for d in test_days:
        k = days.index(d)
        sub = {key: panel[key].iloc[: k + 1] for key in ("open", "close", "high", "low", "value", "chg") if key in panel}
        ind = engine.indicators(sub)
        cands = engine.prefilter(ind, {})
        flows = {t: stats_from(fmat, imat, t, d) for t in cands}
        picks = engine.judge(ind, flows, secs)
        # 비교 기준: 거래대금 30억 이상 전체 종목 평균
        base_set = ind.index[ind["value"] >= C.MIN_VALUE_WON]
        bench = {}
        for h in HORIZONS:
            fut = close.iloc[k + h][base_set] / close.iloc[k][base_set] - 1
            bench[h] = float(fut.replace([np.inf, -np.inf], np.nan).dropna().mean() * 100)
        for p in picks:
            t = p["ticker"]
            fs = p["flow"]
            avgv = float(ind.at[t, "avg_value20"]) if ind.at[t, "avg_value20"] == ind.at[t, "avg_value20"] else 0
            row = {"date": d, "ticker": t, "type": p["type"], "up": rule_score(p), "chg": p["chg"],
                   "x": {  # 점수 설계용 세부 지표
                       "turn": round(p["turnover_x"], 2), "clv": round(p["clv"], 2), "disp": round(p["disparity"], 2),
                       "hi60": round((p["close"] / p["high60"] - 1) * 100, 2) if p["high60"] else None,
                       "ratio": round(fs["both_buy_days"] / max(fs["days"], 1), 2),
                       "fdays": fs["foreign_buy_days"], "idays": fs["inst_buy_days"],
                       "ft": round(fs["foreign_today"] / 1e8, 1), "it": round(fs["inst_today"] / 1e8, 1),
                       "bp": round(fs["both_prev"] / 1e8, 1),
                       "cum": round(fs["both_cum"] / 1e8, 1),
                       "cumrel": round(fs["both_cum"] / avgv, 3) if avgv else None,
                       "todayrel": round(fs["both_today"] / p["value"], 3) if p["value"] else None,
                       "val": round(p["value"] / 1e8), "ss": p["scalp_score"], "ws": p["swing_score"],
                       "pull": round(p["pullback"], 2) if p.get("pullback") is not None else None,
                       "aligned": p["swing_checks"]["정배열"],
                   }}
            for h in HORIZONS:
                c0, c1 = close.iloc[k].get(t), close.iloc[k + h].get(t)
                row[f"r{h}"] = round(float(c1 / c0 - 1) * 100, 2) if c0 and c1 and c0 == c0 and c1 == c1 else None
                row[f"b{h}"] = round(bench[h], 2)
            signals.append(row)
        log("bt", f"{d} 신호 {len(picks)}개")

    for s in signals:
        if s["ticker"] not in nm_cache:
            try:
                nm_cache[s["ticker"]] = stock.get_market_ticker_name(s["ticker"])
            except Exception:
                nm_cache[s["ticker"]] = s["ticker"]
        s["name"] = nm_cache[s["ticker"]]

    def bucket(u):
        return "60점 이상" if u >= 60 else ("50점" if u >= 50 else "40점 이하")

    groups = {}
    for typ in ("단타", "스윙", "전체"):
        sel = [s for s in signals if typ == "전체" or typ in s["type"]]
        groups[typ] = {
            "전체": summarize(sel),
            **{b: summarize([s for s in sel if bucket(s["up"]) == b]) for b in ("60점 이상", "50점", "40점 이하")},
        }
    # 날짜별 상위 3종목만 샀을 때
    top3 = []
    for d in test_days:
        day_sig = sorted([s for s in signals if s["date"] == d], key=lambda s: -s["up"])[:3]
        top3 += day_sig
    result = {
        "version": VERSION,
        "generated_at": datetime.now(KST).strftime("%Y-%m-%d %H:%M"),
        "period": [test_days[0], test_days[-1]],
        "test_days": len(test_days),
        "note": "신호일 종가 매수 가정, 수수료·세금 제외. 단타는 KAI형(눌림 뒤 바닥 지지·5일선 회복 반등 양봉) 규칙, 스윙 점수는 이 기간 데이터로 정한 규칙이라 실제 성과는 이보다 낮을 수 있음.",
        "groups": groups,
        "top3_daily": summarize(top3),
        "recent": [{k: v for k, v in s.items() if k != "x"} for s in signals if s["date"] >= test_days[-5]],
    }
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=1)
    with open(OUT_SIG, "w", encoding="utf-8") as f:
        json.dump(signals, f, ensure_ascii=False, separators=(",", ":"))
    log("bt", f"신호 {len(signals)}개, done in {time.time() - t0:.1f}s")


if __name__ == "__main__":
    main()
