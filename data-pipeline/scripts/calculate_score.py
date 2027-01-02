"""28개 지표의 현재값을 기준선과 비교해 과열도 스코어를 계산하고 daily_score/indicator_values에 저장.

기준선(threshold)은 이제 전부 리서치/논리 기반의 고정값이다
(config/indicator_thresholds.py의 INDICATOR_THRESHOLDS). 원래는 과거 데이터의
상위/하위 N% 지점(percentile)을 기준선으로 썼는데, 그러려면 지표별로 최소
표본 수가 쌓일 때까지 기준선 자체가 계속 흔들리는 문제가 있었다. 기준값을
조정하고 싶으면 이 파일이 아니라 indicator_thresholds.py만 고치면 된다.

kospi_high_gap은 주로 0 이하 값을 가지는 지표라 (현재값/기준선)*100 공식을 그대로
쓸 수 없어서, floor 와 kink 를 둔 피스와이즈로 매핑한다. floor·kink는
둘 다 indicator_thresholds.py의 고정값이다 — 예전엔 floor를 kospi_close_raw
히스토리에서 매일 다시 계산했지만, 지금은 다른 지표들과 같은 고정 임계값 철학을
따른다.

vkospi/usdkrw_volatility는 다른 지표와 반대 방향이다 — 값이 낮을수록(시장이
방심할수록) 과열 신호다. INDICATOR_THRESHOLDS에 "direction": "low"가 있으면
현재값이 기준선 이하일 때 Hit, progress = threshold/current*100 (낮을수록
progress가 커짐)으로 계산한다. 나머지 지표는 기본값인 "high" 방향(현재값이
기준선 이상일 때 Hit)을 쓴다.

dcinside_post_count/news_sentiment는 현재값이 음수로 나올 수 있는 감성 점수류
지표다. current/threshold*100 공식을 그대로 쓰면 음수 현재값이 음수 progress를
만들어 화면에 "-12%"처럼 어색하게 표시되므로, 이 두 지표는 현재값이 음수면
그냥 progress=0으로 바닥 처리한다(NEGATIVE_CURRENT_CLAMP_SLUGS).

Progress는 두 가지 버전을 함께 다룬다:
- 원본(raw) Progress: 100%를 넘거나 음수여도 그대로 둔 값. "기준선을 몇 % 초과했는지"
  같은 상세 정보를 보여줘야 하는 indicator_values.normalized_score에 저장한다.
- 캡핑(capped) Progress: 0~100% 범위로 자른 값(min(max(x, 0), 100)). 지표 하나가
  100%를 크게 초과해 종합 스코어를 왜곡하지 않도록, daily_score.score(아래
  설명하는 가중 평균)는 이 캡핑된 값들로 계산한다.

기준선이 전부 고정값이 되면서 "히스토리가 부족해 기준선을 못 정하는" 경우는
cumulative_average 지표(아래)를 빼면 더 이상 없다. 유일하게 남는 예외 상황은
"이 지표에 값이 아예 한 건도 없는" 경우(예: 새 지표를 막 추가했는데 fetch
스크립트가 아직 한 번도 안 돈 경우)뿐이고, 이때는 그 지표만 daily_score
가중 평균에서 완전히 제외한다(no_value, 아래 설명).

cumulative_average 지표는 고정 기준선을 쓰지 않는다. youtube_finance_search_views 는
"오늘 값을 포함한 지금까지의 전체 평균", window 가 있는 지표(youtube_stock_shorts 30 · 네이버 검색지수 셋
naver_search_trend · luxury_consumption_index · fine_dining_search_index 90 — 2026-10-16)는 "오늘 포함 최근 N개
평균"을 매일 다시 계산해 그날의 기준선으로 쓴다(compute_threshold의 "cumulative_average" 분기). 표본이 1개(오늘 하루)뿐이면
평균=오늘 값이 되어 progress가 100%로 나오는데, 이는 데이터 부족으로 판단을
보류하는 게 아니라 의도된 동작이다 — 데이터가 쌓일수록 평균이 더 많은 날짜를
반영하며 비교 기준이 자연스럽게 안정되기 때문이다.

daily_score.score("햇쩨 지수")는 지표별 capped_progress의 가중 평균을 낸 뒤
(Σ(weight_i × capped_progress_i) / Σ(weight_i)), 그 원점수를 SCORE_DISPLAY_ANCHORS로
한 번 더 매핑한 값이다. 매핑을 두는 이유는 그 상수 주석에 적어 뒀다 — 요약하면 서로
무상관인 26개 지표의 평균은 산술적으로 가운데로 모여서, 코스피가 세 배가 되는 동안에도
초고온이 하루도 안 나왔기 때문이다. 순위를 보존하는 단조 변환이라 지표 간 상대 판단은
그대로다.
단, "데이터가 아예 없는" 지표는 가중 평균에서 완전히 제외한다(분모의 weight
합계에도 포함하지 않음) — get_latest_value가 InsufficientHistoryError를
던지는 no_value 케이스가 이 경우다.

stage(저온/상온/고온/초고온)는 이 가중 평균 점수 자체를 4구간으로 나눠 정한다
(stage_for_score) — 초고온 지표 개수로 정하지 않는다. 개수는 화면의 배지·히어로
문장용으로 계속 세지만, stage 산정에는 관여하지 않는다.

**화면에 적는 "기준선"은 진행률 100이 아니라 초고온 진입선(진행률 75)이다.**
INDICATOR_THRESHOLDS의 threshold는 진행률 100을 맞추는 매핑 상한이고, 카드가
보여줄 기준선은 raw_at_progress(slug, HOT_ZONE, ...)로 되돌려 details.hot_threshold에
저장한다. 이렇게 해야 "기준선을 넘었다"와 "초고온 배지가 켜졌다"가 같은 뜻이 된다 —
예전엔 배지가 75에서 켜지는데 카드엔 100 지점을 기준선으로 적어서, 기준선에 못 미친
지표에 배지가 붙었다(2026-07-22 기준 3개).
"""

