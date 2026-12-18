"""common/step_health · scripts/step_health — 한 번 실패로는 알림 이슈를 열지 않는다(#858).

배당 잡의 알림은 스텝의 마지막 성공이 이틀 넘게 전일 때만 열린다. 판정(judge), '이미 낡음' 표시(mark_overdue),
명령줄(판정 파일 두 줄 · 끝나는 코드)을 본다. DB 는 흉내 낸다.
"""
from datetime import date, datetime, timedelta, timezone

import pytest

import fetch_etf_flows
import fetch_kr_dividends
import fetch_seohak_etf
import step_health as cli
from common import kind, step_health
from common.step_health import URGENT_NOTE, Verdict, judge, mark_overdue, read_overdue
from common.timeutil import KST

GROUP = "dividend"


def kst(y, m, d, hh=0, mm=0) -> datetime:
    return datetime(y, m, d, hh, mm, tzinfo=KST)


NOW = kst(2026, 12, 12, 18, 16)  # #858 이 열린 때(12-12 토 저녁)


# ── 판정 ────────────────────────────────────────────────────────────────────────────────────


def test_success_is_not_judged():
    assert judge({"a.py": "success"}, {}, NOW) == []


def test_recent_failure_is_held():
    v = judge({"a.py": "failure"}, {"a.py": kst(2026, 12, 12, 6, 31)}, NOW)
    assert v == [Verdict("a.py", False, "마지막 성공 12-12 06:31 KST · 0일 전")]


def test_two_days_is_still_held_and_three_alerts():
    held = judge({"a.py": "failure"}, {"a.py": kst(2026, 12, 10, 6, 31)}, NOW)
    stale = judge({"a.py": "failure"}, {"a.py": kst(2026, 12, 9, 17, 40)}, NOW)
    assert [v.alert for v in held] == [False] and [v.alert for v in stale] == [True]
    assert stale[0].note == "마지막 성공 12-09 17:40 KST · 3일 전"


def test_days_are_kst_calendar_days():
    # 12-10 23:50 KST 성공 → 12-13 00:10 KST 실패는 48시간 20분 뒤지만 달력으로 3일째다.
    assert judge({"a.py": "failure"}, {"a.py": kst(2026, 12, 10, 23, 50)}, kst(2026, 12, 13, 0, 10))[0].alert is True
    # 12-11 00:10 KST 성공 → 12-13 23:50 KST 실패는 71시간 40분 뒤지만 달력으로 2일째다.
    assert judge({"a.py": "failure"}, {"a.py": kst(2026, 12, 11, 0, 10)}, kst(2026, 12, 13, 23, 50))[0].alert is False


def test_utc_timestamps_are_read_in_kst():
    # 표의 시각은 UTC 다. 12-09 16:00 UTC = 12-10 01:00 KST — 12-12 KST 에서 2일 전이라 아직 보류다.
    last = datetime(2026, 12, 9, 16, 0, tzinfo=timezone.utc)
    assert judge({"a.py": "failure"}, {"a.py": last}, NOW)[0].alert is False


def test_never_recorded_alerts():
    assert judge({"a.py": "failure"}, {}, NOW) == [Verdict("a.py", True, "성공 기록 없음")]


def test_overdue_alerts_even_when_recent():
    v = judge({"a.py": "failure"}, {"a.py": kst(2026, 12, 12, 6, 31)}, NOW, {"a.py"})
    assert v == [Verdict("a.py", True, "스크립트 잣대로 이미 낡음")]


@pytest.mark.parametrize("outcome", ["failure", "skipped", "cancelled", ""])
def test_anything_but_success_counts_as_failure(outcome):
    assert [v.step for v in judge({"a.py": outcome}, {}, NOW)] == ["a.py"]


def test_order_follows_the_summary_array():
    outcomes = {"c.py": "failure", "a.py": "success", "b.py": "failure"}
    assert [v.step for v in judge(outcomes, {}, NOW)] == ["c.py", "b.py"]


