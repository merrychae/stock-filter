"""AI 예상 시나리오. ANTHROPIC_API_KEY가 없으면 규칙 기반 요약으로 대신한다."""
import json
import os
import re

from . import config as C


def _eok(x):
    return f"{x / 1e8:+,.1f}억"


def facts(s):
    f = s["flow"]
    return {
        "재료": " / ".join(f"{n['date']} {n['title']}" for n in s.get("news", [])[:3]) or "직접 재료 기사 없음",
        "자금": (f"외국인 {f['days']}일 중 {f['foreign_buy_days']}일 순매수, 누적 {_eok(f['foreign_cum'])}, "
               f"당일 {_eok(f['foreign_today'])} · 기관 당일 {_eok(f['inst_today'])}, 누적 {_eok(f['inst_cum'])}"),
        "위치": (f"20일선 대비 {s['disparity']:+.1f}%, 거래대금 평소 {s['turnover_x']:.1f}배, "
               f"{'고가권 마감' if s['clv'] >= C.SCALP_CLV_MIN else '고가 대비 밀린 마감'}"),
    }


def _x(v, default):
    return default if v is None or v != v else v


def scalp_points(s):
    """단타 점수 (120거래일 검증으로 정한 규칙): 덜 오르고, 덜 이격되고, 기관이 꾸준히 산 종목이 나았다."""
    f = s["flow"]
    hi60 = (s["close"] / s["high60"] - 1) * 100 if s.get("high60") else 0
    return (30
            + 10 * (_x(s["chg"], 99) <= 12)          # 당일 +12% 이하 (과열 아님)
            + 10 * (_x(s["disparity"], 99) <= 12)    # 20일선 대비 +12% 이하
            + 10 * (f["inst_buy_days"] >= 10)        # 기관 20일 중 10일 이상 순매수
            + 10 * (hi60 <= -20))                    # 60일 고점보다 20% 이상 아래


def swing_points(s):
    """스윙 점수: 수급이 쌓인 종목이 '쉬는 날'(눌림) 들어간 경우가 나았다."""
    f = s["flow"]
    today_rel = f["both_today"] / s["value"] if s.get("value") else 1
    cum_rel = f["both_cum"] / s["avg_value20"] if s.get("avg_value20") else 9
    return (30
            + 10 * (_x(s["chg"], 99) <= 0)           # 당일 보합·하락 (눌림)
            + 10 * (_x(s["clv"], 1) < 0.6)           # 고가권 마감 아님
            + 10 * (today_rel < 0.09)                # 당일 외국인+기관 추격 매수 적음
            + 10 * (cum_rel < 2.8))                  # 누적 순매수가 과하지 않음


def rule_score(s, use_news=False):
    """상승 점수 30~70. 뉴스는 과거 검증이 안 돼 점수에 넣지 않는다 (use_news는 호환용)."""
    t = s.get("type", "")
    if t == "단타":
        return scalp_points(s)
    if t == "스윙":
        return swing_points(s)
    return max(scalp_points(s), swing_points(s))


def rule_based(s):
    fx = facts(s)
    up = rule_score(s)
    return {
        **fx,
        "up": up, "down": 100 - up,
        "up_scenario": ["거래대금 증가와 함께 상승 흐름 유지", f"60일 고가 {s['high60']:,.0f}원 재도전 가능성"],
        "up_invalid": "외국인·기관 매도 전환 시 무효",
        "down_scenario": ["재료 효과 소멸 시 차익 매물", f"20일선 {s['ma20']:,.0f}원까지 되돌림 가능성"],
        "down_confirm": "외국인·기관 동반 매도 시 하락 시나리오 확정",
        "summary": "상승 점수는 과거 120거래일 검증으로 정한 규칙 점수입니다. 확률이 아닙니다.",
        "ai": False,
    }


PROMPT = """너는 한국 주식 수급 분석 보조원이다. 아래 데이터만 근거로, 지어내지 말고 짧게 정리해라.
종목: {name}({ticker}) {sector} 등락률 {chg:+.1f}%
재료(뉴스 제목): {news}
자금: {money}
위치: {pos}
60일 고가 {high60:,.0f}원, 20일선 {ma20:,.0f}원

다음 JSON만 출력해라(설명 금지):
{{"up": 0~100 정수(상승 우위 점수), "down": 100-up,
 "재료": "한 문장", "자금": "한 문장", "위치": "한 문장",
 "up_scenario": ["3~4개 짧은 문장"], "up_invalid": "무효 조건 한 문장",
 "down_scenario": ["3~4개 짧은 문장"], "down_confirm": "확정 조건 한 문장",
 "summary": "핵심 한두 문장"}}
점수는 확률이 아니라 근거의 강약을 나타낸 점수다. 뉴스가 종목과 직접 관련 없으면 '직접 재료 없음'이라고 써라."""


def ai(s, client):
    fx = facts(s)
    msg = client.messages.create(
        model=C.SCENARIO_MODEL,
        max_tokens=900,
        messages=[{"role": "user", "content": PROMPT.format(
            name=s["name"], ticker=s["ticker"], sector=s["sector"], chg=s["chg"],
            news=fx["재료"], money=fx["자금"], pos=fx["위치"],
            high60=s["high60"], ma20=s["ma20"])}],
    )
    text = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")
    data = json.loads(re.search(r"\{.*\}", text, re.S).group(0))
    data["up"] = rule_score(s)  # 점수는 검증된 규칙으로 고정, AI는 문장만 작성
    data["down"] = 100 - data["up"]
    data["ai"] = True
    return data


def build(stocks, log):
    key = os.environ.get("ANTHROPIC_API_KEY")
    client = None
    if key:
        try:
            import anthropic
            client = anthropic.Anthropic(api_key=key)
        except Exception as e:
            log("ai", f"클라이언트 생성 실패: {e}")
    for i, s in enumerate(stocks):
        if client and i < C.SCENARIO_MAX:
            try:
                s["scenario"] = ai(s, client)
                log("ai", f"{s['name']} 분석 완료")
                continue
            except Exception as e:
                log("ai", f"{s['name']} AI 실패, 규칙 기반 대체: {e}")
        s["scenario"] = rule_based(s)
    return stocks
