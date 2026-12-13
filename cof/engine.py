"""지표 계산과 단타·스윙 판정. 네트워크 없이 표(DataFrame)만으로 동작한다."""
import math

import numpy as np
import pandas as pd

from . import config as C


def _f(x):
    try:
        x = float(x)
        return None if math.isnan(x) or math.isinf(x) else x
    except Exception:
        return None


def indicators(panel):
    """오늘 기준 종목별 지표 표를 만든다."""
    close, high, low, value, chg = (panel[k] for k in ("close", "high", "low", "value", "chg"))
    today = close.index[-1]
    prev_value = value.iloc[-21:-1]  # 오늘 제외 최근 20일
    df = pd.DataFrame({
        "close": close.loc[today],
        "high": high.loc[today],
        "low": low.loc[today],
        "value": value.loc[today],
        "chg": chg.loc[today],
        "avg_value20": prev_value.mean(),
        "ma5": close.iloc[-5:].mean(),
        "ma20": close.iloc[-20:].mean(),
        "ma60": close.iloc[-60:].mean() if len(close) >= 60 else close.mean(),
        "high60": high.iloc[-60:].max(),
    })
    df = df.apply(pd.to_numeric, errors="coerce").astype(float)  # 빈 값은 NaN으로 통일
    rng = (df["high"] - df["low"]).replace(0, np.nan)
    df["clv"] = ((df["close"] - df["low"]) / rng).fillna(1.0)
    df["turnover_x"] = df["value"] / df["avg_value20"].replace(0, np.nan)
    df["disparity"] = (df["close"] / df["ma20"].replace(0, np.nan) - 1) * 100
    df["aligned"] = (df["close"] > df["ma5"]) & (df["ma5"] > df["ma20"]) & (df["ma20"] > df["ma60"])
    return df


def prefilter(ind, names):
    """수급을 조회할 후보를 거래대금 기준으로 줄인다."""
    ok = ind[(ind["value"] >= C.MIN_VALUE_WON) & (ind["close"] > 0)]
    ok = ok[[not any(k in names.get(t, "") for k in C.EXCLUDE_NAME_KEYWORDS) for t in ok.index]]
    scalp = ok[(ok["turnover_x"] >= C.SCALP_TURNOVER_X * 0.8) & (ok["chg"] >= C.SCALP_CHG_MIN * 0.8)
               & (ok["chg"] <= C.SCALP_CHG_MAX)]
    swing = ok[ok["aligned"] & (ok["disparity"] >= C.SWING_MIN_DISPARITY)
               & (ok["disparity"] <= C.SWING_MAX_DISPARITY)]
    scalp = scalp.sort_values("turnover_x", ascending=False)
    swing = swing.sort_values("value", ascending=False)
    picked = list(scalp.index[: C.MAX_FLOW_CANDIDATES // 2])
    for t in swing.index:
        if len(picked) >= C.MAX_FLOW_CANDIDATES:
            break
        if t not in picked:
            picked.append(t)
    return picked


def flow_stats(flow):
    """외국인+기관 수급 요약."""
    if flow is None or flow.empty:
        return None
    f = flow.tail(C.SWING_FLOW_DAYS).apply(pd.to_numeric, errors="coerce").fillna(0)
    both = f["foreign"] + f["inst"]
    return {
        "days": int(len(f)),
        "foreign_buy_days": int((f["foreign"] > 0).sum()),
        "inst_buy_days": int((f["inst"] > 0).sum()),
        "both_buy_days": int((both > 0).sum()),
        "foreign_cum": float(f["foreign"].sum()),
        "inst_cum": float(f["inst"].sum()),
        "both_cum": float(both.sum()),
        "foreign_today": float(f["foreign"].iloc[-1]),
        "inst_today": float(f["inst"].iloc[-1]),
        "both_today": float(both.iloc[-1]),
        "both_prev": float(both.iloc[-2]) if len(both) > 1 else 0.0,
    }


def judge(ind, flows, sectors, force=False):
    """후보별로 단타·스윙 조건을 채점한다."""
    # 테마 동반: 같은 업종에서 +5% 이상 오른 종목이 2개 이상
    hot = {}
    for t, r in ind.iterrows():
        sec = sectors.get(t, {}).get("sector")
        if sec and r["chg"] >= 5 and r["value"] >= C.MIN_VALUE_WON:
            hot[sec] = hot.get(sec, 0) + 1

    results = []
    for t, fs in flows.items():
        if fs is None or t not in ind.index:
            continue
        r = ind.loc[t]
        if any(_f(r[k]) is None for k in ("close", "chg", "value", "turnover_x", "disparity", "ma20", "high60")):
            continue
        sec = sectors.get(t, {}).get("sector", "")
        scalp = {
            "Turnover": bool(r["turnover_x"] >= C.SCALP_TURNOVER_X),
            "등락률": bool(C.SCALP_CHG_MIN <= r["chg"] <= C.SCALP_CHG_MAX),
            "고가권 마감": bool(r["clv"] >= C.SCALP_CLV_MIN),
            "당일+전일 수급": bool(fs["both_today"] > 0 and fs["both_today"] + fs["both_prev"] > 0),
            "테마 동반": bool(sec and hot.get(sec, 0) >= 2),
        }
        ratio = fs["both_buy_days"] / max(fs["days"], 1)
        swing = {
            "순매수일": bool(ratio >= C.SWING_BUY_DAY_RATIO),
            "누적 양수": bool(fs["both_cum"] > 0),
            "정배열": bool(r["aligned"]),
            "이격": bool(C.SWING_MIN_DISPARITY <= r["disparity"] <= C.SWING_MAX_DISPARITY),
        }
        s_score, w_score = sum(scalp.values()), sum(swing.values())
        is_scalp = scalp["Turnover"] and scalp["등락률"] and s_score >= C.SCALP_MIN_SCORE
        is_swing = all(swing.values())
        if not (is_scalp or is_swing or force):
            continue
        results.append({
            "ticker": t,
            "type": "단타+스윙" if is_scalp and is_swing else ("단타" if is_scalp else ("스윙" if is_swing else "미통과")),
            "sector": sec,
            "market": sectors.get(t, {}).get("market", ""),
            "close": _f(r["close"]),
            "chg": _f(r["chg"]),
            "value": _f(r["value"]),
            "turnover_x": _f(r["turnover_x"]),
            "disparity": _f(r["disparity"]),
            "clv": _f(r["clv"]),
            "ma20": _f(r["ma20"]),
            "high60": _f(r["high60"]),
            "avg_value20": _f(r["avg_value20"]),
            "scalp_checks": scalp,
            "scalp_score": s_score,
            "swing_checks": swing,
            "swing_score": w_score,
            "flow": fs,
        })
    results.sort(key=lambda x: (x["type"] != "단타+스윙", -(x["value"] or 0)))
    return results
