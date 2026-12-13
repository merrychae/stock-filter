"""매일 실행: 시세 → 후보 → 수급 → 판정 → 뉴스 → 시나리오 → docs/data/*.json"""
import json
import os
import time
from datetime import datetime

from . import config as C
from . import data, engine, news, scenario
from .data import KST, log

OUT = os.path.join(os.path.dirname(__file__), "..", "docs", "data")


def main():
    t0 = time.time()
    day = os.environ.get("COF_DATE") or data.latest_business_day()
    log("run", f"기준일 {day}")
    days = data.business_days(day, C.LOOKBACK_DAYS)
    panel = data.market_panel(days)
    ind = engine.indicators(panel)
    nm = data.names(list(ind[ind["value"] >= C.MIN_VALUE_WON].index))
    cands = engine.prefilter(ind, nm)
    log("engine", f"후보 {len(cands)}종목")

    secs = data.sectors(day)
    flows = {}
    start = days[-C.SWING_FLOW_DAYS]
    for t in cands:
        flows[t] = engine.flow_stats(data.investor_flow(t, start, day))
        time.sleep(0.2)
    picks = engine.judge(ind, flows, secs)
    for p in picks:
        p["name"] = nm.get(p["ticker"], p["ticker"])
        p["news"] = news.fetch(p["name"], C.NEWS_PER_STOCK)
        log("news", f"{p['name']} {len(p['news'])}건")
    scenario.build(picks, log)

    result = {
        "date": day,
        "generated_at": datetime.now(KST).strftime("%Y-%m-%d %H:%M"),
        "criteria": {
            "단타": f"거래대금 x{C.SCALP_TURNOVER_X:g} · +{C.SCALP_CHG_MIN:g}~{C.SCALP_CHG_MAX:g}% · "
                   f"CLV {C.SCALP_CLV_MIN} · 당일+전일 수급 · 테마 동반 ({C.SCALP_MIN_SCORE}/5 이상)",
            "스윙": f"순매수일 {int(C.SWING_BUY_DAY_RATIO * 100)}% · 누적 양수 · 정배열 · "
                   f"이격 {C.SWING_MIN_DISPARITY:g}~{C.SWING_MAX_DISPARITY:g}%",
        },
        "counts": {
            "scanned": int(len(ind)),
            "candidates": len(cands),
            "단타": sum(1 for p in picks if "단타" in p["type"]),
            "스윙": sum(1 for p in picks if "스윙" in p["type"]),
        },
        "stocks": picks,
    }
    os.makedirs(OUT, exist_ok=True)
    for name in ("latest.json", f"{day}.json"):
        with open(os.path.join(OUT, name), "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=1)
    log("judge", f"단타 {result['counts']['단타']} · 스윙 {result['counts']['스윙']}")
    log("run", f"done in {time.time() - t0:.1f}s")


if __name__ == "__main__":
    main()
