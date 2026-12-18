"""KRX 아침 자료 다시 받기 — 워크플로(.github/workflows/krx-refetch.yml)가 부르는 명령 셋.

    python data-pipeline/scripts/krx_refetch.py plan              # 무엇이 밀렸나(읽기만 한다)
    python data-pipeline/scripts/krx_refetch.py wait --until 11:30 # KRX 가 답할 때까지 기다린다
    python data-pipeline/scripts/krx_refetch.py gained            # 밀려 있던 것 가운데 무엇을 받았나(읽기만 한다)

왜 있고 무엇을 재는지는 common/krx_refetch.py 머리말에 있다. 여기는 그 판단을 워크플로에 건네는 자리다.

    plan    잰 값을 $RUNNER_TEMP/krx-refetch-plan.json 에 적고, 스텝 출력으로 any(true/false) · scripts(JSON 배열) ·
            expected(기대 날짜)를 준다. 워크플로는 scripts 에 든 스크립트의 스텝만 돌린다.
    wait    기대 날짜의 코스피 지수 시세를 짧게(15초) 물어 본다. 줄이 오면 up=true 로 끝난다. 안 오면 3분마다 다시 묻다가
            --until 시각(KST)을 넘기면 up=false 로 끝난다 — 그날은 저녁 실행이 받는다. --until 이 없으면 한 번만 묻는다.
            답이 없다가 돌아온 직후엔 90초를 더 쉰다 — 2026-12-18 은 타임아웃이 끝난 뒤 2분쯤 404 였다.
    gained  plan 때 밀려 있던 것만 다시 재서 받은 묶음을 준다 — indicators · prices · etf(각각 true/false) · any.
            받은 묶음이 바꾼 화면은 $RUNNER_TEMP/krx-refetch-paths.txt 에 한 줄에 하나씩 적는다(scripts/revalidate.sh 인자).

셋 다 표에 아무것도 쓰지 않는다. wait 는 늘 0 으로 끝나고, plan · gained 는 DB 를 못 읽으면 1 로 끝난다.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from common import krx_refetch as core  # noqa: E402
from common.config import KRX_API_KEY  # noqa: E402
from common.timeutil import KST, today_kst  # noqa: E402

PLAN_FILE = "krx-refetch-plan.json"
PATHS_FILE = "krx-refetch-paths.txt"

# 떠보는 서비스 — 코스피 지수 일별 시세. 날짜 하나에 지수 쉰 몇 줄이라 가볍다(fetch_vkospi.py 가 같은 계열을 쓴다).
PROBE_URL = "https://data-dbg.krx.co.kr/svc/apis/idx/kospi_dd_trd"
PROBE_TIMEOUT_SEC = 15
POLL_SEC = 180
SETTLE_SEC = 90

UP = "up"
EMPTY = "empty"
DOWN = "down"


def state_dir() -> Path:
    return Path(os.environ.get("RUNNER_TEMP") or ".")


def emit(**outputs: str) -> None:
    """스텝 출력. 러너 밖에서는 화면에만 찍는다."""
    path = os.environ.get("GITHUB_OUTPUT")
    for k, v in outputs.items():
        print(f"[출력] {k}={v}")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            for k, v in outputs.items():
                f.write(f"{k}={v}\n")


def summarize(lines: list[str]) -> None:
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")


def _label(key: str) -> str:
    return next(t.label for t in core.TARGETS if t.key == key)


def _shown(r: core.Reading) -> str:
    if r.key == core.MOVE_REASON_RATES:
        return f"{r.latest or '줄 없음'} · 빈 줄 {r.pending}"
    return r.latest or "없음"


# ── plan ─────────────────────────────────────────────────────────────────────────────────────


def cmd_plan(db, today, force: bool = False) -> int:
    expected = core.expected_date(today)
    readings = core.measure(db, today)
    if force:
        readings = [core.Reading(r.key, r.latest, r.pending, True) for r in readings]
    scripts = core.scripts_to_run(readings)
    behind = [r for r in readings if r.behind]

    (state_dir() / PLAN_FILE).write_text(
        json.dumps({"today": today.isoformat(), "expected": expected, "readings": core.to_json(readings)}, ensure_ascii=False),
        encoding="utf-8",
    )
    print(f"[다시 받기] 기대 날짜 {expected} · 대상 {len(readings)}개 가운데 밀린 것 {len(behind)}개{' (전부 다시 받기)' if force else ''}")
    for r in readings:
        print(f"  {'밀림' if r.behind else '    '} {_label(r.key)}: {_shown(r)}")
    summarize(
        [f"### KRX 아침 자료 — 기대 날짜 {expected}", "", "| 대상 | 지금 | 판정 |", "|---|---|---|"]
        + [f"| {_label(r.key)} | {_shown(r)} | {'밀림' if r.behind else '있음'} |" for r in readings]
    )
    emit(any="true" if scripts else "false", scripts=json.dumps(scripts), expected=expected)
    return 0


# ── wait ─────────────────────────────────────────────────────────────────────────────────────


def probe(bas_dd: str) -> tuple[str, str]:
    """KRX 에 한 번 묻는다 → (UP · EMPTY · DOWN, 사람이 읽을 까닭). EMPTY 는 답은 하는데 그 날짜 줄이 없는 것이다."""
    try:
        resp = requests.get(PROBE_URL, params={"basDd": bas_dd}, headers={"AUTH_KEY": KRX_API_KEY}, timeout=PROBE_TIMEOUT_SEC)
    except requests.exceptions.RequestException as e:
        return DOWN, f"{type(e).__name__}"
    if resp.status_code != 200:
        return DOWN, f"HTTP {resp.status_code}"
    try:
        rows = resp.json().get("OutBlock_1") or []
    except ValueError:
        return DOWN, "본문이 JSON 이 아님"
    return (UP, f"{len(rows)}줄") if rows else (EMPTY, "그 날짜 줄 없음")


def deadline_of(until: str, now: datetime) -> datetime | None:
    """오늘 KST HH:MM. 비었으면 None(한 번만 묻는다)."""
    until = (until or "").strip()
    if not until:
        return None
    h, m = until.split(":")
    return now.astimezone(KST).replace(hour=int(h), minute=int(m), second=0, microsecond=0)


def wait_for_krx(bas_dd: str, deadline: datetime | None, *, ask=probe, sleep=time.sleep, now=lambda: datetime.now(KST)) -> bool:
    """KRX 가 그 날짜 줄을 줄 때까지 기다린다. 기한을 넘기면 False."""
    missed = False
    while True:
        state, why = ask(bas_dd)
        stamp = now().astimezone(KST).strftime("%H:%M")
        if state == UP:
            print(f"[KRX] {stamp} KST {bas_dd} 답합니다({why})")
            if missed:
                print(f"[KRX] 막 돌아온 직후라 {SETTLE_SEC}초 더 쉽니다")
                sleep(SETTLE_SEC)
            return True
        missed = True
        left = (deadline - now()).total_seconds() if deadline else 0
        if left <= 0:
            print(f"[KRX] {stamp} KST {bas_dd} 를 못 받았습니다({why}) — 더 기다리지 않습니다")
            return False
        print(f"[KRX] {stamp} KST {bas_dd} 를 못 받았습니다({why}) — {int(min(POLL_SEC, left))}초 뒤 다시 묻습니다")
        sleep(min(POLL_SEC, left))


def cmd_wait(today, until: str) -> int:
    expected = core.expected_date(today)
    up = wait_for_krx(expected.replace("-", ""), deadline_of(until, datetime.now(KST)))
    if not up:
        summarize(["", f"KRX 가 {until or '지금'} KST 까지 {expected} 자료를 주지 않았습니다. 저녁 실행이 받습니다."])
    emit(up="true" if up else "false")
    return 0


# ── gained ───────────────────────────────────────────────────────────────────────────────────


def cmd_gained(db, today) -> int:
    plan = json.loads((state_dir() / PLAN_FILE).read_text(encoding="utf-8"))
    before = core.from_json(plan["readings"])
    behind = {r.key for r in before if r.behind}
    after = core.measure(db, today, only=behind) if behind else []
    got = core.gained(before, after)
    groups = core.groups_of(got)
    paths = core.paths_for(groups)

    (state_dir() / PATHS_FILE).write_text("".join(f"{p}\n" for p in paths), encoding="utf-8")
    now = {r.key: r for r in after}
    print(f"[다시 받기] 밀려 있던 {len(behind)}개 가운데 받은 것 {len(got)}개 · 묶음 {groups or '없음'}")
    for r in before:
        if r.behind:
            print(f"  {'받음' if r.key in got else '그대로'} {_label(r.key)}: {_shown(r)} → {_shown(now[r.key])}")
    summarize(
        ["", "### 다시 받은 결과", "", "| 대상 | 전 | 뒤 | |", "|---|---|---|---|"]
        + [f"| {_label(r.key)} | {_shown(r)} | {_shown(now[r.key])} | {'받음' if r.key in got else '그대로'} |" for r in before if r.behind]
        + ["", f"바꾼 화면: {' '.join(paths) if paths else '없음'}"]
    )
    emit(any="true" if got else "false", **{g: "true" if g in groups else "false" for g in core.GROUPS})
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan")
    p.add_argument("--force", action="store_true", help="밀리지 않은 것까지 전부 다시 받는다(손으로 돌릴 때)")
    w = sub.add_parser("wait")
    w.add_argument("--until", default="", help="KST HH:MM — 이때까지 3분마다 다시 묻는다. 비우면 한 번만 묻는다")
    sub.add_parser("gained")
    args = ap.parse_args(argv)

    today = today_kst()
    if args.cmd == "wait":
        return cmd_wait(today, args.until)

    from common.supabase_client import get_client

    try:
        db = get_client()
        return cmd_plan(db, today, args.force) if args.cmd == "plan" else cmd_gained(db, today)
    except Exception as e:  # noqa: BLE001 — 못 읽으면 판단할 수 없다. 스텝을 실패로 끝낸다.
        print(f"[다시 받기] 못 읽었습니다: {type(e).__name__}: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