from __future__ import annotations

import os
import statistics
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from common.js_round import js_round  # noqa: E402
from common.supabase_client import get_client  # noqa: E402
from common.timeutil import today_kst  # noqa: E402
from config.indicator_thresholds import (  # noqa: E402
    INDICATOR_THRESHOLDS,
    NEGATIVE_CURRENT_CLAMP_SLUGS,
)
from config.indicator_weights import INDICATOR_WEIGHTS, RETIRED_WITHOUT_COLLECTOR  # noqa: E402

# 실물–증시 괴리 = "실물 경제와 증시 중 누가 더 강한가"(양방향 게이지). 두 축을 각자
# '역대 백분위'(0~100, 자기 역사에서 어느 지점만큼 강한가)로 만들어 공정하게 비교한다.
# 서로 다른 척도(심리지수 vs 낙폭%)를 그냥 빼면 불공정해서, 백분위로 통일했다.
#
# 백분위 매핑은 DB 히스토리가 짧아(코스피 종가 1년) 실시간 계산이 불가능하므로, 장기
# 실측 분위수를 앵커 상수로 박아 구간 선형보간한다(다른 지표들의 fixed-threshold 철학과 동일).
CCSI_SLUG = "consumer_sentiment_index"
# CCSI 역대 분위수(2008~2026 216개월 실측): p10~p90. 값→백분위 보간용.
CCSI_PCTILE_ANCHORS = [(90.0, 10), (98.0, 25), (102.0, 50), (107.0, 75), (112.0, 90)]
# 코스피 전고점 대비 낙폭(%) 역대 분위수(10년 실측). 낙폭이 얕을수록(0에 가까울수록) 증시 강함.
KOSPI_DD_PCTILE_ANCHORS = [(-25.9, 10), (-21.6, 25), (-15.1, 50), (-3.4, 75), (-0.4, 90)]
# 괴리 lead(증시%ile − 실물%ile) 눈금 — 눈금을 왜 이렇게 폈는지는 main 의 괴리 override 주석.
# backfill_scores·recompute_score_history 도 lead_progress 를 가져다 쓴다. main 안 지역 상수였을
# 땐 둘이 손으로 베껴야 했고, 2026-07-23 max(0, lead) 를 걷어낼 때 backfill 만 옛 공식에 남았다.
LEAD_FLOOR, LEAD_CEIL = -75.0, 45.0
NEUTRAL_PROGRESS = 50.0  # 값이 아예 없는 지표(no_value)를 표에 표시할 때 쓰는 자리표시자

