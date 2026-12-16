"""전 종목 요약 (관심 종목을 화면에서 직접 추가할 수 있도록): 이름·등락·단타/스윙 점수·20일 종가."""
import json
import os

import pandas as pd

from . import config as C
from . import data, engine, scenario
from .data import log


def _i(frame, t):
    try:
        v = float(frame[t].iloc[-1])
        return int(v) if v == v else 0
    except Exception:
        return 0


def build(panel, ind, secs, day, out_dir, live=False):
    from .backtest import daily_flows  # 하루에 2번 호출로 전 종목 외국인·기관 수급을 받는다

    days = list(panel["close"].index)[-C.SWING_FLOW_DAYS:]
    fmat, imat = daily_flows(days)
    keep = (fmat.abs().sum(axis=1) > 0) | (imat.abs().sum(axis=1) > 0)  # 아직 집계 안 된 날(장중 당일)은 뺀다
    fmat, imat = fmat.loc[keep], imat.loc[keep]

    flows = {}
    zero = pd.Series(0.0, index=fmat.index)
    for t in ind.index:  # 수급 기록이 없는 종목은 0으로 계산
        flows[t] = engine.flow_stats(pd.DataFrame({"foreign": fmat[t] if t in fmat.columns else zero,
                                                   "inst": imat[t] if t in imat.columns else zero}))
    judged = engine.judge(ind, flows, secs, force=True)
    names = data.names([j["ticker"] for j in judged])
    close = panel["close"]

    both = (fmat.reindex(columns=ind.index).fillna(0) + imat.reindex(columns=ind.index).fillna(0)) / 1e8
    bits = lambda d: "".join("1" if v else "0" for v in d.values())
    e1 = lambda x: round((x or 0) / 1e8, 1)

    rows = {}
    for j in judged:
        t = j["ticker"]
        fl = j["flow"]
        sp = pd.to_numeric(close[t].iloc[-20:], errors="coerce").dropna() if t in close.columns else []
        rows[t] = {
            "n": names.get(t, t), "m": j["market"], "sec": j["sector"],
            "c": round(j["close"] or 0), "g": round(j["chg"] or 0, 2), "v": round((j["value"] or 0) / 1e8),
            "d": round(j["disparity"] or 0, 1), "tx": round(j["turnover_x"] or 0, 1),
            "s": [scenario.scalp_points(j), scenario.swing_points(j)],
            "p": "" if j["type"] == "미통과" else j["type"],
            "f": round(j["flow"]["both_cum"] / 1e8), "ft": round(j["flow"]["both_today"] / 1e8),
            "sp": [round(float(x)) for x in sp],
            "ohl": [_i(panel["open"], t), _i(panel["high"], t), _i(panel["low"], t)],  # 오늘 시가·고가·저가 (장중 차트 마지막 봉)
            # 관심 카드에서 차트 아래 수급 막대·조건 칩·예상 시나리오를 그리기 위한 값
            "k": bits(j["scalp_checks"]) + bits(j["swing_checks"]),
            "x": [round(j["ma20"] or 0), round(j["high60"] or 0), round(j["clv"] or 0, 2)],
            "fl": [fl["days"], fl["foreign_buy_days"], e1(fl["foreign_cum"]), e1(fl["foreign_today"]),
                   e1(fl["inst_today"]), e1(fl["inst_cum"])],
            "fs": [round(float(v)) for v in both[t]] if t in both.columns else [],
        }
    sector_flows(judged, rows, both, day, out_dir, live)
    out = {"date": day, "live": live, "stocks": rows}
    with open(os.path.join(out_dir, "universe.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
    log("universe", f"{len(rows)}종목 요약 저장")
    return out


def sector_flows(judged, rows, both, day, out_dir, live=False, top_sectors=8, per_sector=5):
    """수급 탭: 지금 돈이 몰리는 업종(평소보다 늘어난 거래대금)과 업종별 외국인+기관 수급 상위 종목 → flows.json"""
    from datetime import datetime
    from .data import KST
    frac = 1.0
    if live:  # 장중에는 지나간 시간만큼만 평소 거래대금과 비교 (9:00~15:30, 390분)
        n = datetime.now(KST)
        frac = min(1.0, max(0.05, ((n.hour - 9) * 60 + n.minute) / 390))
    f5 = both.tail(5).sum() if len(both) else pd.Series(dtype=float)  # 최근 5거래일 외국인+기관 (억)
    groups = {}
    for j in judged:
        sec = j.get("sector") or ""
        if not sec or not j.get("value") or (j["value"] or 0) < 10e8:
            continue
        groups.setdefault(sec, []).append(j)
    out = []
    for sec, js in groups.items():
        if len(js) < 3:
            continue
        val = sum(j["value"] or 0 for j in js)
        base = sum((j.get("avg_value20") or 0) * frac for j in js)
        chg = sum((j["chg"] or 0) * (j["value"] or 0) for j in js) / val
        fl5 = sum(float(f5.get(j["ticker"], 0)) for j in js)
        flt = sum((j["flow"]["both_today"] or 0) for j in js) / 1e8
        stocks = sorted(js, key=lambda j: -float(f5.get(j["ticker"], 0)))[:per_sector]
        out.append({
            "sector": sec, "n": len(js), "value": round(val / 1e8), "extra": round((val - base) / 1e8),
            "x": round(val / base, 2) if base else None, "chg": round(chg, 2), "f5": round(fl5), "ft": round(flt),
            "stocks": [{"t": j["ticker"], "n": rows.get(j["ticker"], {}).get("n", j["ticker"]), "c": round(j["close"] or 0),
                        "g": round(j["chg"] or 0, 2), "v": round((j["value"] or 0) / 1e8),
                        "x": round((j["value"] or 0) / ((j.get("avg_value20") or 0) * frac), 1) if j.get("avg_value20") else None,
                        "f5": round(float(f5.get(j["ticker"], 0))), "ft": round((j["flow"]["both_today"] or 0) / 1e8)}
                       for j in stocks],
        })
    out.sort(key=lambda r: -r["extra"])  # 평소보다 더 들어온 돈(억)이 많은 업종 순
    from datetime import datetime as _dt
    from .data import KST as _K
    res = {"date": day, "live": live, "generated_at": _dt.now(_K).strftime("%Y-%m-%d %H:%M"), "sectors": out[:top_sectors]}
    with open(os.path.join(out_dir, "flows.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    log("flows", "업종 " + ", ".join(f"{r['sector']}({r['extra']:+}억)" for r in out[:3]))
