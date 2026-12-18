"""수집 스텝의 '마지막 성공'으로 알림을 가른다 — 한 번 실패로는 이슈를 열지 않는다.

## 왜 있나

배당 잡의 알림은 스텝이 한 번만 실패해도 이슈를 열었다. 그 스텝들은 전부 다음 실행이 빈 날을 메우는데도 그랬다
(전량을 다시 받거나 이레~45일을 되돌아본다 — 가장 짧은 되돌아보기가 이레다). '⚠️ 배당주 수집 중단'은 2026-09-25 ~
12-12 에 여덟 번 열렸고, 그중 일곱이 원천이 한 번 답하지 않은 것이라 다음 실행에서 스스로 돌아왔다.

    #699 · #819 · #823 · #831   KIND 403(Akamai 가 클라우드 IP 를 막음)
    #804                        예탁원 저장 중 게이트웨이 502 한 번
    #842                        KRX Open API 읽기 타임아웃(12-03) · 404(12-11)
    #858                        KIND 307 + KRX Open API 404(12-12 토 17:33~17:42 KST 에 둘이 함께 답하지 않았다)

그때마다 그 꼴 하나를 스크립트에서 받아 줬다 — 예탁원 · 서학 ETF · ETF 흐름은 '표가 N일 낡았을 때만 실패'
(STALE_ALERT_DAYS), KIND 는 '막힌 것이고 이틀 안이면 건너뜀'(common/kind.skip_blocked · #834), KRX 404 는 여섯 번
다시 묻기(common/krx_client · #849). 그런데 실패 꼴이 매번 달랐다. #858 의 307 은 #834 의 '막힘' 분류 밖이었고
(urllib 는 POST 의 307 을 안 따라가고 HTTPError 로 올린다), KRX 404 는 여섯 번을 버텨도 안 풀려 `raise_for_status()`
로 죽었다. 꼴을 하나씩 받아 주는 방식으로는 새 꼴이 올 때마다 샌다.

그래서 **알림을 여는 자리 한 곳**에서, 실패 꼴을 안 보고 가른다. 스텝이 마지막으로 성공한 때를 표
(pipeline_step_health · 마이그레이션 108)에 적어 두고, 실패한 스텝의 마지막 성공이 STALE_AFTER_DAYS 넘게 전일 때만
이슈를 연다. 그 안쪽이면 경고만 남기고 잡은 성공으로 끝난다.

## 판정

    성공            → 마지막 성공을 지금으로 적는다
    실패 · 그 밖    → 오늘(KST) − 마지막 성공 날짜(KST) > STALE_AFTER_DAYS 면 알린다
                      성공 기록이 없으면 알린다
                      스크립트가 '이미 낡았다'고 표시했으면(mark_overdue) 바로 알린다

날짜는 common/kind.skip_blocked 와 같은 셈이다(KST 달력일 차). 아침 · 저녁 하루 두 번 도니 알림은 빠르면 다섯 번째,
늦으면 여섯 번째 연속 실패에서 열린다.

⚠️ 코드가 틀려 매번 죽는 스텝도 이틀 뒤에야 이슈가 열린다. 그동안은 실행 요약의 경고(`::warning`)와 스텝 요약표에만
   남는다. 실패 꼴로 '원천 장애'와 '코드 고장'을 가르려던 것이 지금까지 샌 자리라 일부러 안 가른다.

## 스크립트가 스스로 참는 실패(mark_overdue)

스크립트 몇은 못 받은 실행을 **성공으로 끝낸다** — 표가 자기 잣대(2 · 6 · 8일)보다 덜 낡았으면. 그런 실행도 여기엔
성공으로 적힌다(스텝 결과만 보므로). 그 잣대를 넘겨 비로소 실패로 끝났을 때 여기서 이틀을 또 기다리면 알림이 그만큼
늦는다. 그래서 그 자리에서 mark_overdue() 를 부르면 판정이 유예 없이 알린다.

    common/kind.skip_blocked            막힌 채 마지막으로 받은 날이 이틀을 넘음
    fetch_kr_dividends.py               하나도 못 받았고 표가 8일 넘게 멈춤
    fetch_seohak_etf.py · fetch_etf_flows.py   하나도 못 받았고 표가 6일 넘게 멈춤

fetch_etf_dividends.py 도 부르지만 스스로 참지는 않는다 — 국내를 못 실으면 늘 실패로 끝나고, 표의 국내 값이 이틀을 넘게
낡았을 때 표시한다. 예전에 국내를 건너뛰고도 성공으로 적힌 기록이 알림을 늦추지 않게 하려는 것이다(2026-12-17).

표시는 러너의 임시 폴더($RUNNER_TEMP)에 파일로 남는다 — 스텝이 다르면 프로세스가 달라서다. 러너 밖에서는 아무것도
안 한다.

## 유예 없이 알리는 스텝(urgent)

한 번 실패가 곧 화면의 낡음인 스텝은 이틀을 기다리지 않는다. 부르는 쪽이 `--urgent 이름[=까닭]` 으로 준다.
지표 묶음(update · 2026-12-18)의 점수 계산(calculate_score.py)과 자료 정체 감시(check_freshness.py)가 그렇다 —
점수가 안 써지면 홈이 그날 통째로 낡고, 자료 정체 감시는 그 자체가 '지표가 실제로 낡았다'는 신호다. 베스트셀러는
빈 날을 따로 세어(사흘 연속) 그 문턱을 넘긴 날 까닭을 붙여 준다.

## 예정된 건너뜀(skipped)

지표 묶음에는 저녁에만 도는 스텝이 있다(디시 · 뉴스 감성 · 개장 전 지금 값). 아침의 skipped 는 실패가 아니라서
부르는 쪽이 판정에 넘기지 않는다 — 여기 오는 skipped 는 예전처럼 실패로 센다(앞 스텝이 죽어 건너뛴 것).
그런 스텝은 성공이 하루 한 번이라 알림이 두 번째 연속 실패쯤(사흘째 저녁)에 열린다.

## 판정을 못 하면

표가 없거나(마이그레이션 전) DB 를 못 읽으면 판정하지 않는다. 부르는 쪽(워크플로 Summarize 스텝)은 그때 **예전처럼
한 번 실패에도 알린다.** 알림을 놓치는 쪽보다 한 번 더 울리는 쪽이 낫다.
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from common.timeutil import KST

TABLE = "pipeline_step_health"
# 마지막 성공이 이만큼(KST 달력일)을 넘게 전이면 알린다. common/kind.STALE_AFTER_DAYS 와 같은 잣대다(tests 가 대조한다).
STALE_AFTER_DAYS = 2
# mark_overdue 가 스텝 이름을 한 줄씩 붙이는 파일($RUNNER_TEMP 아래).
OVERDUE_FILE = "step-health-overdue"
# 까닭 없이 준 urgent 스텝에 붙는 말.
URGENT_NOTE = "유예 없이 알리는 스텝"


@dataclass(frozen=True)
class Verdict:
    """실패한 스텝 하나의 판정. alert 가 참이면 이슈에 싣는다. note 는 사람이 읽는 까닭(마지막 성공 등)."""

    step: str
    alert: bool
    note: str


def _overdue_path() -> Path | None:
    tmp = os.environ.get("RUNNER_TEMP")
    return Path(tmp) / OVERDUE_FILE if tmp else None


def mark_overdue(step: str | None = None) -> None:
    """이 실패는 스크립트 자기 잣대로 이미 낡은 것이다 — 알림 판정이 유예 없이 알린다(모듈 주석).

    step 을 안 주면 지금 도는 스크립트 파일 이름이다(워크플로 요약의 names 가 파일 이름이다). 표시를 못 남겨도
    스크립트는 그대로 실패로 끝난다 — 알림이 이틀 늦어질 뿐 사라지지 않는다.
    """
    path = _overdue_path()
    if path is None:
        return
    name = step or Path(sys.argv[0]).name
    try:
        with path.open("a", encoding="utf-8") as f:
            f.write(name + "\n")
    except OSError as exc:
        print(f"[알림 문턱] '이미 낡음' 표시를 못 남겼습니다: {type(exc).__name__}")


def read_overdue() -> set[str]:
    path = _overdue_path()
    if path is None or not path.exists():
        return set()
    return {line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip()}


def _when(ts: datetime) -> str:
    return ts.astimezone(KST).strftime("%m-%d %H:%M KST")


def judge(
    outcomes: dict[str, str],
    last_ok: dict[str, datetime],
    now: datetime,
    overdue: frozenset[str] | set[str] = frozenset(),
    urgent: dict[str, str] | None = None,
) -> list[Verdict]:
    """성공이 아닌 스텝마다 알릴지를 정한다. outcomes 의 순서를 지킨다.

    outcomes 는 스텝 이름 → 깃헙의 스텝 결과(success · failure · skipped · cancelled · 빈 값). success 가 아니면 전부
    실패로 센다(예전 요약 스텝과 같다 — 앞 스텝이 죽어 건너뛴 스텝도 못 받은 것이다).
    urgent 는 유예 없이 알리는 스텝 → 이슈에 적을 까닭(모듈 주석).
    """
    today = now.astimezone(KST).date()
    urgent = urgent or {}
    out: list[Verdict] = []
    for step, outcome in outcomes.items():
        if outcome == "success":
            continue
        last = last_ok.get(step)
        if step in urgent:
            out.append(Verdict(step, True, urgent[step] or URGENT_NOTE))
        elif step in overdue:
            out.append(Verdict(step, True, "스크립트 잣대로 이미 낡음"))
        elif last is None:
            out.append(Verdict(step, True, "성공 기록 없음"))
        else:
            days = (today - last.astimezone(KST).date()).days
            out.append(Verdict(step, days > STALE_AFTER_DAYS, f"마지막 성공 {_when(last)} · {days}일 전"))
    return out


def load_last_ok(db, group: str) -> dict[str, datetime]:
    """그 묶음의 스텝별 마지막 성공. 표가 없거나 못 읽으면 예외가 그대로 올라간다(부르는 쪽이 판정을 포기한다)."""
    from common.supabase_client import execute_with_retry

    rows = execute_with_retry(db.table(TABLE).select("step,last_ok_at").eq("group_key", group)).data or []
    return {r["step"]: datetime.fromisoformat(str(r["last_ok_at"]).replace("Z", "+00:00")) for r in rows}


def record_ok(db, group: str, steps: list[str], now: datetime) -> None:
    """성공한 스텝의 마지막 성공을 지금으로 덮는다."""
    if not steps:
        return
    from common.supabase_client import execute_with_retry

    rows = [{"group_key": group, "step": s, "last_ok_at": now.isoformat()} for s in steps]
    execute_with_retry(db.table(TABLE).upsert(rows, on_conflict="group_key,step"))