# 종합점수 표시 눈금 — 가중평균 원점수를 '역대 백분위' 앵커로 펴서 보여준다.
#
# 왜 필요한가: 26개 지표는 서로 거의 무상관이다(지표 쌍 평균 Spearman +0.038). 각자 자기
# 최고치를 전부 다른 날 찍기 때문에, 가중평균은 산술적으로 가운데로 모인다 — 모두가 동시에
# 최고치라면 97.8이 나오지만 1년 실측 최고는 68.6이었고 **초고온(75+)이 단 하루도 없었다**
# (코스피가 세 배가 되는 동안). 개별 눈금을 아무리 손봐도 이 압축은 안 풀린다.
#
# 그래서 원점수를 자기 분포의 백분위로 매핑한다. **순위를 100% 보존**하는 단조 변환이라
# 지표 간 상대 판단을 바꾸지 않고 눈금만 편다. 코드에 이미 있는 percentile_from_anchors 를
# 그대로 쓴다(CCSI·낙폭 축과 같은 패턴).
#
# **앵커는 '이 해의 백분위'가 아니라 '원점수의 절대 수준'에 건다.** 처음엔 실측 분위수로
# 잡았는데(p5→12, p25→33 …), 표본이 코스피가 세 배가 된 해라 그 해의 하위 5%가 곧 표시
# 12점이 됐다. 그런데 그 시점의 시장은 전년 대비 +117%, 버핏지수 199%로 절대 기준으론
# 전혀 차갑지 않다 — 폭락 직후인 2026-07-23이 6.16점으로 찍혔고, 그건 눈금이 표본에
# 갇혔다는 뜻이다. 개별 지표의 floor 를 아무리 고쳐도 과거 구간이 같이 올라가 백분위
# 위치가 그대로라 안 풀린다(31.6 → 34.2로 2.6점 움직였을 뿐이다).
#
# 원점수 자체는 이미 절대 척도다(모든 지표가 0이면 0, 다 최대면 100). 거기에 직접 앵커를
# 걸면 "이 해가 유난했다"가 점수에 그대로 남는다 — 실제로 이 표본에서 저온은 거의 안 나오고
# 중앙값이 53이다.
#
# 이 눈금에서 2025-07~2026-08 구간은: 고점 기간 최고치 86/95/87(세 고점 모두 75 이상),
# 저점 41/40/26, 폭락 직후 오늘 24, 중앙 52, 국면 비중 저온 2% · 상온 48% · 고온 31% ·
# 초고온 20%. (2026-08-06 재측정. 검사 3 가중치를 반영한 백테스트 원점수 기준이라, 예전에
# 적혀 있던 79/88/86 · 저점 47/45/35 · 상온 37/고온 44/초고온 19 와는 다르다.)
#
# ⚠️ **아래 두 줄은 2026-08-01 재측정에서 깨졌다. 표본이 늘어난 결과다.**
#   (1) 예전엔 "향후 90일 최대낙폭이 4분위에서 −1.1 / −2.3 / −2.9 / −4.3%로 단조롭게
#       나빠진다"고 적혀 있었다. 07-22 이후 코스피가 5,594(전고점 −38.6%)까지 더 빠진
#       구간이 표본에 들어오자 **단조성이 사라졌다** — 실측 −2.3 / −1.7 / −2.7 / −15.4 로
#       Q1~Q3 이 구분되지 않고 Q4 에서만 절벽이 생긴다. 십분위로 보면 1~8 분위가
#       −0.8~−4.4% 에서 순서 없이 섞이고 9분위 −13.2 · 10분위 −26.1 이다.
#       **연속 온도계가 아니라 상위 20% 경보기로 읽어야 한다.**
#       게다가 이 Q4 효과는 2026-06 고점의 향후 90일 창(04-01~06-30, 61일)을 빼면
#       순위상관이 −0.311 → −0.005 로 사라진다. 사건 하나에 얹혀 있다는 뜻이라,
#       사이클이 하나 더 쌓이기 전에는 "낙폭을 예측한다"고 쓰지 말 것.
#   (2) 예전엔 "저온(25 미만)은 사실상 안 나온다"고 적혀 있었는데 지금은 4.6% 나온다.
#       그리고 그 저온 구간의 향후 90일 낙폭 중앙이 **−14.2%** 로, 초고온(−19.9%)과 거의
#       구분되지 않았다 — 지수가 "차갑다"고 말한 날 뒤에 폭락이 이어졌다. 2026-08-01
#       가중치 재보정(indicator_weights.py 참고)이 이걸 −3.4% 로 고쳤다.
#
# ※ 앵커 x값은 backtest/absolute.py 의 C안에서 **일괄 −1** 한 것이다(2026-08-06. 그 전엔
#   −2 였다). 백테스트의 원점수는 표본이 짧은 지표들을 관측 평균 **상수**로 놓아 추정한
#   값이라 실제보다 높게 나오는데, 그 편의만큼 x축을 내려 운영 원점수 눈금으로 옮긴다.
#
#   처음 −2 는 2026-07 에 **하루치(n=1)** 로 잰 −2.23(추정 34.15 vs 실측 31.92)이었다.
#   가중치가 검사 3(2026-08-01)에서 바뀌고 백테스트가 그걸 따라간 뒤 다시 쟀다(12거래일):
#
#       검사 2 가중치로 재현   +2.84 (중앙 +2.51)  ← 원래의 −2.23 이 재현된다
#       현행 가중치            +1.53 (중앙 +1.02)  ← 창을 19일로 넓히면 +0.88
#
#   즉 편의가 준 건 옛 측정이 틀려서가 아니라 백테스트가 현행 가중치를 쓰게 되면서
#   추정치가 내려갔기 때문이다. 뜯어보면 총편의 1.53 = 단기 상수 가정 1.24(std 1.76)
#   + 장기 축 눈금차 0.29(std 0.07)로, 흔들리는 몫은 전부 상수 가정에서 나온다.
#
#   ⚠️ **이 편의는 상수가 아니다.** 일자별로 −3.3~+5.9 까지 흔들린다 — 표본이 짧은 지표가
#   그날 자기 평균에서 얼마나 벗어났느냐에 딸려 있다. 스칼라 하나로 잡을 수 있는 양이
#   아니고, 표본 창도 12~19일로 짧으며 **전부 폭락 구간 안**이다. 근본 해결은 히스토리가
#   쌓인 뒤 상수 가정 자체를 걷어내는 것이고(2026-10 재보정 예정), 그때 이 보정은 없어진다.
#
# 백분위 방식이 아니므로 **표본이 바뀌어도 앵커를 다시 뽑을 필요가 없다** — 원점수 분포가
# 옮겨가면 점수가 그만큼 움직이는 게 맞다. 다만 지표 구성·가중치를 크게 바꾸면 원점수의
# 뜻이 달라지므로 그때는 backtest/absolute.py 로 다시 확인할 것.
SCORE_DISPLAY_ANCHORS = [
    (15.0, 0), (33.0, 31), (45.0, 50), (55.0, 72), (62.0, 86), (69.0, 96), (79.0, 100),
]
# 초고온 진입선(진행률 75) = 화면이 "기준선"으로 부르는 지점.
#
# 예전엔 진행률 100 지점을 기준선으로 표시하면서 배지는 75에서 켰다. 그래서 "기준선
# 0.14배 이상"이라고 적힌 카드가 0.11배에서 HIT 배지를 달았다 — 세 지표가 동시에
# 그랬다. 이제 카드에 적는 기준선 자체를 초고온 진입선으로 바꿔(raw_at_progress),
# "기준선을 넘었다 = 초고온 배지가 켜졌다"가 항상 같은 뜻이 되게 한다.
HOT_ZONE = 75.0

