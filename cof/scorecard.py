"""매일 채점: 직전 거래일에 고른 종목이 오늘 실제로 어땠는지 (전일 종가 → 오늘 종가)"""
import json
import os

import numpy as np

KEEP_DAYS = 40
ORDER = ["60점 이상", "50점", "40점 이하"]


def _ordered(g):
    return sorted(g.items(), key=lambda kv: ORDER.index(kv[0]))


def _bucket(v):
    return "60점 이상" if v >= 60 else "50점" if v >= 50 else "40점 이하"


def _stats(rets, bench):
    if not rets:
        return None
    a = np.array(rets, dtype=float)
    return {"n": int(len(a)), "avg": round(float(a.mean()), 2),
            "win": round(float((a > 0).mean() * 100), 1), "excess": round(float(a.mean() - bench), 2)}


def grade(panel, out_dir, today, live=False):
    """panel: 오늘까지의 전 종목 시세. out_dir/<전일>.json 의 신호를 오늘 종가로 채점해 scorecard.json에 누적."""
    days = list(panel["close"].index)
    if len(days) < 2 or days[-1] != today:
        return None
    prev = days[-2]
    path = os.path.join(out_dir, f"{prev}.json")
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        sig = json.load(f)
    c0, c1 = panel["close"].loc[prev], panel["close"].loc[today]
    v0 = panel["value"].loc[prev]
    ret = (c1 / c0 - 1) * 100
    uni = ret[(v0 >= 30e8) & c0.gt(0) & c1.gt(0)].replace([np.inf, -np.inf], np.nan).dropna()
    bench = float(uni.mean()) if len(uni) else 0.0

    items, groups = [], {}
    for s in sig.get("stocks", []) + sig.get("watch", []):
        t = s["ticker"]
        r = ret.get(t)
        if r is None or r != r:
            continue
        sc = s.get("scores") or {}
        tabs = ["관심"] if s["type"] == "관심" else [x for x in ("단타", "스윙") if x in s["type"]]
        for tab in tabs:
            pts = sc.get(tab, (s.get("scenario") or {}).get("up", 0)) if tab != "관심" else max(sc.values() or [0])
            items.append({"tab": tab, "ticker": t, "name": s.get("name", t), "up": pts,
                          "sig_chg": round(s.get("chg") or 0, 2), "r": round(float(r), 2)})
            if tab != "관심":
                groups.setdefault(tab, {}).setdefault(_bucket(pts), []).append(float(r))
    if not items:
        return None

    day = {"signal_date": prev, "date": today, "live": live, "bench": round(bench, 2),
           "groups": {tab: {b: _stats(v, bench) for b, v in _ordered(g)} | {"전체": _stats(sum(g.values(), []), bench)}
                      for tab, g in groups.items()},
           "items": sorted(items, key=lambda x: (x["tab"], -x["up"], -x["r"]))}

    sp = os.path.join(out_dir, "scorecard.json")
    hist = []
    if os.path.exists(sp):
        try:
            with open(sp, encoding="utf-8") as f:
                hist = json.load(f).get("days", [])
        except Exception:
            hist = []
    hist = [h for h in hist if h.get("date") != today] + [day]
    hist = sorted(hist, key=lambda h: h["date"])[-KEEP_DAYS:]

    # 누적: 날짜를 모두 합친 단타·스윙 점수대별 성적
    acc = {}
    for h in hist:
        if h.get("live"):
            continue
        for it in h["items"]:
            if it["tab"] in ("단타", "스윙"):
                acc.setdefault(it["tab"], {}).setdefault(_bucket(it["up"]), []).append((it["r"], h["bench"]))
    total = {tab: {b: (lambda xs: {**_stats([x for x, _ in xs], 0), "excess": round(float(np.mean([x - y for x, y in xs])), 2)})(v)
                   for b, v in _ordered(g)} for tab, g in acc.items()}
    with open(sp, "w", encoding="utf-8") as f:
        json.dump({"days": hist, "total": total}, f, ensure_ascii=False, indent=1)
    return day


def lookback(panel, out_dir, today, live=False, n=3, tab="스윙"):
    """n거래일 전 장 마감에 고른 스윙(또는 단타) 종목이 지금(오늘 종가·장중이면 현재가)까지 어땠는지 → swing{n}.json / scalp{n}.json"""
    days = list(panel["close"].index)
    if len(days) <= n or days[-1] != today:
        return None
    sig_day = days[-1 - n]
    path = os.path.join(out_dir, f"{sig_day}.json")
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        sig = json.load(f)
    c0, c1 = panel["close"].loc[sig_day], panel["close"].loc[today]
    v0 = panel["value"].loc[sig_day]
    ret = (c1 / c0 - 1) * 100
    uni = ret[(v0 >= 30e8) & c0.gt(0) & c1.gt(0)].replace([np.inf, -np.inf], np.nan).dropna()
    bench = float(uni.mean()) if len(uni) else 0.0
    items, groups = [], {}
    from . import config as C
    mk = getattr(C, "MARKETS", None)
    for s in sig.get("stocks", []):
        if tab not in s.get("type", "") or (mk and s.get("market") not in mk):
            continue
        r = ret.get(s["ticker"])
        if r is None or r != r:
            continue
        pts = (s.get("scores") or {}).get(tab, (s.get("scenario") or {}).get("up", 0))
        items.append({"ticker": s["ticker"], "name": s.get("name", s["ticker"]), "up": pts,
                      "c0": round(float(c0[s["ticker"]])), "c1": round(float(c1[s["ticker"]])), "r": round(float(r), 2)})
        groups.setdefault(_bucket(pts), []).append(float(r))
    if not items:
        return None
    out = {"tab": tab, "n": n, "signal_date": sig_day, "date": today, "live": live, "bench": round(bench, 2),
           "groups": {b: _stats(v, bench) for b, v in _ordered(groups)} | {"전체": _stats(sum(groups.values(), []), bench)},
           "items": sorted(items, key=lambda x: (-x["up"], -x["r"]))}
    with open(os.path.join(out_dir, f"{'swing' if tab == '스윙' else 'scalp'}{n}.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    return out
