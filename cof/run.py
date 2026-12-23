"""매일 실행: 시세 → 후보 → 수급 → 판정 → 뉴스 → 시나리오 → docs/data/*.json"""
import json
import os
import time
from datetime import datetime

from . import config as C
from . import backtest, charts, data, engine, news, scenario, scorecard, universe
from .data import KST, log

OUT = os.path.join(os.path.dirname(__file__), "..", "docs", "data")


def _num(x):
    try:
        x = float(x)
        return None if x != x else x
    except Exception:
        return None


def chart_series(panel, t):
    """차트용 일봉: [{t, o, h, l, c, v(거래대금)}]"""
    out = []
    for d in panel["close"].index:
        row = {k: _num(panel[col].at[d, t]) if t in panel[col].columns else None
               for k, col in (("o", "open"), ("h", "high"), ("l", "low"), ("c", "close"), ("v", "value"))}
        if not row["c"] or not row["h"] or not row["l"]:
            continue  # 거래정지·상장 전
        row["o"] = row["o"] or row["c"]
        row["t"] = f"{d[:4]}-{d[4:6]}-{d[6:]}"
        out.append(row)
    return out


def flow_series(flow):
    """외국인·기관 일별 순매수(억원)"""
    if flow is None or flow.empty:
        return []
    out = []
    for d, r in flow.tail(C.SWING_FLOW_DAYS).iterrows():
        ds = d.strftime("%Y-%m-%d") if hasattr(d, "strftime") else str(d)[:10]
        out.append({"t": ds, "f": round((_num(r["foreign"]) or 0) / 1e8, 1),
                    "i": round((_num(r["inst"]) or 0) / 1e8, 1)})
    return out


def market_open_now(day):
    """오늘이 거래일이고 지금이 장중(9:00~15:40)이면 True → 결과를 '장중 잠정'으로 표시"""
    now = datetime.now(KST)
    return day == now.strftime("%Y%m%d") and (9, 0) <= (now.hour, now.minute) < (15, 40)


