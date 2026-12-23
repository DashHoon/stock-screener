"""배치 파이프라인 설정. 지표 파라미터는 전부 여기서만 바꾼다."""

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "batch" / "data"
CACHE_DIR = DATA_DIR / "cache"
OHLCV_CACHE_DIR = CACHE_DIR / "ohlcv"
STOCKS_CACHE = CACHE_DIR / "stocks.parquet"

# 산출물은 웹 빌드가 읽는다
OUTPUT_DIR = ROOT / "web" / "public" / "data"
SIGNALS_DIR = OUTPUT_DIR / "signals"
THEMES_JSON = SIGNALS_DIR / "themes.json"
CHART_DIR = OUTPUT_DIR / "chart"

# --- 수집 ---
# 종목 일봉은 공공 API 일자별 시세로 HISTORY_BARS(아래)만큼만 받는다.
# BACKFILL_YEARS는 이제 지수(KS11/KQ11) 일봉과 옛 스크립트만 쓴다.
BACKFILL_YEARS = 10
MIN_ROWS_FOR_INDICATORS = 60  # 이보다 짧은 종목(신규상장 등)은 지표 계산 스킵
HALT_ZERO_VOLUME_BARS = 5     # 최근 이만큼 연달아 거래량 0이면 거래정지로 본다

# --- 테마 (batch/themes.py) --- 시가총액 하한, 억원
THEME_CAP_IN = 1000           # 이 이상이면 편입
THEME_CAP_OUT = 800           # 편입된 종목은 이 아래로 내려가야 빠진다
THEME_MAX_WEIGHT = 0.25  # 테마 등락률에서 한 종목이 차지하는 비중의 상한
# 직전 편입 종목. 캐시 디렉터리에 둬야 Actions 회차 사이에 이어진다
THEME_STATE = CACHE_DIR / "themes_state.json"

# --- RSI ---
RSI_PERIOD = 14
RSI_OVERBOUGHT = 70
RSI_OVERSOLD = 30

# --- MACD ---
MACD_FAST = 12
MACD_SLOW = 26
MACD_SIGNAL = 9

# --- 볼린저밴드 ---
# 이격도 = 종가 / N일 이동평균 * 100. 100이면 이평선 위에 딱 붙어 있다는 뜻.
# 20일(단기)·60일(중기)이 국내에서 가장 많이 쓰인다. 5·120은 차트 표시용.
DISPARITY_MAS = (5, 20, 60, 120)
DISPARITY_SEARCH_MAS = (20, 60)   # 검색에 노출하는 것 (latest.json에 싣는다)

# 이격도 과열/침체 시그널 임계값. 교과서에 흔한 105/95는 국내 개별주에서
# 20% 넘게 걸려 스크리닝이 안 된다(실측). RSI 70/30이 약 5% 걸리는 것에
# 맞춰 잡았다 — 600종목 22만 봉 기준:
#   20일 ≥115 4.9% / ≤85 4.0%,  60일 ≥130 4.6% / ≤75 5.2%
# 60일이 훨씬 넓은 건 추세가 붙은 종목이 60일선에서 오래 떨어져 있기 때문이다.
DISPARITY_BANDS = {20: (115.0, 85.0), 60: (130.0, 75.0)}

