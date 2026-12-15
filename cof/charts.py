"""전 종목 일봉 (관심 종목을 화면에서 직접 추가했을 때 차트용).

장 마감 분석 때만 만든다 (장중에는 universe.json의 오늘 시가·고가·저가·종가를 화면에서 마지막 봉으로 붙임).
종목코드 글자 합을 16으로 나눈 나머지로 16개 파일로 나눠, 화면은 필요한 파일만 받는다.
"""
import json
import os

import pandas as pd

from .data import log

MIN_AVG_VALUE = 5e8   # 20일 평균 거래대금 5억 미만은 생략 (파일 크기)


def shard_of(t):
    return str(sum(map(ord, t)) % 16)  # 화면(index.html)의 shardOf와 같은 계산


def build(panel, ind, out_dir, days=60):
    d = list(panel["close"].index)[-days:]
    cols = {k: panel[k].loc[d] for k in ("open", "high", "low", "close", "value")}
    keep = [t for t in ind.index if (ind.at[t, "avg_value20"] or 0) >= MIN_AVG_VALUE] if "avg_value20" in ind else list(ind.index)
    shards = {str(n): {"days": d, "s": {}} for n in range(16)}
    for t in keep:
        if t not in cols["close"].columns:
            continue
        bars = []
        for k in range(len(d)):
            o, h, l, c, v = (pd.to_numeric(cols[x][t].iloc[k], errors="coerce") for x in ("open", "high", "low", "close", "value"))
            if not (c == c and c > 0 and h == h and h > 0 and l == l and l > 0):
                bars.append(None)
                continue
            bars.append([int(o) if o == o and o > 0 else int(c), int(h), int(l), int(c), int((v if v == v else 0) / 1e8)])
        if any(bars):
            shards[shard_of(t)]["s"][t] = bars
    folder = os.path.join(out_dir, "charts")
    os.makedirs(folder, exist_ok=True)
    n = 0
    for k, v in shards.items():
        n += len(v["s"])
        with open(os.path.join(folder, f"{k}.json"), "w", encoding="utf-8") as f:
            json.dump(v, f, separators=(",", ":"))
    log("charts", f"{n}종목 일봉 저장")