def test_same_threshold_as_kind():
    assert step_health.STALE_AFTER_DAYS == kind.STALE_AFTER_DAYS == 2


# ── 지난 알림을 다시 돌려 본다 ───────────────────────────────────────────────────────────────
# 알림이 열린 때(KST)와 그 실행에서 실패한 스텝. 2026-11-08 ~ 12-13 배당 잡 로그 70회의 요약 줄에서 뽑았다. #834(11-22) 전에는 KIND 403 이
# 스텝 실패였고, 그 뒤로는 스크립트가 건너뛰어 스텝이 성공으로 끝났다.
KIND = ["fetch_kr_dividend_notices.py", "fetch_kr_high_dividend.py", "fetch_kr_dividend_payout.py"]
PAST_FAILURES = [
    (kst(2026, 11, 16, 19, 25), KIND),  # #819
    (kst(2026, 11, 20, 19, 11), KIND),  # #823
    (kst(2026, 11, 22, 18, 7), KIND),  # #831
    (kst(2026, 12, 3, 8, 55), ["fetch_etf_dividends.py", "fetch_seohak_etf.py"]),  # #842
    (kst(2026, 12, 11, 8, 53), ["fetch_etf_dividends.py", "fetch_seohak_etf.py"]),  # #842 댓글
    (kst(2026, 12, 12, 18, 16), KIND + ["fetch_seohak_etf.py"]),  # #858
]
ALL_STEPS = KIND + ["fetch_etf_dividends.py", "fetch_seohak_etf.py", "fetch_kr_dividends.py"]


def replay(failures, start: datetime, end: datetime):
    """아침(08:55) · 저녁(18:10) 두 번씩 돌린다. failures 에 든 시각의 실행만 그 스텝들이 실패한다. 알린 (시각, 스텝) 을 준다."""
    by_slot = {(t.date(), t.hour < 12): steps for t, steps in failures}
    last_ok: dict[str, datetime] = {}
    alerts = []
    day = start.date()
    while day <= end.date():
        for morning in (True, False):
            now = datetime(day.year, day.month, day.day, 8 if morning else 18, 55 if morning else 10, tzinfo=KST)
            bad = set(by_slot.get((day, morning), []))
            outcomes = {s: "failure" if s in bad else "success" for s in ALL_STEPS}
            alerts += [(now, v.step) for v in judge(outcomes, last_ok, now) if v.alert]
            last_ok.update({s: now for s in ALL_STEPS if s not in bad})
        day += timedelta(days=1)
    return alerts


def test_none_of_the_past_one_off_alerts_would_have_opened():
    assert replay(PAST_FAILURES, kst(2026, 11, 8), kst(2026, 12, 13)) == []


def test_an_outage_that_lasts_opens_on_the_third_day():
    # 12-12 저녁부터 계속 못 받는다. 마지막 성공은 12-12 아침 — 12-13 · 12-14 는 보류, 12-15 아침에 열린다(여섯 번째 실패).
    slots = [kst(2026, 12, 12, 18, 10)] + [kst(2026, 12, d, h, 0) for d in (13, 14, 15) for h in (8, 18)]
    alerts = replay([(t, ["fetch_seohak_etf.py"]) for t in slots], kst(2026, 12, 8), kst(2026, 12, 15))
    assert [(t.strftime("%m-%d %H"), s) for t, s in alerts] == [
        ("12-15 08", "fetch_seohak_etf.py"),
        ("12-15 18", "fetch_seohak_etf.py"),
    ]


# ── 유예 없이 알리는 스텝 · 지표 묶음 ────────────────────────────────────────────────────────


def test_urgent_alerts_even_when_it_succeeded_this_morning():
    # 점수 계산 · 자료 정체 감시는 한 번 실패가 곧 화면의 낡음이다(모듈 주석).
    last = {"calculate_score.py": kst(2026, 12, 18, 8, 20), "fetch_vkospi.py": kst(2026, 12, 18, 8, 20)}
    outcomes = {"fetch_vkospi.py": "failure", "calculate_score.py": "failure", "check_freshness.py": "success"}
    got = judge(outcomes, last, kst(2026, 12, 18, 18, 30), urgent={"calculate_score.py": "", "check_freshness.py": ""})
    assert [(v.step, v.alert, v.note) for v in got] == [
        ("fetch_vkospi.py", False, "마지막 성공 12-18 08:20 KST · 0일 전"),
        ("calculate_score.py", True, URGENT_NOTE),
    ]