INDICATOR_ORDER = list(INDICATOR_THRESHOLDS.keys())


class InsufficientHistoryError(Exception):
    """지표에 값이 아예 한 건도 없을 때(no_value) 발생."""


def get_indicator(client, slug: str) -> tuple[str, str, float]:
    result = (
        client.table("indicators").select("id,name,weight").eq("slug", slug).execute()
    )
    if not result.data:
        raise RuntimeError(
            f"indicator '{slug}'가 존재하지 않습니다. 해당 fetch 스크립트를 먼저 실행하세요."
        )
    row = result.data[0]
    # 가중치는 코드(config/indicator_weights.py)가 소스 오브 트루스 — DB weight는 폴백.
    db_weight = float(row["weight"]) if row.get("weight") is not None else 1.0
    weight = INDICATOR_WEIGHTS.get(slug, db_weight)

    # DB 값이 코드와 다르면 코드값으로 맞춰 둔다. 점수 계산에는 이미 코드값을 쓰므로
    # 결과가 달라지진 않지만, SQL로 직접 들여다볼 때 낡은 숫자를 보고 판단하는 걸 막는다
    # (2026-07-23 기준 25개 중 13개가 어긋나 있었다 — 예탁금 DB 1.0 vs 코드 3.0 등).
    if slug in INDICATOR_WEIGHTS and abs(db_weight - weight) > 1e-9:
        client.table("indicators").update({"weight": weight}).eq("id", row["id"]).execute()
        print(f"[동기화] '{slug}' weight {db_weight:g} → {weight:g} (코드 기준)")

    return row["id"], row["name"], weight


def hide_retired(client) -> list[str]:
    """수집기가 돌지 않는 내린 지표의 공개를 내린다(config.indicator_weights.RETIRED_WITHOUT_COLLECTOR).

    화면의 개수 · 구간 목록과 오늘의 요약 재료가 indicators.is_public 을 본다. 내린 지표는 보통 수집기가 그 칸을 내리는데,
    원천이 막힌 지표는 수집기를 돌릴 수가 없어 여기서 내린다. 이미 내려가 있으면 아무것도 쓰지 않는다. 반환: 이번에 내린 slug.
    """
    if not RETIRED_WITHOUT_COLLECTOR:
        return []
    rows = (
        client.table("indicators").select("id,slug,is_public").in_("slug", list(RETIRED_WITHOUT_COLLECTOR)).execute().data
        or []
    )
    hidden = []
    for row in rows:
        if row.get("is_public"):
            client.table("indicators").update({"is_public": False}).eq("id", row["id"]).execute()
            print(f"[동기화] '{row['slug']}' is_public True → False (내린 지표)")
            hidden.append(row["slug"])
    return hidden


def get_latest_value(client, indicator_id: str) -> tuple[str, float, dict]:
    """최신 행의 (날짜, 원값, details)를 돌려준다.

    details 를 같이 받아오는 이유: 뒤에서 relative_surge(거래대금)와 hot_threshold 병합에
    모두 필요한데, 따로 조회하면 지표마다 쿼리가 두 번씩 나간다.
    """
    result = (
        client.table("indicator_values")
        .select("date,raw_value,details")
        .eq("indicator_id", indicator_id)
        .order("date", desc=True)
        .limit(1)
        .execute()
    )
    if not result.data:
        raise InsufficientHistoryError(f"indicator_id={indicator_id}에 값이 아직 없습니다")
    row = result.data[0]
    return row["date"], float(row["raw_value"]), (row.get("details") or {})


def get_indicator_id_or_none(client, slug: str) -> str | None:
    result = client.table("indicators").select("id").eq("slug", slug).execute()
    if not result.data:
        return None
    return result.data[0]["id"]


def percentile_from_anchors(value: float, anchors: list[tuple[float, int]]) -> float:
    """값을 (값, 백분위) 앵커들로 구간 선형보간해 0~100 백분위로 만든다.

    앵커는 값 오름차순이어야 한다. 앵커 밖은 양끝 백분위로 클램프한다. 예: CCSI 앵커에서
    102(p50)와 107(p75) 사이의 105는 p50~p75를 선형보간해 ≈65가 된다.
    """
    if value <= anchors[0][0]:
        return float(anchors[0][1])
    if value >= anchors[-1][0]:
        return float(anchors[-1][1])
    for (v0, p0), (v1, p1) in zip(anchors, anchors[1:]):
        if v0 <= value <= v1:
            return p0 + (value - v0) / (v1 - v0) * (p1 - p0)
    return float(anchors[-1][1])  # 도달 불가(방어)


def lead_progress(lead: float) -> float:
    """괴리 lead(−75~+45)를 0~100 과열도로 편다. 캡핑 전 값이라 normalized_score 에 그대로 쓴다."""
    return (lead - LEAD_FLOOR) / (LEAD_CEIL - LEAD_FLOOR) * 100


def ccsi_real_strength(client) -> tuple[float, float] | None:
    """CCSI 최신값을 (실물강도 백분위 0~100, CCSI 원값)으로 돌려준다.

    강도 = CCSI가 역대에서 몇 %ile인가(높을수록 실물 심리 강함). 원값도 함께 주는 이유:
    카드 툴팁이 "CCSI 106.6 → 역대 68%ile" 처럼 실제 지수와 변환 근거를 같이 보여준다.
    CCSI 지표가 아직 없으면 None.

    최신 행은 행 날짜(그달 1일)가 공표보다 이르지만 공표 전엔 그 행이 아예 없어서, 라이브는 미래를 안 본다.
    지난 날짜로 다시 잴 땐 공표일부터 쓴다(common/indicator.usable_from).
    """
    ccsi_id = get_indicator_id_or_none(client, CCSI_SLUG)
    if ccsi_id is None:
        return None
    try:
        _, current, _ = get_latest_value(client, ccsi_id)
    except InsufficientHistoryError:
        return None
    return percentile_from_anchors(current, CCSI_PCTILE_ANCHORS), current


