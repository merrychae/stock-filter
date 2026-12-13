"""종목필터 설정값. 숫자를 바꾸면 필터 기준이 바뀝니다."""

# ── 공통 ─────────────────────────────────────────
LOOKBACK_DAYS = 61          # 이동평균(60일) 계산용 영업일 수
MIN_VALUE_WON = 30e8        # 당일 거래대금 하한 (30억)
EXCLUDE_NAME_KEYWORDS = ["스팩", "리츠"]
MAX_FLOW_CANDIDATES = 80    # 수급(외국인·기관)을 조회할 최대 종목 수

# ── 단타 ─────────────────────────────────────────
SCALP_TURNOVER_X = 3.0      # 거래대금이 20일 평균의 몇 배 이상
SCALP_CHG_MIN = 5.0         # 당일 등락률 하한(%)
SCALP_CHG_MAX = 25.0        # 당일 등락률 상한(%)
SCALP_CLV_MIN = 0.6         # 고가권 마감: (종가-저가)/(고가-저가)
SCALP_MIN_SCORE = 4         # 5개 조건 중 몇 개 이상이면 단타 후보

# ── 스윙 ─────────────────────────────────────────
SWING_FLOW_DAYS = 20        # 수급 확인 기간(영업일)
SWING_BUY_DAY_RATIO = 0.6   # 외국인+기관 순매수일 비율 하한
SWING_MAX_DISPARITY = 20.0  # 20일선 대비 최대 이격(%)
SWING_MIN_DISPARITY = 0.0   # 20일선 위에 있어야 함

# ── AI 시나리오 ──────────────────────────────────
SCENARIO_MAX = 12           # AI 분석할 최대 종목 수 (비용 조절)
SCENARIO_MODEL = "claude-haiku-5-5"
NEWS_PER_STOCK = 5

# ── 관심 종목 (필터 통과와 상관없이 매일 점수 계산) ──
WATCHLIST = ["005930", "000660"]  # 삼성전자, SK하이닉스