def test_urgent_carries_the_reason_it_was_given():
    got = judge({"fetch_bestseller_ratio.py": "failure"}, {"fetch_bestseller_ratio.py": kst(2026, 12, 18, 8, 0)}, kst(2026, 12, 18, 18, 0), urgent={"fetch_bestseller_ratio.py": "빈 날 3일 연속"})
    assert [(v.alert, v.note) for v in got] == [(True, "빈 날 3일 연속")]


# KRX Open API 가 아침 08:00 KST 부터 한두 시간 답하지 않은 날(#843 · #867). 실패한 스텝은 전날 저녁 실행에서 성공했다.
KRX_MORNINGS = [
    (kst(2026, 12, 3, 10, 0), ["fetch_vkospi.py", "fetch_put_call_ratio.py"]),
    (kst(2026, 12, 11, 9, 0), ["fetch_buffett_index.py", "fetch_kospi_volume.py", "fetch_vkospi.py", "fetch_put_call_ratio.py", "fetch_leverage_etf_volume.py", "fetch_kr_overnight.py (아침)"]),
    (kst(2026, 12, 18, 9, 23), ["fetch_kospi_volume.py"]),
]


@pytest.mark.parametrize("when, failed", KRX_MORNINGS, ids=["12-03", "12-11", "12-18"])
def test_a_krx_morning_outage_would_not_have_opened_the_issue(when, failed):
    evening = (when - timedelta(days=1)).replace(hour=19, minute=30)
    # 아침에만 도는 스텝은 전날 아침이 마지막 성공이다.
    last = {s: (evening.replace(hour=8, minute=20) if "(아침)" in s else evening) for s in failed}
    assert [v.step for v in judge({s: "failure" for s in failed}, last, when, urgent={"calculate_score.py": ""}) if v.alert] == []


def test_an_evening_only_step_opens_after_two_days_without_a_success():
    # 저녁에만 도는 스텝은 아침의 skipped 가 판정에 안 온다. 마지막 성공 12-14 저녁 → 12-15 · 12-16 저녁은 보류, 12-17 저녁에 열린다.
    last = {"fetch_dcinside_stock.py": kst(2026, 12, 14, 18, 40)}
    held = [judge({"fetch_dcinside_stock.py": "failure"}, last, kst(2026, 12, d, 18, 40))[0].alert for d in (15, 16, 17)]
    assert held == [False, False, True]


def test_cli_urgent_alerts_without_grace(monkeypatch, tmp_path):
    db = FakeDb([row(s, kst(2026, 12, 12, 8, 31)) for s in ("calculate_score.py", "fetch_vkospi.py", "fetch_bestseller_ratio.py")])
    pairs = ["--urgent", "calculate_score.py", "--urgent", "check_freshness.py", "--urgent", "fetch_bestseller_ratio.py=빈 날 3일 연속"]
    pairs += ["fetch_vkospi.py=failure", "calculate_score.py=failure", "check_freshness.py=success", "fetch_bestseller_ratio.py=failure"]
    code, text = run(monkeypatch, tmp_path, db, pairs)
    assert code == 0
    assert text == f"1\ncalculate_score.py({URGENT_NOTE}), fetch_bestseller_ratio.py(빈 날 3일 연속)\n"
    assert [r["step"] for r in db.written[0][2]] == ["check_freshness.py"]


def test_cli_urgent_step_that_succeeded_is_not_alerted(monkeypatch, tmp_path):
    code, text = run(monkeypatch, tmp_path, FakeDb(), ["--urgent", "calculate_score.py", "calculate_score.py=success"])
    assert (code, text) == (0, "0\n\n")