def kospi_market_strength(client) -> tuple[float, float] | None:
    """코스피 전고점 대비 낙폭을 (증시강세 백분위 0~100, 낙폭 %)로 돌려준다.

    강세 = 낙폭이 역대에서 몇 %ile로 얕은가(전고점에 가까울수록 강함). kospi_high_gap의
    raw_value(전고점 대비 %)를 그대로 재사용한다 — 그 카드의 progress(피스와이즈)와는
    목적이 달라(여긴 역대 백분위) 별도 계산이다. 값이 없으면 None.
    """
    hg_id = get_indicator_id_or_none(client, "kospi_high_gap")
    if hg_id is None:
        return None
    try:
        _, gap, _ = get_latest_value(client, hg_id)  # 전고점 대비 % (음수)
    except InsufficientHistoryError:
        return None
    return percentile_from_anchors(gap, KOSPI_DD_PCTILE_ANCHORS), gap


def get_all_values(client, indicator_id: str, last: int | None = None) -> list[float]:
    """원값 전부(last 를 주면 최근 last 개). 전부일 땐 날짜 차례로 1,000행씩 잇는다 — 한 번에 읽으면 PostgREST 1,000행 상한에서 조용히 잘린다."""
    q = lambda: client.table("indicator_values").select("raw_value").eq("indicator_id", indicator_id)  # noqa: E731
    if last:
        return [float(r["raw_value"]) for r in q().order("date", desc=True).limit(last).execute().data]
    out: list[float] = []
    start = 0
    while True:
        page = q().order("date").range(start, start + 999).execute().data or []
        out += [float(r["raw_value"]) for r in page]
        if len(page) < 1000:
            return out
        start += 1000


def compute_threshold(client, indicator_id: str, config: dict) -> float:
    if config["kind"] == "fixed":
        return config["threshold"]

    # cumulative_average (유튜브 조회수 · 쇼츠 · 네이버 검색지수 셋): 오늘 값을 포함해
    # 지금까지 쌓인 전체 값의 평균을 매일 다시 계산해 그날의 기준선으로 삼는다.
    # 데이터가 1건(오늘)뿐이면 평균=오늘 값이라 progress가 항상 100%로 나오는데,
    # 이건 "판단을 보류"하는 게 아니라 의도된 결과다 — 데이터가 쌓일수록 평균이
    # 더 많은 날짜를 반영하며 자연스럽게 비교 기준이 안정된다. get_latest_value가
    # 이미 성공했다는 건 최소 1건은 있다는 뜻이라 표본이 몇 개든 그냥 계산한다.
    # window 가 있으면 최근 그만큼만 평균한다(주식 쇼츠 30 · 네이버 검색지수 셋 90 — '평소' = 최근 N일).
    values = get_all_values(client, indicator_id, config.get("window"))
    return statistics.mean(values)


def compute_progress(slug: str, current: float, threshold: float, config: dict) -> float:
    if slug == "kospi_high_gap":
        # 피스와이즈: kink~threshold(ceiling)를 75~100%(초고온 구간), floor~kink를 0~75%로
        # 균등 배분. 세 값은 전부 indicator_thresholds.py 에 있다 — 여기 숫자를 적어 두면
        # 눈금을 고칠 때마다 주석만 낡는다(실제로 −3/0/−30 인 채로 두 번 낡았다).
        floor = config["floor"]
        kink = config["kink"]
        if current >= kink:
            return 75.0 + (current - kink) / (threshold - kink) * 25.0
        return (current - floor) / (kink - floor) * 75.0
    if "floor" in config:
        # 일반 floor-ceiling(버핏 등): floor=0%, threshold(ceiling)=100% 선형.
        floor = config["floor"]
        return (current - floor) / (threshold - floor) * 100
    if "surge_map" in config:
        # cumulative_average(유튜브 · 쇼츠 · 네이버 셋): threshold=평균이라 current/threshold*100은 평균=100(정상)이
        # 돼 과열 척도로 안 맞는다. 평균 대비 급증(%)을 0~100 과열도로 매핑한다 — 평균(급증 0%)이
        # floor~ceil의 중앙(=상온), ceil에서 초고온. surge_map = {floor, ceil}(급증 % 단위).
        sm = config["surge_map"]
        surge = (current / threshold - 1) * 100 if threshold else 0.0
        return (surge - sm["floor"]) / (sm["ceil"] - sm["floor"]) * 100
    if slug in NEGATIVE_CURRENT_CLAMP_SLUGS and current < 0:
        return 0.0
    if config.get("direction") == "low":
        if current == 0:
            return 0.0
        return threshold / current * 100
    return current / threshold * 100


