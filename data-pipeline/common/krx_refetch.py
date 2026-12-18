"""KRX 아침 자료가 밀렸는지 가려낸다 — '아침 자료 다시 받기'(.github/workflows/krx-refetch.yml)의 판단부.

## 왜 있나

KRX Open API 는 전 거래일 자료를 08:00 KST 에 올리고(daily-update.yml 'KRX 공표 대기'), 아침 실행이 그때 받는다.
그런데 그 시각부터 한두 시간 답하지 않는 날이 있다 — 2026-12 에만 세 번이다(12-03 08:04~09:56 · 12-11 ~08:56 ·
12-18 08:00~09:18). 그런 날 아침 실행은 KRX 자료 없이 끝나고, 다음에 받는 것은 저녁 실행(17:10 KST)이다. 12-18 낮에
운영 표를 읽어 보니 비어 있던 것은 이랬다.

    거래대금 쏠림 · 코스피 거래대금      12-16 에 머묾(전날 12-17 치가 없다)
    종목 일별 종가(stock_price_daily)   12-16 — 종목 상세의 종가 선 · 테마 '3일 평균 거래대금'
    등락 이유의 등락률                  12-17 줄 40개가 전부 빈 채 — 국장 카더라 · 테마 상세 '등락의 이유'
    ETF 일별 자금 흐름 · 설정 환매       12-16

'다시 받기'는 KRX 가 돌아온 오전에 **밀린 것만** 다시 받고, **받은 것이 있을 때만** 점수 · 브리핑 문장 · 화면을 바꾼다.

## 무엇을 재나

행이 꽂힌 날짜가 아니라 **자료의 날짜**를 본다(check_freshness.py 와 같은 잣대 · latest_data_date).

    기대 날짜 = 오늘(KST)보다 앞선 가장 최근 KRX 개장일     ← 08:00 공표 뒤 아침 실행이 받았어야 하는 날
    밀렸다    = 대상의 최신 자료일이 기대 날짜보다 앞이다

평소 아침 실행은 이 날짜를 받는다 — 2026-11-12 ~ 12-17 의 자료일 스물여섯 개를 보면 지표마다 두세 개만 '다음 날
저녁'에 들어왔고(위 장애 날) 나머지는 전부 '다음 날 아침'이다(indicator_values.created_at). 금요일치는 토요일
아침에 들어오므로 일요일 · 월요일 아침의 기대 날짜도 금요일이고, 평소엔 이미 있다.

등락 이유의 등락률만 꼴이 다르다. 날짜가 아니라 **빈 줄 수**를 센다 — 오늘보다 앞선 가장 최근 줄들 가운데
change_rate 가 빈 줄(move_reason_rates_pending.py 와 같은 '어제 줄').

## 받은 것이 있을 때만 뒤를 돈다

밀린 대상의 스크립트를 돌린 뒤 같은 것을 다시 잰다. 자료일이 앞으로 갔거나 빈 줄이 줄었으면 받은 것이다.

    지표를 받았다   → 점수 다시 계산 → 브리핑 네 줄 다시 쓰기 → 홈
    종가를 받았다   → 국장 카더라 · 테마 목록/상세 · 종목 상세
    ETF 를 받았다   → ETF 목록/상세 · 배당

받은 것이 없으면(KRX 가 아직 그 날짜를 안 준다) 아무것도 안 바꾼다. 화면 사본은 비우기 전까지 그대로라
(lib/read-cache.ts) 안 바뀐 화면을 비우면 첫 줄 '업데이트' 라벨만 늦은 시각으로 바뀐다 — 그래서 묶음마다 그 표를
읽는 화면만 적는다(PATHS).

⚠️ 여기 없는 것: ETF 분배금(fetch_etf_dividends.py — 세이브로를 5분 넘게 묻는다) · 달 말일 스냅숏 · 종목 마스터
   (08:00 전에 돌아 원래 하루 늦은 값이다). 셋은 저녁 실행이 받는다.
⚠️ KRX 지표를 새로 만들면 TARGETS 에 더할 것. 빠져 있어도 저녁 실행이 받으니 조용히 틀리지는 않는다.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date, timedelta

from common.timeutil import krx_trading_days

PRICES = "prices"
INDICATORS = "indicators"
ETF = "etf"
# 묶음 — 워크플로가 도는 순서다(TARGETS 도 이 순서로 적는다). 묶음 이름이 곧 gained 의 스텝 출력 이름이다.
GROUPS = (PRICES, INDICATORS, ETF)

# 등락 이유 등락률 — 날짜가 아니라 빈 줄 수로 잰다(모듈 주석).
MOVE_REASON_RATES = "move_reason_rates"
MOVE_REASON_TABLE = "telegram_stock_move_reason"


@dataclass(frozen=True)
class Target:
    """다시 받을 수 있는 것 하나. kind 가 재는 법이다 — indicator(지표 slug) · table(표의 날짜 열) · rates(빈 줄 수)."""

    key: str
    label: str
    group: str
    script: str
    kind: str = "indicator"
    column: str = ""


# 순서가 곧 워크플로가 도는 순서다(krx-refetch.yml 의 스텝 순서와 같다 — tests/krx-refetch.test.ts 가 맞대 본다).
TARGETS: tuple[Target, ...] = (
    Target("stock_price_daily", "종목 일별 종가", PRICES, "fetch_krx_price_history.py", "table", "date"),
    Target(MOVE_REASON_RATES, "등락 이유 등락률", PRICES, "generate_move_reasons.py", "rates"),
    Target("buffett_index", "버핏 지수", INDICATORS, "fetch_buffett_index.py"),
    Target("turnover_concentration", "거래대금 쏠림", INDICATORS, "fetch_turnover_concentration.py"),
    Target("kospi_volume_surge", "코스피 거래대금", INDICATORS, "fetch_kospi_volume.py"),
    Target("vkospi", "VKOSPI", INDICATORS, "fetch_vkospi.py"),
    Target("put_call_ratio", "풋콜 비율", INDICATORS, "fetch_put_call_ratio.py"),
    Target("leverage_etf_volume", "레버리지 ETF 거래대금", INDICATORS, "fetch_leverage_etf_volume.py"),
    Target("kospi200_futures_oi_raw", "코스피200 선물 미결제", INDICATORS, "fetch_leverage_etf_volume.py"),
    Target("leverage_inverse_ratio", "레버리지 대 인버스", INDICATORS, "fetch_leverage_inverse.py"),
    Target("limit_up_breadth", "급등 종목 강도", INDICATORS, "fetch_limit_up_breadth.py"),
    Target("etf_flow_daily", "ETF 일별 자금 흐름", ETF, "fetch_etf_flows.py", "table", "trade_date"),
    Target("seohak_etf_daily", "국내 상장 미국 ETF 설정 · 환매", ETF, "fetch_seohak_etf.py", "table", "trade_date"),
)

# 묶음마다 그 표를 읽는 화면(모듈 주석 '받은 것이 있을 때만 뒤를 돈다'). 대괄호가 든 것은 라우트 패턴이다(scripts/revalidate.sh).
#   지표 · 점수  lib/data.ts 의 daily_score · indicator_values → 홈뿐이다(카더라 · ETF 는 야후 지수 종가만 읽는다)
#   종가 · 등락률 lib/kadera-why.ts · lib/theme-page.ts · lib/theme-trade.ts · lib/stock-page.ts
#   ETF          lib/etf-flow.ts · lib/etf-detail.ts · lib/etf-extras.ts · lib/dividend.ts(seohak_etf_daily)
PATHS: dict[str, tuple[str, ...]] = {
    PRICES: ("/kadera", "/theme", "/theme/[theme]", "/stock/[code]"),
    INDICATORS: ("/",),
    ETF: ("/etf", "/etf/[code]", "/dividend"),
}


@dataclass(frozen=True)
class Reading:
    """대상 하나를 잰 값. latest 는 최신 자료일(없으면 None), pending 은 등락률이 빈 줄 수(그 대상만)."""

    key: str
    latest: str | None
    pending: int
    behind: bool


def expected_date(today: date) -> str:
    """오늘보다 앞선 가장 최근 KRX 개장일 — 아침 실행이 받았어야 하는 자료일(모듈 주석)."""
    days = list(krx_trading_days(today - timedelta(days=21), today - timedelta(days=1)))
    if not days:  # 3주 내내 휴장인 일은 없다. 달력이 깨졌으면 조용히 넘어가지 않는다.
        raise ValueError(f"{today} 앞 3주에 KRX 개장일이 없습니다 — common/timeutil.KRX_HOLIDAYS 를 확인하세요")
    return days[-1].isoformat()


def judge(target: Target, latest: str | None, pending: int, expected: str) -> Reading:
    """잰 값에 '밀렸나'를 붙인다. 줄이 하나도 없는 대상도 밀린 것으로 본다(다시 받아 본다)."""
    if target.kind == "rates":
        return Reading(target.key, latest, pending, pending > 0)
    return Reading(target.key, latest, 0, latest is None or latest < expected)


def scripts_to_run(readings: list[Reading]) -> list[str]:
    """밀린 대상의 스크립트 — TARGETS 순서로, 겹치지 않게."""
    behind = {r.key for r in readings if r.behind}
    out: list[str] = []
    for t in TARGETS:
        if t.key in behind and t.script not in out:
            out.append(t.script)
    return out


def gained(before: list[Reading], after: list[Reading]) -> list[str]:
    """밀려 있던 대상 가운데 이번에 받은 것(key). 자료일이 앞으로 갔거나 빈 줄이 줄었으면 받은 것이다."""
    now = {r.key: r for r in after}
    out: list[str] = []
    for b in before:
        a = now.get(b.key)
        if not b.behind or a is None:
            continue
        if _target(b.key).kind == "rates":
            got = a.pending < b.pending
        else:
            got = a.latest is not None and (b.latest is None or a.latest > b.latest)
        if got:
            out.append(b.key)
    return out


def groups_of(keys: list[str]) -> list[str]:
    """대상들이 속한 묶음 — GROUPS 순서로."""
    hit = {_target(k).group for k in keys}
    return [g for g in GROUPS if g in hit]


def paths_for(groups: list[str]) -> list[str]:
    """받은 묶음들이 바꾼 화면 — 겹치지 않게, GROUPS 순서로."""
    out: list[str] = []
    for g in GROUPS:
        if g in groups:
            out.extend(p for p in PATHS[g] if p not in out)
    return out


def _target(key: str) -> Target:
    return next(t for t in TARGETS if t.key == key)


def to_json(readings: list[Reading]) -> list[dict]:
    return [asdict(r) for r in readings]


def from_json(rows: list[dict]) -> list[Reading]:
    return [Reading(r["key"], r.get("latest"), int(r.get("pending") or 0), bool(r.get("behind"))) for r in rows]


# ── DB 에서 재기(읽기만 한다) ─────────────────────────────────────────────────────────────────


def _indicator_latest(db, slug: str) -> str | None:
    """지표의 최신 자료일. details.source_date 가 있으면 그것이다(check_freshness.latest_data_date 와 같은 셈)."""
    ind = db.table("indicators").select("id").eq("slug", slug).limit(1).execute().data
    if not ind:
        return None
    rows = (
        db.table("indicator_values").select("date,details").eq("indicator_id", ind[0]["id"]).order("date", desc=True).limit(1).execute().data
    )
    if not rows:
        return None
    src = (rows[0].get("details") or {}).get("source_date")
    if src:
        s = str(int(src))
        return f"{s[:4]}-{s[4:6]}-{s[6:8]}"
    return rows[0]["date"]


def _table_latest(db, table: str, column: str) -> str | None:
    rows = db.table(table).select(column).order(column, desc=True).limit(1).execute().data
    return rows[0][column] if rows else None


def _rates_pending(db, today: date) -> tuple[str | None, int]:
    """(어제 줄의 날짜, 그날 등락률이 빈 줄 수). 줄이 없으면 (None, 0)."""
    last = db.table(MOVE_REASON_TABLE).select("date").lt("date", today.isoformat()).order("date", desc=True).limit(1).execute().data
    if not last:
        return None, 0
    day = last[0]["date"]
    empty = db.table(MOVE_REASON_TABLE).select("stock_code").eq("date", day).is_("change_rate", "null").limit(1000).execute().data
    return day, len(empty or [])


def measure(db, today: date, only: set[str] | None = None) -> list[Reading]:
    """대상들을 잰다. only 를 주면 그 key 만(다시 잴 때 밀려 있던 것만 본다)."""
    expected = expected_date(today)
    out: list[Reading] = []
    for t in TARGETS:
        if only is not None and t.key not in only:
            continue
        if t.kind == "rates":
            day, n = _rates_pending(db, today)
            out.append(judge(t, day, n, expected))
        elif t.kind == "table":
            out.append(judge(t, _table_latest(db, t.key, t.column), 0, expected))
        else:
            out.append(judge(t, _indicator_latest(db, t.key), 0, expected))
    return out