def test_cli_takes_a_step_name_with_a_space(monkeypatch, tmp_path):
    # 요약표의 '(아침)' 줄 — 이름에 빈칸과 괄호가 있다.
    db = FakeDb([row("fetch_kr_overnight.py (아침)", kst(2026, 12, 12, 8, 31))])
    code, text = run(monkeypatch, tmp_path, db, ["fetch_kr_overnight.py (아침)=failure", "x.py=success"])
    assert (code, text) == (0, "0\n\n")


def test_cli_rejects_an_empty_urgent_name(monkeypatch, tmp_path):
    with pytest.raises(SystemExit):
        run(monkeypatch, tmp_path, FakeDb(), ["--urgent", "=까닭", "a.py=success"])


# ── '이미 낡음' 표시 ─────────────────────────────────────────────────────────────────────────


@pytest.fixture
def runner_temp(tmp_path, monkeypatch):
    monkeypatch.setenv("RUNNER_TEMP", str(tmp_path))
    return tmp_path


def test_mark_overdue_uses_the_running_script_name(runner_temp, monkeypatch):
    monkeypatch.setattr("sys.argv", ["data-pipeline/scripts/fetch_kr_high_dividend.py", "--dry-run"])
    mark_overdue()
    mark_overdue("fetch_etf_flows.py")
    assert read_overdue() == {"fetch_kr_high_dividend.py", "fetch_etf_flows.py"}


def test_mark_overdue_is_a_no_op_off_the_runner(monkeypatch, tmp_path):
    monkeypatch.delenv("RUNNER_TEMP", raising=False)
    mark_overdue("a.py")
    assert read_overdue() == set() and list(tmp_path.iterdir()) == []


def test_kind_marks_overdue_only_when_blocked_past_the_threshold(runner_temp, monkeypatch):
    monkeypatch.setattr("sys.argv", ["fetch_kr_high_dividend.py"])
    monkeypatch.setattr(kind, "_last_failure", "blocked")
    today = date(2026, 11, 22)
    assert kind.skip_blocked("고배당기업", today, lambda: date(2026, 11, 20)) is True
    assert read_overdue() == set()
    assert kind.skip_blocked("고배당기업", today, lambda: date(2026, 11, 19)) is False
    assert read_overdue() == {"fetch_kr_high_dividend.py"}


def test_kind_does_not_mark_a_failure_that_is_not_a_block(runner_temp, monkeypatch):
    # #858 의 307 — 막힘으로 안 세는 실패다. 표시 없이 실패로 끝나고, 알림 스텝이 마지막 성공으로 가른다.
    monkeypatch.setattr("sys.argv", ["fetch_kr_high_dividend.py"])
    monkeypatch.setattr(kind, "_last_failure", "http")
    assert kind.skip_blocked("고배당기업", date(2026, 12, 12), lambda: date(2026, 12, 1)) is False
    assert read_overdue() == set()


@pytest.mark.parametrize("mod", [fetch_kr_dividends, fetch_seohak_etf, fetch_etf_flows], ids=["예탁원", "서학 ETF", "ETF 흐름"])
def test_scripts_mark_overdue_right_before_their_own_stale_failure(mod):
    # 자기 잣대(STALE_ALERT_DAYS)를 넘겨 실패하는 줄 바로 앞에서 표시한다.
    import inspect

    src = inspect.getsource(mod)
    at = src.index("mark_overdue()\n")
    tail = src[at:].split("\n", 2)[1]
    assert "raise RuntimeError(" in tail
    assert "STALE_ALERT_DAYS" in src[:at].rsplit("\n\n", 1)[-1]


# ── 명령줄 ──────────────────────────────────────────────────────────────────────────────────