def raw_at_progress(
    slug: str, target: float, threshold: float, config: dict, avg_30d: float | None = None, level: float | None = None
) -> float | None:
    """progress가 target이 되는 원값(raw_value)을 거꾸로 구한다 — compute_progress의 역함수.

    카드에 적는 "기준선"을 초고온 진입선(target=HOT_ZONE)으로 바꾸기 위해 쓴다. 각 분기는
    compute_progress와 **같은 순서**여야 한다(특히 relative_surge는 main에서 나중에
    덮어쓰므로 여기서도 가장 먼저 본다).

    threshold가 매일 바뀌는 지표(youtube·예탁금의 누적평균, 거래대금의 30일 평균)도
    그날의 값으로 계산되므로 기준선이 자연히 같이 움직인다.
    """
    rs = config.get("relative_surge")
    if rs is not None:
        if not avg_30d:
            return None
        # 과열도는 급증률 눈금과 250일 백분위(level)를 섞은 값이다(relative_surge_progress) — 급증률만 되돌리면 진입선이 15% 낮게
        # 적혔다(10-12 322,750억 · 실제 372,600억). 그날 백분위에서 target 에 닿는 급증률 눈금을 구한다.
        need = target
        lw = config.get("level_weight")
        if lw and level is not None:
            need = (target - lw * float(level)) / (1 - lw)
            if need > 100:
                return None  # 급증률 눈금을 100 으로 잘라도 이 백분위에선 못 닿는다
            need = max(need, 0.0)
        surge = rs["floor"] + need / 100.0 * (rs["ceil"] - rs["floor"])
        return avg_30d * (1 + surge / 100.0)
    if slug == "kospi_high_gap":
        floor, kink = config["floor"], config["kink"]
        if target >= 75.0:
            return kink + (target - 75.0) / 25.0 * (threshold - kink)
        return floor + target / 75.0 * (kink - floor)
    if "floor" in config:
        return config["floor"] + target / 100.0 * (threshold - config["floor"])
    if "surge_map" in config:
        sm = config["surge_map"]
        surge = sm["floor"] + target / 100.0 * (sm["ceil"] - sm["floor"])
        return threshold * (1 + surge / 100.0)
    if config.get("direction") == "low":
        return threshold / (target / 100.0) if target else None
    return threshold * (target / 100.0)


def cap_progress(progress: float) -> float:
    return min(max(progress, 0.0), 100.0)


def relative_surge_progress(details: dict, config: dict) -> float | None:
    """거래대금(relative_surge) 과열도 — 캡핑 전. details 에 surge_pct 가 없으면 None.

    절대 거래대금 대신 "30일 평균 대비 %"(fetch가 details.surge_pct에 저장)로 잰다. 30일 상대만으로는
    1년에 걸쳐 5배가 되는 흐름이 안 보인다(사상 최고점 당일 41.9조인데 급증율 +2.3%라 과열도 25.6).
    details.level_pct(직전 250영업일 백분위)를 level_weight 만큼 섞어 '국면'을 되살린다.
    backfill_scores·recompute_score_history 도 이 함수를 쓴다 — 따로 베꼈을 땐 backfill 이 이 섞기를 빠뜨렸다.
    """
    rs = config["relative_surge"]
    surge = details.get("surge_pct")
    if surge is None:
        return None
    progress = (surge - rs["floor"]) / (rs["ceil"] - rs["floor"]) * 100
    lw = config.get("level_weight")
    level = details.get("level_pct")
    if lw and level is not None:
        progress = cap_progress(progress) * (1 - lw) + float(level) * lw
    return progress


def stage_for_score(score: float) -> str:
    s = js_round(score)  # 화면에 찍히는 정수로 가른다(app/ui.tsx stageForScore). 24.72 는 25℃ · 상온이다.
    if s < 25:
        return "저온"
    if s < 50:
        return "상온"
    if s < 75:
        return "고온"
    return "초고온"