def main():
    t0 = time.time()
    # 장중 분석은 화면의 '⚡ 재분석' 요청(수동 실행)으로만 돈다. 장중 예약 실행은 건너뜀.
    if os.environ.get("GITHUB_WORKFLOW") == "intraday-filter" and os.environ.get("GITHUB_EVENT_NAME") == "schedule":
        log("run", "장중 예약 실행은 꺼져 있음 (⚡ 재분석 버튼으로 실행)")
        return
    day = os.environ.get("COF_DATE") or data.latest_business_day()
    live = market_open_now(day)
    log("run", f"기준일 {day}" + (" (장중 잠정)" if live else ""))
    days = data.business_days(day, C.LOOKBACK_DAYS)
    panel = data.market_panel(days)
    ind = engine.indicators(panel)
    nm = data.names(list(ind[ind["value"] >= C.MIN_VALUE_WON].index))
    secs = data.sectors(day)
    mk = getattr(C, "MARKETS", None)
    mask = [secs.get(t, {}).get("market") in mk for t in ind.index] if mk and secs else None
    pool = ind.loc[mask] if mask is not None and any(mask) else ind  # 정한 시장만 후보로 (업종 정보를 못 받으면 전체)
    cands = engine.prefilter(pool, nm)
    log("engine", f"후보 {len(cands)}종목" + (f" ({'·'.join(mk)})" if mk else ""))

    flows, raw = {}, {}
    start = days[-C.SWING_FLOW_DAYS]
    for t in cands:
        raw[t] = data.investor_flow(t, start, day)
        flows[t] = engine.flow_stats(raw[t])
        time.sleep(0.2)
    picks = engine.judge(ind, flows, secs)
    for p in picks:
        p["name"] = nm.get(p["ticker"], p["ticker"])
        p["chart"] = chart_series(panel, p["ticker"])
        p["flow_series"] = flow_series(raw.get(p["ticker"]))
        p["news"] = news.fetch(p["name"], C.NEWS_PER_STOCK)
        log("news", f"{p['name']} {len(p['news'])}건")
    scenario.build(picks, log)
    for p in picks:  # 단타·스윙 기준 점수를 모두 기록 (탭별 정렬용)
        p["scores"] = {"단타": scenario.scalp_points(p), "스윙": scenario.swing_points(p)}

    # 관심 종목: 필터 통과 여부와 상관없이 단타·스윙 기준 점수를 모두 계산
    watch = []
    for t in getattr(C, "WATCHLIST", []):
        if t not in ind.index:
            continue
        fl = raw.get(t) if t in raw else data.investor_flow(t, start, day)
        got = engine.judge(ind, {t: engine.flow_stats(fl)}, secs, force=True)
        if not got:
            continue
        w = got[0]
        w["passed"] = w["type"]
        w["scores"] = {"단타": scenario.scalp_points(w), "스윙": scenario.swing_points(w)}
        w["type"] = "관심"
        w["name"] = data.names([t]).get(t, t)
        w["chart"] = chart_series(panel, t)
        w["flow_series"] = flow_series(fl)
        w["news"] = news.fetch(w["name"], C.NEWS_PER_STOCK)
        watch.append(w)
        log("watch", f"{w['name']} 단타 {w['scores']['단타']} · 스윙 {w['scores']['스윙']} ({w['passed']})")
    scenario.build(watch, log)
    picks.sort(key=lambda p: (-(p.get("scenario") or {}).get("up", 0), -(p["value"] or 0)))  # 상승 점수 높은 순 (화면은 탭별 점수로 다시 정렬)

    result = {
        "date": day,
        "generated_at": datetime.now(KST).strftime("%Y-%m-%d %H:%M"),
        "live": live,  # 장중 잠정 결과 여부 (수급은 전일까지 반영)
        "criteria": {
            "단타": f"피노형 · 10일 고점 대비 {C.SCALP_PULLBACK:g}% 눌림 뒤 거래대금 x{C.SCALP_TURNOVER_X:g} · "
                   f"+{C.SCALP_CHG_MIN:g}~{C.SCALP_CHG_MAX:g}% 양봉 고가권 · 20일선 아래 ({C.SCALP_MIN_SCORE}/6 이상)",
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
        "watch": watch,
    }
    os.makedirs(OUT, exist_ok=True)
    for name in ("latest.json", f"{day}.json"):
        with open(os.path.join(OUT, name), "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=1)
    log("judge", f"단타 {result['counts']['단타']} · 스윙 {result['counts']['스윙']}")
    log("run", f"done in {time.time() - t0:.1f}s")

    # 전 종목 요약: 화면에서 아무 종목이나 관심에 추가할 수 있도록 (실패해도 오늘 결과에는 영향 없음)
    try:
        universe.build(panel, ind, secs, day, OUT, live)
    except Exception as e:
        log("universe", f"전 종목 요약 실패: {e}")

    # 전 종목 일봉: 장 마감 분석 때만 (장중에는 화면이 오늘 봉을 붙인다)
    if not live:
        try:
            charts.build(panel, ind, OUT)
        except Exception as e:
            log("charts", f"일봉 저장 실패: {e}")

    # 매일 채점: 전 거래일 신호 → 오늘 종가 (실패해도 오늘 결과에는 영향 없음)
    try:
        sc = scorecard.grade(panel, OUT, day, live)
        if sc:
            for tab, g in sc["groups"].items():
                a = g.get("전체") or {}
                log("score", f"{sc['signal_date']} {tab} {a.get('n')}종목 평균 {a.get('avg')}% (시장 {sc['bench']}%)")
    except Exception as e:
        log("score", f"채점 실패: {e}")

    # 1·2·3거래일 전 스윙·단타 신호 → 지금까지 결과 (각 탭의 '3일·2일·1일 전 신호' 목록)
    for tab in ("스윙", "단타"):
        for n in (1, 2, 3):
            try:
                lb = scorecard.lookback(panel, OUT, day, live, n=n, tab=tab)
                if lb:
                    log("score", f"{n}일 전({lb['signal_date']}) {tab} {lb['groups']['전체']['n']}종목 평균 {lb['groups']['전체']['avg']}% (시장 {lb['bench']}%)")
            except Exception as e:
                log("score", f"{n}일 전 {tab} 결과 실패: {e}")

    # 과거 검증은 일주일에 한 번만 다시 계산 (실패해도 오늘 결과에는 영향 없음)
    if not live and backtest.needs_update():
        try:
            backtest.main()
        except Exception as e:
            log("bt", f"과거 검증 실패: {e}")

    # 분석하는 동안 저장소에 다른 수정이 올라왔으면 최신 상태로 맞춘 뒤, 이번 결과(docs/data)를 그 위에 덮어쓴다.
    # (같은 데이터 파일을 두 실행이 동시에 고쳐도 충돌 없이 '나중 결과'가 남도록)
    if os.environ.get("GITHUB_ACTIONS"):
        import shutil
        import subprocess
        import tempfile
        keep = tempfile.mkdtemp()
        shutil.copytree(OUT, os.path.join(keep, "data"))
        for cmd in (["git", "fetch", "origin", "main"], ["git", "reset", "--hard", "origin/main"]):
            r = subprocess.run(cmd, capture_output=True, text=True)
            log("git", " ".join(cmd[1:3]) + ": " + (r.stdout or r.stderr).strip()[-150:])
        shutil.rmtree(OUT, ignore_errors=True)
        shutil.copytree(os.path.join(keep, "data"), OUT)


if __name__ == "__main__":
    main()