# 그물차트 — 국내 관행(네이버·HTS)인 (시작 5, 간격 5, 개수 20)을 쓴다.
# 단순이동평균 5·10·…·100일 스무 개.
#
# 2026-08-25 변경. 처음에는 Guppy 원안(EMA 3~60, 12개)으로 만들었는데,
# 같은 종목을 네이버에서 보면 그물이 훨씬 넓게 퍼져 모양이 아예 달랐다
# (삼성전자 마지막 봉 퍼짐 14,945원 vs 42,633원). 이름이 같은데 그림이
# 다르면 이 앱이 틀린 것처럼 읽힌다.
#
# 종가가 스무 선 위에 다 있으면 정배열, 다 아래면 역배열.
# 이벤트가 아니라 상태다 — 실측 정배열 17.8%, 역배열 25.9% (349종목 13.7만 봉).
GMMA_START, GMMA_STEP, GMMA_COUNT = 5, 5, 20
GMMA_PERIODS = tuple(GMMA_START + GMMA_STEP * i for i in range(GMMA_COUNT))
GMMA_SHORT = GMMA_PERIODS[: GMMA_COUNT // 2]   # 5~50, 화면에서 한 색
GMMA_LONG = GMMA_PERIODS[GMMA_COUNT // 2 :]    # 55~100
GMMA_MIN_BARS = GMMA_PERIODS[-1]  # 가장 긴 선이 자리를 잡기 전에는 판정하지 않는다

BB_PERIOD = 20
BB_STD = 2
BB_SQUEEZE_WINDOW = 120     # 밴드폭이 최근 N일 최저 수준이면 스퀴즈

# --- 다이버전스 ---
PIVOT_LEFT = 3              # 피벗 판정 좌측 lookback (bars)
PIVOT_RIGHT = 3             # 피벗 판정 우측 lookback (확정 지연)
DIV_MIN_BARS = 5            # 피벗 쌍 사이 최소 간격
DIV_MAX_BARS = 60           # 피벗 쌍 사이 최대 간격
DIV_RECENT_BARS = 3         # 마지막 N개 봉 안에서 확정된 다이버전스만 당일 플래그로 인정
# RSI 존 필터: bull형은 RSI 피벗 최솟값이 이 값 미만, bear형은 최댓값이 초과일 때만 유효.
# 전 종목 실측(2026-07-20): 중간 지대 잡음이 걸러져 히든 하락 7.5%→0.1%로 감소,
# 과매도권의 정상 상승 다이버전스는 4.3%→4.2%로 유지됨.
DIV_CHAIN_MIN = 3           # 이 개수 이상의 피벗이 이어지면 '연속 다이버전스'
DIV_RSI_BULL_ZONE = 40.0
DIV_RSI_BEAR_ZONE = 60.0

# --- 수정주가 ---
# 공공 API의 기준가(종가 - 전일 대비)로 계산한다 (batch/collector/daystore.adjust).

# --- 스윙(ZigZag) 구조 — 패턴 탐지 공통 기반 (2026-07-28 방법론 결정) ---
# 반전 임계 = max(k × ATR14, p% × 종가). 종목 변동성에 자동 적응해
# 잔파동이 스윙으로 잡히지 않는다. minor=단기 구조, major=장기 구조.
SWING_ATR_PERIOD = 14
SWING_MINOR_ATR_MULT = 2.0
SWING_MINOR_MIN_PCT = 3.0
SWING_MAJOR_ATR_MULT = 4.0
SWING_MAJOR_MIN_PCT = 6.0
SWING_TOUCH_ATR = 0.5       # 추세선 '터치' 인정 거리 (ATR 배수)
SWING_VIOL_ATR = 0.25       # 추세선 위반(잘못된 쪽 이탈) 허용 한도 (ATR 배수)

# --- 차트 패턴 (공통) ---
# 양 끝 포함 실제 구조 봉 수. 돌파 대기/표시용 선 연장은 구조에 포함하지 않는다.
PATTERN_MIN_BARS = 20
PATTERN_MAX_BARS = 200
PATTERN_TOUCH_GAP = 3
PATTERN_CONTAIN_MIN = 0.90
PATTERN_CLOSE_TOL_ATR = 0.25
PATTERN_WICK_VIOL_ATR = 1.0
PATTERN_BREAK_ATR = 0.5
PATTERN_STRONG_BREAK_ATR = 1.5

# --- 지지선·저항선 (batch/patterns/levels.py) ---
# 접점·돌파 거리는 패턴과 같은 값(SWING_TOUCH_ATR, PATTERN_BREAK_ATR)을 쓴다.
SR_LOOKBACK = 200           # 접점을 찾는 최근 봉 수
SR_MIN_TOUCHES = 2          # 선으로 인정할 최소 접점 수
SR_TOUCH_GAP = 10           # 접점 사이 최소 봉 수 (같은 자리에서 잔 흔들림은 1번)
SR_TOUCH_MAX_PCT = 3.0      # 접점 허용 거리 상한 %. 급등주는 ATR이 커져 다른 가격대가 뭉친다
SR_NEAR_ATR = 0.5           # '근접' 거리 (ATR 배수)
SR_CHART_MAX_PCT = 30.0     # 차트에 싣는 선의 최대 거리 %. 이보다 먼 선은 지금 볼 이유가 없다

# --- 차트 패턴 (쌍바닥/더블탑) ---
# 피벗 lookback·간격 상수는 스윙 이식(2026-07-28)으로 제거 — 간격은
# double.py의 DB_GAP(스케일별)이 대체한다.
PAT_TOL_PCT = 3.0           # 두 바닥(꼭대기)의 가격 유사 허용 오차 %
PAT_MIN_DEPTH_PCT = 5.0     # 넥라인이 바닥 대비 최소 이만큼 높아야 (잡음 제거)
PAT_BREAKOUT_WINDOW = 40    # 두 번째 바닥 확정 후 돌파를 기다리는 최대 봉 수

# --- 차트 패턴 (컵앤핸들) ---
CUP_MIN_LEN = 30            # 컵 길이(좌림→우림) 최소 봉 수 (~6주)
CUP_MAX_LEN = 180           # 최대 봉 수 (~9개월)
CUP_RIM_TOL_PCT = 6.0       # 좌우 림 높이 차 허용 %
CUP_MIN_DEPTH_PCT = 10.0    # 컵 깊이(림 대비) 최소 %
CUP_MAX_DEPTH_PCT = 50.0    # 최대 % (그 이상은 붕괴이지 컵이 아님)
CUP_BOTTOM_ZONE = (0.20, 0.80)  # 바닥 위치가 컵 구간의 이 비율 범위 안 (가운데)
CUP_ROUND_R2 = 0.55         # 종가의 2차 곡선 적합 R² 최소치 (U자 검증)
CUP_MIN_CURVE_GAIN = 0.20   # 포물선이 직선보다 이만큼은 잘 맞아야 (추세→컵 둔갑 방지)
# V자 배제: 바닥권(깊이 하위 15%) 체류 봉 비율. 포물선 U는 ~39%, 직선 V는 ~15%
CUP_FLAT_ZONE = 0.15
CUP_FLAT_FRAC = 0.20
HANDLE_FORMING_MIN_LEN = 3 # 확정된 우림 뒤 초기 핸들 관찰
HANDLE_MIN_LEN = 5          # 핸들 최소 봉 수 (우림 후 돌파까지 최소 대기)
HANDLE_MAX_LEN = 40         # 핸들·돌파 대기 최대 봉 수
HANDLE_MAX_DEPTH_FRAC = 0.5 # 핸들 저점이 컵 깊이의 상위 절반에 있어야 함

# --- 스크리너 기간 필터 ---
RECENT_MAX_BARS = 63        # '최근 발생' 추적 상한 (~3개월). 이보다 오래되면 생략

# --- 차트 산출 ---
# 서비스에는 일봉 최근 1년만 배포한다. 패턴과 지표 계산 정확도를 위해 원본 캐시는
# 10년을 유지하지만, 배포 산출물에는 싣지 않는다. 앱이 종목을 넘길 때마다 받는
# 파일이라 봉 수가 곧 전송량이고, Vercel 배포 저장소도 매일 같은 비율로 늘어난다.
# 2026-08-25: 앱이 일봉만 쓰기로 하면서 주봉·월봉 산출도 중단했다.
# A 200-bar pattern completed up to 63 bars ago must still fit the detail chart.
CHART_DAILY_BARS = PATTERN_MAX_BARS + RECENT_MAX_BARS

# 수집 창(거래일). 차트 1년 + 지표 예열분. 120일 이평·MACD(26) 지수이동평균이
# 차트 첫 봉에서 이미 안정돼 있도록 130봉을 앞에 더 받는다. 공공 API는 하루
# 1회 호출이라 창 전체(~390일)를 처음부터 받아도 일일 한도(1만 건)에 한참 못 미친다.
INDICATOR_WARMUP_BARS = 130
HISTORY_BARS = CHART_DAILY_BARS + INDICATOR_WARMUP_BARS

# 검색 결과 격자(바둑판)에 그릴 미니 차트. 종목당 별도 파일로 빼서 화면에 보이는
# 12개만 받는다. 종목 차트(93KB)를 12개 받으면 1.1MB라 페이지를 넘길 때마다 무겁다.
# 120봉(약 6개월)이면 플래그·삼각수렴·쌍바닥이 대부분 들어오고, 더 길면 뭉개진다.
CHART_MINI_BARS = 120

# 격자 기본 표시는 최근 20영업일 캔들이다. 라인 120봉과 둘 다 쓸 수 있게
# 한 파일에 같이 담는다 (캔들 20봉은 600바이트 — 파일이 2.0KB로 늘어난다).
CHART_MINI_CANDLES = 20