def main() -> None:
    client = get_client()
    hide_retired(client)

    results = []
    for slug in INDICATOR_ORDER:
        config = INDICATOR_THRESHOLDS[slug]
        indicator_id, name, weight = get_indicator(client, slug)

        try:
            latest_date, current, latest_details = get_latest_value(client, indicator_id)
        except InsufficientHistoryError as e:
            print(f"[WARNING] '{slug}' 값이 아직 없어 가중 평균에서 제외됨: {e}")
            latest_date = today_kst().isoformat()
            latest_details = {}
            current = None
            threshold = None
            hot_threshold = None
            hit = False
            progress = NEUTRAL_PROGRESS
            capped_progress = NEUTRAL_PROGRESS
            no_value = True
        else:
            no_value = False
            threshold = compute_threshold(client, indicator_id, config)
            progress = compute_progress(slug, current, threshold, config)
            capped_progress = cap_progress(progress)

            avg_30d = None
            if config.get("relative_surge") is not None:
                # 절대 거래대금 대신 "30일 평균 대비 %" + 250영업일 백분위(relative_surge_progress).
                surge_progress = relative_surge_progress(latest_details, config)
                if surge_progress is not None:
                    progress = surge_progress
                    capped_progress = cap_progress(progress)
                    avg_30d = latest_details.get("avg_30d")

            # 카드에 적을 기준선 = 초고온 진입선. 이 값을 넘으면(direction=low면 밑돌면)
            # 정확히 그때 초고온 배지가 켜진다 — 표시와 판정이 같은 지점을 가리킨다.
            hot_threshold = raw_at_progress(slug, HOT_ZONE, threshold, config, avg_30d, latest_details.get("level_pct"))
            if avg_30d and hot_threshold is not None:
                threshold = round(hot_threshold, 2)  # 거래대금은 표시용 절대값도 이 선으로

            hit = capped_progress >= HOT_ZONE

        results.append(
            {
                "slug": slug,
                "name": name,
                "weight": weight,
                "indicator_id": indicator_id,
                "date": latest_date,
                "current": current,
                "threshold": threshold,
                "hot_threshold": hot_threshold,
                "base_details": latest_details,
                "hit": hit,
                "progress": progress,
                "capped_progress": capped_progress,
                "no_value": no_value,
            }
        )

    # 실물–증시 괴리: "실물 경제와 증시 중 누가 더 강한가"(양방향 게이지). 두 축을 각자
    # 역대 백분위(0~100)로 만들어 lead = 증시%ile − 실물%ile 을 낸다. lead>0 이면 증시가
    # 실물을 앞지른 것(거품 신호), lead<0 이면 실물이 앞선 것(건강).
    #
    # 2026-07-23 이전에는 기여를 max(0, lead)로 잘랐다 — "실물이 앞서는 건 과열이 아니다"는
    # 논리였는데, 그 결과 **1년의 54%가 과열도 0**이고 초고온이 단 하루도 없었다(최대 57.5).
    # 동행성은 +0.533으로 멀쩡한 지표인데 절반이 뭉개져 점수에 기여를 못 한 것이다. 이제
    # lead(-75~+45)를 그대로 0~100에 펴서, 실물이 크게 앞서면 '차갑다'로 읽히게 한다.
    # 카드는 여전히 lead의 부호로 "실물 X% 강세"↔"증시 X% 강세"를 양방향으로 보여준다.
    by_slug = {r["slug"]: r for r in results}
    sb = by_slug.get("small_business_crisis_index")
    hg = by_slug.get("kospi_high_gap")
    ccsi = ccsi_real_strength(client)
    mkt = kospi_market_strength(client)
    if sb and hg and not sb["no_value"] and ccsi is not None and mkt is not None:
        real_strength, ccsi_value = ccsi
        market_strength, gap_pct = mkt
        lead = market_strength - real_strength  # +면 증시 앞섬, −면 실물 앞섬
        sb["progress"] = lead_progress(lead)
        sb["capped_progress"] = cap_progress(sb["progress"])
        sb["hit"] = sb["capped_progress"] >= HOT_ZONE
        # 카드에 적을 기준선도 같은 척도로 되돌린다(진행률 75가 되는 lead 값).
        sb["hot_threshold"] = LEAD_FLOOR + HOT_ZONE / 100.0 * (LEAD_CEIL - LEAD_FLOOR)
        # 카드용: 두 축 백분위 + 방향(lead) + 원값(툴팁). 병합해 남의 키 보존.
        sb["extra_details"] = {
            "real_strength": round(real_strength, 1),
            "market_strength": round(market_strength, 1),
            "lead": round(lead, 1),  # 양수=증시 강세, 음수=실물 강세
            "ccsi_value": round(ccsi_value, 1),
            "kospi_gap": round(gap_pct, 1),
        }

    hit_count = sum(1 for r in results if r["hit"])
    weighted_results = [r for r in results if not r["no_value"]]
    weight_sum = sum(r["weight"] for r in weighted_results)
    raw_score = (
        sum(r["weight"] * r["capped_progress"] for r in weighted_results) / weight_sum
        if weight_sum > 0
        else 0.0
    )
    # 무상관 평균의 압축을 푼다 — SCORE_DISPLAY_ANCHORS 주석 참고. 순위 보존 단조 변환이라
    # 지표 간 순서는 그대로고 눈금만 펴진다.
    weighted_score = percentile_from_anchors(raw_score, SCORE_DISPLAY_ANCHORS)
    stage = stage_for_score(weighted_score)

    # 화면과 같은 말을 쓴다: '기준선'은 초고온 진입선(카드에 뜨는 값)이고, 진행률 100을
    # 맞추는 매핑 상한은 '상한(100)'으로 따로 적는다. 로그만 옛 이름을 쓰면 나중에 이
    # 표를 보고 임계값을 조정할 때 다시 같은 혼동이 생긴다.
    print(
        f"{'slug':22} {'weight':>7} {'현재값':>14} {'기준선(초고온)':>15} {'상한(100)':>14} "
        f"{'초고온':>6} {'Progress(원본)':>14} {'Progress(캡핑)':>14}"
    )
    for r in results:
        hot_mark = "O" if r["hit"] else "X"
        current_str = (
            f"{r['current']:>14.2f}" if r["current"] is not None else f"{'N/A':>14}"
        )
        hot_str = (
            f"{r['hot_threshold']:>15.2f}"
            if r.get("hot_threshold") is not None
            else f"{'N/A':>15}"
        )
        cap_str = (
            f"{r['threshold']:>14.2f}" if r["threshold"] is not None else f"{'N/A':>14}"
        )
        note = "  (값 없음 - 가중 평균에서 제외)" if r["no_value"] else ""
        print(
            f"{r['slug']:22} {r['weight']:>7.1f} {current_str} {hot_str} {cap_str} "
            f"{hot_mark:>6} {r['progress']:>13.1f}% {r['capped_progress']:>13.1f}%{note}"
        )
    print()
    excluded = [r["slug"] for r in results if r["no_value"]]
    print(
        f"[종합] 초고온: {hit_count}/{len(results)}, 원점수(가중평균): {raw_score:.2f} "
        f"→ 표시 점수: {weighted_score:.2f} (weight_sum: {weight_sum:.1f}), stage: {stage}"
        + (f", 제외됨: {', '.join(excluded)}" if excluded else "")
    )

    # 0에 눌린 지표는 "더 식어도 점수를 못 내리는" 상태다. 한둘이면 정상(순매도·비관처럼
    # 과열의 반대는 0이 맞다)이지만, 가중치 합이 커지면 종합점수가 구조적으로 위로만
    # 움직이게 된다. 눈금이 실제 분포와 어긋났다는 신호이기도 해서 매 실행 찍어 둔다.
    clamped = [r for r in weighted_results if r["capped_progress"] <= 0.0]
    if clamped:
        cw = sum(r["weight"] for r in clamped)
        print(
            f"[감시] 과열도 0으로 눌린 지표 {len(clamped)}개 · 가중치 {cw:.1f}/{weight_sum:.1f} "
            f"({cw / weight_sum * 100:.0f}%): " + ", ".join(r["slug"] for r in clamped)
        )

    for r in results:
        payload = {
            "normalized_score": round(r["progress"], 2),
            "threshold": round(r["threshold"], 2) if r["threshold"] is not None else None,
        }
        # details는 fetch 스크립트와 나눠 쓰는 칸이라 통째로 대입하면 남의 키가 날아간다
        # (2026-07-20 괴리 카드가 그렇게 비었다). 읽어온 기존 값 위에 내 키만 얹는다.
        merged = dict(r.get("base_details") or {})
        merged.update(r.get("extra_details") or {})
        if r.get("hot_threshold") is not None:
            merged["hot_threshold"] = round(r["hot_threshold"], 4)
        if merged:
            payload["details"] = merged
        client.table("indicator_values").update(payload).eq(
            "indicator_id", r["indicator_id"]
        ).eq("date", r["date"]).execute()
    print(f"[Supabase] indicator_values.normalized_score upsert 완료 ({len(results)}건, 원본 Progress 저장)")

    # ⚠️⚠️ **date.today() 를 쓰면 안 된다.** 러너가 UTC 라 09:00 KST **이전**에 끝나는
    #      아침 실행이 UTC 로는 아직 어제여서, 오늘 점수를 **어제 행에 덮어쓴다.**
    #      실측(2026-09-08): 최근 20일 중 14일의 행이 다음 날 아침 08:0x~08:4x KST 에
    #      갱신돼 있었다. 예를 들어 9월 5일 행에는 9월 6일 아침에 잰 값이 들어 있다.
    #      그래서 히어로의 '전일 대비' 배지가 재는 실제 간격이 10.8시간에서 37.3시간까지
    #      흔들렸다. common/timeutil.py 머리글이 바로 이 자리를 두고 today_kst() 를 쓰라고
    #      적어 두었는데 여기만 안 따랐다.
    today = today_kst().isoformat()
    now_utc = datetime.now(timezone.utc).isoformat()
    # prev_score(=덮어쓰기 직전 실행의 점수)를 여기서 함께 적던 것을 걷었다(칸은 migration_087 에서 지웠다). 화면에서
    # 그 값을 읽던 자리가 없어졌고, 남겨 두면 아무도 안 읽는 칸을 매 실행 채우게 된다.
    # 히어로 배지는 앞 '날짜' 행과 견준다(lib/data.ts 의 prevDay 주석에 근거를 적어 뒀다).
    payload = {
        "date": today,
        "score": round(weighted_score, 2),
        "stage": stage,
        "updated_at": now_utc,
    }
    client.table("daily_score").upsert(payload, on_conflict="date").execute()
    print(
        f"[Supabase] daily_score upsert 완료: date={today}, score={round(weighted_score, 2)}, "
        f"stage={stage}, updated_at={now_utc}"
    )
    warn_missing_summary(client, today)


