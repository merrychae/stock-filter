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
    for back in (0, 1, 2, 3):
        try:
            sector_flows(judged, rows, both, panel, day, out_dir, live, back=back,
                         fo=fmat.reindex(columns=ind.index).fillna(0) / 1e8, io=imat.reindex(columns=ind.index).fillna(0) / 1e8)
        except Exception as e:
            log("flows", f"{back}일 전 수급 실패: {e}")
    out = {"date": day, "live": live, "stocks": rows}
    with open(os.path.join(out_dir, "universe.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
    log("universe", f"{len(rows)}종목 요약 저장")
    return out


def sector_flows(judged, rows, both, panel, day, out_dir, live=False, back=0, top_sectors=8, per_sector=5, fo=None, io=None):
    """수급 탭: 전체 수급(모든 투자자의 거래대금)이 평소보다 많이 들어온 업종과 업종별 상위 종목.

    수급 = 그날 거래대금 − 직전 20일 평균 거래대금 (장중에는 지난 시간만큼만 비교)
    back=0 오늘(장중이면 지금까지) → flows0.json(=flows.json), back=1·2·3 → 그 거래일 기준 flows1/2/3.json
    """
    from datetime import datetime
    from .data import KST
    days = list(panel["close"].index)
    if len(days) < 22 + back:
        return None
    d = days[-1 - back]
    is_live = live and back == 0
    frac = 1.0
    if is_live:  # 9:00~15:30, 390분 중 지난 만큼
        n = datetime.now(KST)
        frac = min(1.0, max(0.05, ((n.hour - 9) * 60 + n.minute) / 390))
    val = panel["value"].loc[d]
    avg = panel["value"].iloc[-21 - back:-1 - back].mean()
    chg, close = panel["chg"].loc[d], panel["close"].loc[d]
    num = lambda ser, t: float(ser.get(t, 0)) if ser.get(t, 0) == ser.get(t, 0) else 0.0
    groups = {}
    for j in judged:
        t, sec = j["ticker"], j.get("sector") or ""
        v = num(val, t)
        if not sec or v < 10e8:
            continue
        a = num(avg, t) * frac
        groups.setdefault(sec, []).append({"t": t, "v": v, "a": a, "net": v - a, "g": num(chg, t), "c": num(close, t)})
    out = []
    for sec, js in groups.items():
        if len(js) < 3:
            continue
        tv, base = sum(x["v"] for x in js), sum(x["a"] for x in js)
        out.append({
            "sector": sec, "n": len(js), "ft": round((tv - base) / 1e8), "value": round(tv / 1e8),
            "x": round(tv / base, 2) if base else None, "chg": round(sum(x["g"] * x["v"] for x in js) / tv, 2),
            "stocks": [{"t": x["t"], "n": rows.get(x["t"], {}).get("n", x["t"]), "c": round(x["c"]), "g": round(x["g"], 2),
                        "ft": round(x["net"] / 1e8), "v": round(x["v"] / 1e8), "x": round(x["v"] / x["a"], 1) if x["a"] else None}
                       for x in sorted(js, key=lambda x: -x["net"])[:per_sector]],
        })
    out.sort(key=lambda r: -r["ft"])  # 평소보다 더 들어온 돈이 많은 업종 순
    res = {"date": d, "flow_date": d, "back": back, "live": is_live, "kind": "value",
           "generated_at": datetime.now(KST).strftime("%Y-%m-%d %H:%M"), "sectors": out[:top_sectors]}
    for name in [f"flows{back}.json"] + (["flows.json"] if back == 0 else []):
        with open(os.path.join(out_dir, name), "w", encoding="utf-8") as f:
            json.dump(res, f, ensure_ascii=False, indent=1)
    log("flows", f"{d} 수급 업종 " + ", ".join(f"{r['sector']}({r['ft']:+}억)" for r in out[:3]))
    return res