class FakeQuery:
    def __init__(self, db, table):
        self.db, self.table, self.op, self.rows, self.filters = db, table, "select", None, {}

    def select(self, *_a):
        return self

    def eq(self, col, val):
        self.filters[col] = val
        return self

    def upsert(self, rows, on_conflict=None):
        self.op, self.rows, self.on_conflict = "upsert", rows, on_conflict
        return self

    def execute(self):
        if self.op == "upsert":
            if self.db.fail_write:
                raise RuntimeError("write down")
            self.db.written.append((self.table, self.on_conflict, self.rows))
            return type("R", (), {"data": self.rows})()
        if self.db.fail_read:
            raise RuntimeError("relation \"public.pipeline_step_health\" does not exist")
        rows = [r for r in self.db.rows if all(r[k] == v for k, v in self.filters.items())]
        return type("R", (), {"data": rows})()


class FakeDb:
    def __init__(self, rows=(), fail_read=False, fail_write=False):
        self.rows, self.fail_read, self.fail_write, self.written = list(rows), fail_read, fail_write, []

    def table(self, name):
        return FakeQuery(self, name)


def row(step, when: datetime, group=GROUP):
    return {"group_key": group, "step": step, "last_ok_at": when.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")}


def run(monkeypatch, tmp_path, db, pairs, now=NOW):
    monkeypatch.setattr(cli, "get_client", lambda: db)
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    monkeypatch.delenv("RUNNER_TEMP", raising=False)
    out = tmp_path / "verdict.txt"
    code = cli.main(["--group", GROUP, "--label", "배당주", "--out", str(out), *pairs], now=now)
    return code, (out.read_text(encoding="utf-8") if out.exists() else None)


def test_cli_holds_the_858_run(monkeypatch, tmp_path, capsys):
    # 12-12 저녁: KIND 셋 + 서학 ETF 가 실패했고, 넷 다 그날 아침 실행에서 성공했다.
    failed = KIND + ["fetch_seohak_etf.py"]
    db = FakeDb([row(s, kst(2026, 12, 12, 8, 31)) for s in failed + ["fetch_kr_dividends.py"]])
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    pairs = [f"{s}=failure" for s in failed] + ["fetch_kr_dividends.py=success"]
    monkeypatch.setattr(cli, "get_client", lambda: db)
    out = tmp_path / "verdict.txt"
    assert cli.main(["--group", GROUP, "--label", "배당주", "--out", str(out), *pairs], now=NOW) == 0
    assert out.read_text(encoding="utf-8") == "0\n\n"
    printed = capsys.readouterr().out
    assert printed.count("::warning title=배당주 수집 실패 · 알림 보류::") == 4
    assert "fetch_seohak_etf.py — 마지막 성공 12-12 08:31 KST · 0일 전. 2일 넘게 성공이 없으면 이슈를 엽니다" in printed
    # 성공한 스텝만 지금으로 적는다.
    assert db.written == [("pipeline_step_health", "group_key,step", [{"group_key": GROUP, "step": "fetch_kr_dividends.py", "last_ok_at": NOW.isoformat()}])]


def test_cli_alerts_only_the_stale_ones(monkeypatch, tmp_path):
    db = FakeDb([row("a.py", kst(2026, 12, 9, 17, 33)), row("b.py", kst(2026, 12, 12, 8, 31)), row("c.py", kst(2026, 12, 1), group="etf")])
    code, text = run(monkeypatch, tmp_path, db, ["a.py=failure", "b.py=failure", "c.py=failure", "d.py=success"])
    assert code == 0
    # c.py 의 기록은 다른 묶음 것이라 여기선 없는 것이다.
    assert text == "1\na.py(마지막 성공 12-09 17:33 KST · 3일 전), c.py(성공 기록 없음)\n"


def test_cli_with_no_failures_records_and_says_zero(monkeypatch, tmp_path):
    db = FakeDb()
    code, text = run(monkeypatch, tmp_path, db, ["a.py=success", "b.py=success"])
    assert (code, text) == (0, "0\n\n")
    assert [r["step"] for r in db.written[0][2]] == ["a.py", "b.py"]


def test_cli_gives_up_without_a_verdict_when_the_table_is_unreadable(monkeypatch, tmp_path, capsys):
    # 마이그레이션 108 전이거나 DB 가 안 닿는다. 판정 파일을 안 쓴다 — 워크플로가 예전처럼 전부 알린다.
    code, text = run(monkeypatch, tmp_path, FakeDb(fail_read=True), ["a.py=failure"])
    assert (code, text) == (2, None)
    assert "마지막 성공을 못 읽어 판정하지 않습니다" in capsys.readouterr().out


def test_cli_points_at_the_migration_when_the_table_is_missing(monkeypatch, tmp_path, capsys):
    # 운영 DB 가 실제로 준 응답이다(2026-12-13, 마이그레이션 108 전).
    class NoTable(FakeDb):
        def table(self, name):
            raise RuntimeError("{'message': \"Could not find the table 'public.pipeline_step_health' in the schema cache\", 'code': 'PGRST205'}")

    code, text = run(monkeypatch, tmp_path, NoTable(), ["a.py=failure"])
    assert (code, text) == (2, None)
    assert "migration_108_pipeline_step_health.sql" in capsys.readouterr().out


def test_load_last_ok_reads_the_timestamps_postgrest_gives():
    # PostgREST 는 소수점 아래 끝의 0 을 떼고 준다(자릿수가 그때그때 다르다). Z 로 끝나는 꼴도 읽는다.
    db = FakeDb([
        {"group_key": GROUP, "step": "a.py", "last_ok_at": "2026-12-12T09:16:23.12345+00:00"},
        {"group_key": GROUP, "step": "b.py", "last_ok_at": "2026-12-12T09:16:23+00:00"},
        {"group_key": GROUP, "step": "c.py", "last_ok_at": "2026-12-12T09:16:23.5Z"},
    ])
    got = step_health.load_last_ok(db, GROUP)
    assert {k: v.astimezone(KST).strftime("%m-%d %H:%M:%S") for k, v in got.items()} == {
        "a.py": "12-12 18:16:23", "b.py": "12-12 18:16:23", "c.py": "12-12 18:16:23",
    }


def test_cli_keeps_the_verdict_when_recording_fails(monkeypatch, tmp_path, capsys):
    db = FakeDb([row("a.py", kst(2026, 12, 12, 8, 31))], fail_write=True)
    code, text = run(monkeypatch, tmp_path, db, ["a.py=failure", "b.py=success"])
    assert (code, text) == (0, "0\n\n")
    assert "성공 기록을 못 했습니다" in capsys.readouterr().out


def test_cli_reads_the_overdue_marks(monkeypatch, tmp_path):
    marks = tmp_path / "runner"
    marks.mkdir()
    (marks / step_health.OVERDUE_FILE).write_text("a.py\n", encoding="utf-8")
    db = FakeDb([row("a.py", kst(2026, 12, 12, 8, 31))])
    monkeypatch.setattr(cli, "get_client", lambda: db)
    monkeypatch.setenv("RUNNER_TEMP", str(marks))
    out = tmp_path / "verdict.txt"
    assert cli.main(["--group", GROUP, "--label", "배당주", "--out", str(out), "a.py=failure"], now=NOW) == 0
    assert out.read_text(encoding="utf-8") == "1\na.py(스크립트 잣대로 이미 낡음)\n"


def test_cli_writes_the_step_summary(monkeypatch, tmp_path):
    db = FakeDb([row("a.py", kst(2026, 12, 12, 8, 31))])
    monkeypatch.setattr(cli, "get_client", lambda: db)
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    cli.main(["--group", GROUP, "--label", "배당주", "--out", str(tmp_path / "v.txt"), "a.py=failure", "b.py=failure"], now=NOW)
    text = summary.read_text(encoding="utf-8")
    assert "- `a.py` 알림 보류 · 마지막 성공 12-12 08:31 KST · 0일 전\n" in text
    assert "- `b.py` 이슈로 알림 · 성공 기록 없음\n" in text


def test_cli_rejects_a_malformed_pair(monkeypatch, tmp_path):
    with pytest.raises(SystemExit):
        run(monkeypatch, tmp_path, FakeDb(), ["a.py"])
