"""알림 묶음 하나의 스텝 결과를 받아, 성공한 스텝의 '마지막 성공'을 적고 실패한 스텝 가운데 알릴 것만 고른다.

    python data-pipeline/scripts/step_health.py --group dividend --label 배당주 --out /tmp/verdict.txt \
        fetch_kr_dividends.py=success fetch_kr_high_dividend.py=failure

워크플로(daily-update.yml)의 Summarize 스텝이 부른다. 왜 이렇게 가르는지는 common/step_health.py 머리말.

`--urgent 이름[=까닭]` 은 유예 없이 알리는 스텝이다(여러 번 줄 수 있다). 그 스텝이 실패하면 마지막 성공과 상관없이
이슈에 싣고, 까닭을 괄호에 적는다.

    python data-pipeline/scripts/step_health.py --group update --label "데일리 파이프라인" --out /tmp/verdict.txt \
        --urgent calculate_score.py --urgent "fetch_bestseller_ratio.py=빈 날 3일 연속" \
        fetch_vkospi.py=failure calculate_score.py=success

## 결과

`--out` 파일에 두 줄을 쓴다 — 첫 줄은 이슈를 열지(1 · 0), 둘째 줄은 이슈에 실을 스텝 목록(없으면 빈 줄).
    1
    fetch_kr_high_dividend.py(마지막 성공 12-09 17:33 KST · 3일 전), fetch_x.py(성공 기록 없음)
알리지 않는 실패는 실행 요약에 경고(`::warning`)로 남기고 스텝 요약표 아래에 한 줄씩 적는다.

## 끝나는 코드

    0   판정했다. 부르는 쪽은 --out 파일을 따른다
    2   판정하지 못했다(표가 없다 · DB 를 못 읽었다). --out 파일을 안 쓴다 — 부르는 쪽은 예전처럼 실패를 전부 알린다

⚠️ --out 파일은 판정이 다 끝난 뒤 한 번에 쓴다. 중간에 죽으면 파일이 없어 부르는 쪽이 '전부 알린다'로 간다.
⚠️ 성공 기록(쓰기)이 실패해도 판정은 그대로 낸다. 기록이 며칠째 안 되면 그 스텝의 다음 실패가 유예 없이 알려질 뿐이다.
"""

from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from common.step_health import STALE_AFTER_DAYS, Verdict, judge, load_last_ok, read_overdue, record_ok  # noqa: E402
from common.supabase_client import get_client  # noqa: E402


def parse_pairs(pairs: list[str]) -> dict[str, str]:
    """`이름=결과` 들을 순서대로. 결과가 비면(스텝이 아예 안 돌았다) 빈 문자열 — 판정은 실패로 센다."""
    out: dict[str, str] = {}
    for p in pairs:
        name, sep, outcome = p.partition("=")
        if not sep or not name:
            raise SystemExit(f"[알림 문턱] '{p}' — 이름=결과 꼴이어야 합니다")
        out[name] = outcome
    return out


def parse_urgent(items: list[str] | None) -> dict[str, str]:
    """`이름` 또는 `이름=까닭` 들 → 이름 → 까닭(없으면 빈 문자열)."""
    out: dict[str, str] = {}
    for item in items or []:
        name, _, note = item.partition("=")
        if not name:
            raise SystemExit(f"[알림 문턱] --urgent '{item}' — 이름이 비었습니다")
        out[name] = note
    return out


def verdict_lines(verdicts: list[Verdict]) -> str:
    alerts = [v for v in verdicts if v.alert]
    return f"{1 if alerts else 0}\n{', '.join(f'{v.step}({v.note})' for v in alerts)}\n"


def report(label: str, verdicts: list[Verdict]) -> None:
    """알리지 않는 실패를 경고와 요약표에 남긴다. 알리는 실패는 로그에만 찍는다(이슈가 따로 열린다)."""
    held = [v for v in verdicts if not v.alert]
    for v in verdicts:
        print(f"[알림 문턱] {v.step}: {'이슈로 알립니다' if v.alert else '알림 보류'} — {v.note}")
    if os.environ.get("GITHUB_ACTIONS") == "true":
        for v in held:
            print(
                f"::warning title={label} 수집 실패 · 알림 보류::{v.step} — {v.note}. "
                f"{STALE_AFTER_DAYS}일 넘게 성공이 없으면 이슈를 엽니다"
            )
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary and verdicts:
        with open(summary, "a", encoding="utf-8") as f:
            f.write(f"\n알림 판정 — 마지막 성공이 {STALE_AFTER_DAYS}일 넘게 전인 스텝만 이슈로 알립니다.\n\n")
            for v in verdicts:
                f.write(f"- `{v.step}` {'이슈로 알림' if v.alert else '알림 보류'} · {v.note}\n")


def main(argv: list[str] | None = None, now: datetime | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--group", required=True, help="알림 묶음 키(표의 group_key)")
    ap.add_argument("--label", required=True, help="경고 제목에 쓸 묶음 이름")
    ap.add_argument("--out", required=True, help="판정을 쓸 파일")
    ap.add_argument("--urgent", action="append", metavar="이름[=까닭]", help="유예 없이 알리는 스텝(여러 번)")
    ap.add_argument("pairs", nargs="+", help="스텝이름=결과")
    args = ap.parse_args(argv)
    outcomes = parse_pairs(args.pairs)
    urgent = parse_urgent(args.urgent)
    now = now or datetime.now(timezone.utc)

    try:
        db = get_client()
        last_ok = load_last_ok(db, args.group)
    except Exception as exc:  # noqa: BLE001 — 표가 없든 DB 가 안 닿든 판정을 포기하는 것은 같다
        print(f"[알림 문턱] 마지막 성공을 못 읽어 판정하지 않습니다: {type(exc).__name__}: {str(exc)[:300]}")
        if "PGRST205" in str(exc):  # PostgREST: 그 표가 없다
            print("[알림 문턱] 표 pipeline_step_health 가 없습니다 — supabase/migration_108_pipeline_step_health.sql 을 돌려야 문턱이 섭니다")
        return 2

    verdicts = judge(outcomes, last_ok, now, read_overdue(), urgent)
    report(args.label, verdicts)

    ok = [s for s, o in outcomes.items() if o == "success"]
    try:
        record_ok(db, args.group, ok, now)
        print(f"[알림 문턱] {args.group}: 성공 {len(ok)}개의 마지막 성공을 적었습니다")
    except Exception as exc:  # noqa: BLE001 — 기록을 못 해도 이번 판정은 유효하다(머리말)
        msg = f"{args.group}: 성공 기록을 못 했습니다 — {type(exc).__name__}: {str(exc)[:200]}"
        print(f"[알림 문턱] {msg}")
        if os.environ.get("GITHUB_ACTIONS") == "true":
            print(f"::warning title=알림 문턱 · 성공 기록 실패::{msg}")

    Path(args.out).write_text(verdict_lines(verdicts), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