def warn_missing_summary(client, today: str) -> None:
    """파이프라인 밖에서 돌려 오늘 행에 히어로 요약이 없으면 다시 쓰는 길을 알린다.

    요약이 없는 동안 화면은 앞 날 요약을 빌려 쓴다(lib/data.ts getLatestDailyScore) — 숫자는 오늘 것, 문장은 어제 것이라
    '오늘 20℃' 옆에 21℃ 가 선다. 파이프라인 안에서는 바로 다음 스텝(generate_daily_summary)이 30초 안에 채우니 이 틈이
    짧다. 손으로 돌릴 때는 그 스텝이 없어 다음 정기 실행까지 벌어진다 — 2026-10-08 04:27 KST 새 지표(주식 쇼츠) 편입 뒤
    점수를 다시 계산해 10-08 행이 요약 없이 생겼고, 아침 실행이 채울 때까지 다섯 시간을 어긋났다.
    요약은 로컬에서 쓰지 않는다(토큰이 없어 조용히 API 로 간다 · common/llm_client.py) — 러너의 수동 워크플로로 쓴다.
    """
    if os.environ.get("GITHUB_ACTIONS"):
        return
    rows = client.table("daily_score").select("ai_summary").eq("date", today).limit(1).execute().data or []
    if rows and (rows[0].get("ai_summary") or "").strip():
        return
    print(
        f"[주의] {today} 행에 히어로 요약이 없습니다. 화면은 앞 날 요약을 빌려 써 숫자와 문장이 어긋납니다.\n"
        "       러너에서 요약을 다시 쓰세요: gh workflow run narratives-rerun.yml -f what=summary"
    )


if __name__ == "__main__":
    main()
