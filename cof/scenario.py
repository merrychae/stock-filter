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


def rule_score(s, use_news=True):
    """상승 점수 (규칙 기반). 백테스트에서는 과거 뉴스를 알 수 없어 use_news=False."""
    f = s["flow"]
    up = 50
    up += 10 if f["both_today"] > 0 else -10
    up += 10 if f["both_cum"] > 0 else -10
    up += 5 if s["clv"] >= C.SCALP_CLV_MIN else -5
    up -= 10 if (s["disparity"] or 0) > 15 else 0
    if use_news:
        up -= 10 if not s.get("news") else 0
    return max(10, min(90, up))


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
        "summary": "AI 키가 없어 규칙 기반으로 만든 요약입니다.",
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
    data["up"] = int(max(0, min(100, int(data.get("up", 50)))))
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
