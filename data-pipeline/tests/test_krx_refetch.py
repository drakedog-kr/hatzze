"""common/krx_refetch · scripts/krx_refetch — KRX 아침 자료 다시 받기의 판단.

무엇이 밀렸나(plan) · KRX 가 답하나(wait) · 무엇을 받았나(gained) · 어느 화면을 비우나를 본다. 2026-12-18 낮의 운영 표를
그대로 옮겨 재현한다(그날 아침 KRX 가 08:00~09:18 답하지 않았다). DB 와 KRX 는 흉내 낸다 — 흉내 낸 DB 에는 쓰는 길이 없다.
"""
import json
import re
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
import requests

import krx_refetch as cli
from common import krx_refetch as core
from common.timeutil import KST

REPO = Path(__file__).resolve().parents[2]
TODAY = date(2026, 12, 18)  # 금요일. 기대 날짜는 12-17(목).


# ── 흉내 낸 DB — select 만 안다 ──────────────────────────────────────────────────────────────


class Query:
    def __init__(self, rows):
        self.rows = list(rows)
        self.n = None

    def select(self, _cols):
        return self

    def eq(self, col, val):
        self.rows = [r for r in self.rows if r.get(col) == val]
        return self

    def lt(self, col, val):
        self.rows = [r for r in self.rows if r.get(col) < val]
        return self

    def is_(self, col, val):
        assert val == "null"
        self.rows = [r for r in self.rows if r.get(col) is None]
        return self

    def order(self, col, desc=False):
        self.rows.sort(key=lambda r: r[col], reverse=desc)
        return self

    def limit(self, n):
        self.n = n
        return self

    def execute(self):
        return SimpleNamespace(data=self.rows[: self.n] if self.n is not None else self.rows)


class Db:
    def __init__(self, tables):
        self.tables = tables
        self.asked = []

    def table(self, name):
        self.asked.append(name)
        return Query(self.tables.get(name, []))


def world(*, indicators, prices, flows, seohak, reasons):
    """지표(slug → 최신 줄 날짜 또는 (날짜, source_date)) · 표 셋의 최신 날짜 · 등락 이유 줄(날짜 → 등락률 목록)."""
    ind, vals = [], []
    for i, (slug, latest) in enumerate(indicators.items()):
        ind.append({"id": f"id{i}", "slug": slug})
        if latest is None:
            continue
        day, src = latest if isinstance(latest, tuple) else (latest, None)
        vals.append({"indicator_id": f"id{i}", "date": "2026-12-01", "details": None})
        vals.append({"indicator_id": f"id{i}", "date": day, "details": {"source_date": src} if src else None})
    return Db(
        {
            "indicators": ind,
            "indicator_values": vals,
            "stock_price_daily": [{"date": d} for d in ("2026-12-15", prices)] if prices else [],
            "etf_flow_daily": [{"trade_date": flows}] if flows else [],
            "seohak_etf_daily": [{"trade_date": seohak}] if seohak else [],
            core.MOVE_REASON_TABLE: [
                {"date": day, "stock_code": f"{n:06d}", "change_rate": rate} for day, rates in reasons.items() for n, rate in enumerate(rates)
            ],
        }
    )


D16, D17 = "2026-12-16", "2026-12-17"
KRX_SLUGS = [t.key for t in core.TARGETS if t.kind == "indicator"]


def outage_morning():
    """2026-12-18 14:50 KST 의 운영 표. 지표 둘 · 종가 · 등락률 40줄 · ETF 둘이 하루 밀려 있었다."""
    ind = {s: D17 for s in KRX_SLUGS}
    ind["buffett_index"] = ("2026-12-18", 20261217)  # 행 날짜는 실행일이고 자료일은 details.source_date 다
    ind["turnover_concentration"] = D16
    ind["kospi_volume_surge"] = D16
    return world(indicators=ind, prices=D16, flows=D16, seohak=D16, reasons={D16: [1.2] * 40, D17: [None] * 40})


def usual_morning():
    """평소 아침 — 08:00 공표 뒤 아침 실행이 전부 받았다."""
    ind = {s: D17 for s in KRX_SLUGS}
    ind["buffett_index"] = ("2026-12-18", 20261217)
    return world(indicators=ind, prices=D17, flows=D17, seohak=D17, reasons={D16: [1.2] * 40, D17: [-0.4] * 40})


def behind(db, today=TODAY):
    return [r.key for r in core.measure(db, today) if r.behind]


# ── 기대 날짜 ────────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "today, expected",
    [
        (date(2026, 12, 18), "2026-12-17"),  # 금 → 목
        (date(2026, 12, 19), "2026-12-18"),  # 토 → 금(금요일치는 토요일 아침에 들어온다)
        (date(2026, 12, 20), "2026-12-18"),  # 일 → 금
        (date(2026, 12, 21), "2026-12-18"),  # 월 → 금
        (date(2026, 12, 26), "2026-12-24"),  # 성탄절 휴장 다음 날
        (date(2026, 9, 28), "2026-09-23"),  # 추석 연휴(9-24 · 9-25) 뒤 월요일
        (date(2027, 1, 4), "2026-12-30"),  # 연말 휴장(12-31) · 신정 뒤 월요일
    ],
)
def test_expected_date_is_the_last_trading_day_before_today(today, expected):
    assert core.expected_date(today) == expected


# ── 무엇이 밀렸나 ────────────────────────────────────────────────────────────────────────────


def test_outage_morning_names_exactly_what_was_missing():
    assert behind(outage_morning()) == [
        "stock_price_daily",
        core.MOVE_REASON_RATES,
        "turnover_concentration",
        "kospi_volume_surge",
        "etf_flow_daily",
        "seohak_etf_daily",
    ]


def test_outage_morning_runs_only_those_scripts_in_pipeline_order():
    assert core.scripts_to_run(core.measure(outage_morning(), TODAY)) == [
        "fetch_krx_price_history.py",
        "generate_move_reasons.py",
        "fetch_turnover_concentration.py",
        "fetch_kospi_volume.py",
        "fetch_etf_flows.py",
        "fetch_seohak_etf.py",
    ]


def test_usual_morning_has_nothing_to_do():
    readings = core.measure(usual_morning(), TODAY)
    assert [r.key for r in readings] == [t.key for t in core.TARGETS]
    assert behind(usual_morning()) == [] and core.scripts_to_run(readings) == []


@pytest.mark.parametrize("today", [date(2026, 12, 19), date(2026, 12, 20), date(2026, 12, 21)])
def test_weekend_and_monday_expect_friday(today):
    """금요일치(12-18)는 토요일 아침에 들어온다. 그게 있으면 일 · 월 아침에도 받을 것이 없다."""
    fri = "2026-12-18"
    ind = {s: fri for s in KRX_SLUGS}
    ind["buffett_index"] = (today.isoformat(), 20261218)
    got = world(indicators=ind, prices=fri, flows=fri, seohak=fri, reasons={fri: [0.3] * 40})
    assert behind(got, today) == []
    # 토요일 아침에 KRX 가 답하지 않았으면 그 주말 내내 밀린 것으로 본다(저녁 실행이 받기 전까지).
    ind = {s: D17 for s in KRX_SLUGS}
    missed = world(indicators=ind, prices=D17, flows=D17, seohak=D17, reasons={fri: [None] * 40})
    assert len(behind(missed, today)) == len(core.TARGETS)


def test_buffett_index_is_read_by_source_date_not_row_date():
    """버핏 지수는 줄 날짜가 실행일이다. KRX 시총이 이틀 전 것이면 오늘 줄이 있어도 밀린 것이다."""
    ind = {s: D17 for s in KRX_SLUGS}
    ind["buffett_index"] = ("2026-12-18", 20261216)
    db = world(indicators=ind, prices=D17, flows=D17, seohak=D17, reasons={D17: [0.1]})
    assert behind(db) == ["buffett_index"]


def test_a_target_with_no_rows_is_behind():
    ind = {s: D17 for s in KRX_SLUGS}
    ind["vkospi"] = None
    db = world(indicators=ind, prices=None, flows=D17, seohak=D17, reasons={})
    assert behind(db) == ["stock_price_daily", "vkospi"]


def test_move_reason_rates_look_only_at_the_latest_day_before_today():
    """오늘 줄(저녁에 만든다)과 그 앞 날의 빈 줄은 세지 않는다 — move_reason_rates_pending.py 와 같은 '어제 줄'."""
    ind = {s: D17 for s in KRX_SLUGS}
    db = world(indicators=ind, prices=D17, flows=D17, seohak=D17, reasons={D16: [None] * 3, D17: [0.5] * 40, "2026-12-18": [None] * 40})
    assert behind(db) == []
    rates = next(r for r in core.measure(db, TODAY) if r.key == core.MOVE_REASON_RATES)
    assert (rates.latest, rates.pending) == (D17, 0)


def test_two_targets_of_one_script_run_it_once():
    ind = {s: D17 for s in KRX_SLUGS}
    ind["leverage_etf_volume"] = D16
    ind["kospi200_futures_oi_raw"] = D16
    db = world(indicators=ind, prices=D17, flows=D17, seohak=D17, reasons={D17: [0.1]})
    assert core.scripts_to_run(core.measure(db, TODAY)) == ["fetch_leverage_etf_volume.py"]


def test_measuring_only_reads():
    """잰다고 표를 바꾸면 안 된다 — 흉내 낸 DB 에는 select 뿐이라 쓰려 들면 AttributeError 다."""
    db = outage_morning()
    core.measure(db, TODAY)
    assert set(db.asked) == {"indicators", "indicator_values", "stock_price_daily", "etf_flow_daily", "seohak_etf_daily", core.MOVE_REASON_TABLE}
    assert not any(hasattr(Query([]), w) for w in ("insert", "upsert", "update", "delete"))


# ── 무엇을 받았나 ────────────────────────────────────────────────────────────────────────────


def after_refetch(db, **moved):
    """밀려 있던 것만 다시 잰다(krx_refetch.py gained 와 같은 길)."""
    before = core.measure(db, TODAY)
    return before, core.measure(moved.get("now", db), TODAY, only={r.key for r in before if r.behind})


def test_everything_arrives_after_krx_is_back():
    before, after = after_refetch(outage_morning(), now=usual_morning())
    got = core.gained(before, after)
    assert got == [r.key for r in before if r.behind]
    assert core.groups_of(got) == [core.PRICES, core.INDICATORS, core.ETF]
    assert core.paths_for(core.groups_of(got)) == ["/kadera", "/theme", "/theme/[theme]", "/stock/[code]", "/", "/etf", "/etf/[code]", "/dividend"]


def test_nothing_arrives_means_nothing_changes():
    """KRX 가 답은 하는데 그 날짜를 아직 안 준다 — 스크립트는 돌았지만 표가 그대로다. 점수도 화면도 안 건드린다."""
    before, after = after_refetch(outage_morning())
    assert core.gained(before, after) == [] and core.paths_for([]) == []


def test_only_etf_arrives_touches_only_etf_screens():
    ind = {s: D17 for s in KRX_SLUGS}
    ind["turnover_concentration"] = D16
    ind["kospi_volume_surge"] = D16
    now = world(indicators=ind, prices=D16, flows=D17, seohak=D16, reasons={D17: [None] * 40})
    before, after = after_refetch(outage_morning(), now=now)
    got = core.gained(before, after)
    assert got == ["etf_flow_daily"] and core.groups_of(got) == [core.ETF]
    assert core.paths_for([core.ETF]) == ["/etf", "/etf/[code]", "/dividend"]


def test_one_indicator_is_enough_to_recalculate():
    ind = {s: D17 for s in KRX_SLUGS}
    ind["kospi_volume_surge"] = D16
    now = world(indicators=ind, prices=D16, flows=D16, seohak=D16, reasons={D17: [None] * 40})
    before, after = after_refetch(outage_morning(), now=now)
    assert core.groups_of(core.gained(before, after)) == [core.INDICATORS]
    assert core.paths_for([core.INDICATORS]) == ["/"]


def test_rates_count_as_gained_when_some_rows_fill():
    """40줄 가운데 일부만 채워져도 화면이 바뀐다. 하나도 못 채웠으면 받은 것이 아니다."""
    t = core.MOVE_REASON_RATES
    before = [core.Reading(t, D17, 40, True)]
    assert core.gained(before, [core.Reading(t, D17, 3, True)]) == [t]
    assert core.gained(before, [core.Reading(t, D17, 0, False)]) == [t]
    assert core.gained(before, [core.Reading(t, D17, 40, True)]) == []


def test_a_target_that_was_not_behind_is_never_counted():
    """밀리지 않았던 것이 그 사이 앞으로 갔어도(다른 실행이 썼다) 여기서 받은 것이 아니다."""
    before = [core.Reading("vkospi", D17, 0, False), core.Reading("etf_flow_daily", None, 0, True)]
    after = [core.Reading("vkospi", "2026-12-18", 0, False), core.Reading("etf_flow_daily", D17, 0, False)]
    assert core.gained(before, after) == ["etf_flow_daily"]


def test_readings_survive_the_plan_file():
    readings = core.measure(outage_morning(), TODAY)
    assert core.from_json(json.loads(json.dumps(core.to_json(readings)))) == readings


# ── 대상 표가 실제 파이프라인과 맞나 ─────────────────────────────────────────────────────────


def test_every_target_script_exists_and_writes_that_target():
    """대상 이름(지표 slug · 표 이름)이 그 스크립트에 적혀 있다 — 엉뚱한 스크립트를 돌리면 받아도 자료일이 안 움직인다."""
    for t in core.TARGETS:
        src = (REPO / "data-pipeline" / "scripts" / t.script).read_text(encoding="utf-8")
        name = core.MOVE_REASON_TABLE if t.kind == "rates" else t.key
        assert name in src, f"{t.script} 에 {name} 이 없다"


def test_every_target_script_is_one_the_daily_pipeline_runs():
    daily = (REPO / ".github/workflows/daily-update.yml").read_text(encoding="utf-8")
    for t in core.TARGETS:
        assert f"python data-pipeline/scripts/{t.script}" in daily, t.script


def test_groups_and_paths_cover_each_other():
    assert set(core.PATHS) == set(core.GROUPS) == {t.group for t in core.TARGETS}
    assert [t.group for t in core.TARGETS] == sorted((t.group for t in core.TARGETS), key=core.GROUPS.index), "TARGETS 는 묶음 순서로 적는다"
    for paths in core.PATHS.values():
        for p in paths:
            assert re.fullmatch(r"/|(/[a-z]+)(/\[[a-z]+\])?", p), p


# ── KRX 가 답할 때까지 ───────────────────────────────────────────────────────────────────────


class Clock:
    """흉내 낸 시계. 물을 때마다 준비한 답을 차례로 주고, 쉬면 그만큼 시각이 간다."""

    def __init__(self, answers, start="08:46"):
        h, m = map(int, start.split(":"))
        self.now = datetime(2026, 12, 18, h, m, tzinfo=KST)
        self.answers = list(answers)
        self.slept = []
        self.asked = []

    def ask(self, bas_dd):
        self.asked.append((self.now.strftime("%H:%M"), bas_dd))
        return (self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]), "흉내"

    def sleep(self, sec):
        self.slept.append(sec)
        self.now += timedelta(seconds=sec)

    def run(self, until):
        deadline = cli.deadline_of(until, self.now)
        return cli.wait_for_krx("20261217", deadline, ask=self.ask, sleep=self.sleep, now=lambda: self.now)


def test_krx_already_up_goes_straight_on():
    c = Clock([cli.UP])
    assert c.run("11:30") is True and c.slept == [] and c.asked == [("08:46", "20261217")]


def test_krx_comes_back_mid_morning():
    """12-18 처럼 09:18 에 돌아온다 — 3분마다 묻다가 답이 오면 90초 더 쉬고 받는다(돌아온 직후 2분쯤 404 였다)."""
    c = Clock([cli.DOWN] * 11 + [cli.UP])
    assert c.run("11:30") is True
    assert c.slept == [cli.POLL_SEC] * 11 + [cli.SETTLE_SEC]
    assert c.asked[-1][0] == "09:19"


def test_krx_answering_without_that_day_is_not_up():
    """답은 하는데 그 날짜 줄이 없다(공표 전 · 달력에 없는 휴장) — 받을 것이 없으니 기다린다."""
    c = Clock([cli.EMPTY, cli.EMPTY, cli.UP])
    assert c.run("11:30") is True and c.slept == [cli.POLL_SEC, cli.POLL_SEC, cli.SETTLE_SEC]


def test_gives_up_at_the_deadline():
    c = Clock([cli.DOWN])
    assert c.run("11:30") is False
    assert c.now.strftime("%H:%M") == "11:30" and sum(c.slept) == (11 * 60 + 30 - (8 * 60 + 46)) * 60
    assert c.slept[-1] < cli.POLL_SEC  # 마지막은 기한까지만 쉰다


def test_without_a_deadline_asks_once():
    c = Clock([cli.DOWN])
    assert c.run("") is False and c.slept == [] and len(c.asked) == 1


def test_started_after_the_deadline_asks_once():
    c = Clock([cli.DOWN], start="14:00")
    assert c.run("11:30") is False and c.slept == [] and len(c.asked) == 1
    c = Clock([cli.UP], start="14:00")
    assert c.run("11:30") is True


# ── KRX 에 한 번 묻기 ────────────────────────────────────────────────────────────────────────


def _resp(status, body):
    def js():
        if isinstance(body, Exception):
            raise body
        return body

    return SimpleNamespace(status_code=status, json=js)


@pytest.mark.parametrize(
    "resp, state",
    [
        (_resp(200, {"OutBlock_1": [{"IDX_NM": "코스피"}] * 54}), cli.UP),
        (_resp(200, {"OutBlock_1": []}), cli.EMPTY),
        (_resp(200, {}), cli.EMPTY),
        (_resp(404, {}), cli.DOWN),
        (_resp(200, ValueError("본문이 HTML")), cli.DOWN),
        (requests.exceptions.ReadTimeout("15초"), cli.DOWN),
        (requests.exceptions.ConnectionError("끊김"), cli.DOWN),
    ],
)
def test_probe_reads_one_light_answer(monkeypatch, resp, state):
    seen = {}

    def get(url, **kw):
        seen.update(url=url, **kw)
        if isinstance(resp, Exception):
            raise resp
        return resp

    monkeypatch.setattr(cli.requests, "get", get)
    assert cli.probe("20261217")[0] == state
    assert seen["params"] == {"basDd": "20261217"} and seen["timeout"] == cli.PROBE_TIMEOUT_SEC


# ── 명령줄 — 워크플로에 건네는 값 ────────────────────────────────────────────────────────────


@pytest.fixture
def runner(tmp_path, monkeypatch):
    """러너 흉내 — 스텝 출력 파일과 임시 폴더."""
    out = tmp_path / "output"
    out.touch()
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    monkeypatch.setenv("RUNNER_TEMP", str(tmp_path))
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)

    def outputs():
        pairs = dict(line.split("=", 1) for line in out.read_text(encoding="utf-8").splitlines())
        out.write_text("")
        return pairs

    return SimpleNamespace(dir=tmp_path, outputs=outputs)


def test_plan_tells_the_workflow_which_steps_to_run(runner):
    assert cli.cmd_plan(outage_morning(), TODAY) == 0
    got = runner.outputs()
    assert got["any"] == "true" and got["expected"] == D17
    assert json.loads(got["scripts"]) == core.scripts_to_run(core.measure(outage_morning(), TODAY))


def test_plan_on_a_usual_morning_stops_the_run(runner):
    assert cli.cmd_plan(usual_morning(), TODAY) == 0
    got = runner.outputs()
    assert got["any"] == "false" and json.loads(got["scripts"]) == []


def test_force_refetches_everything(runner):
    assert cli.cmd_plan(usual_morning(), TODAY, force=True) == 0
    got = runner.outputs()
    assert got["any"] == "true"
    assert json.loads(got["scripts"]) == list(dict.fromkeys(t.script for t in core.TARGETS))


def test_gained_hands_over_groups_and_paths(runner):
    cli.cmd_plan(outage_morning(), TODAY)
    runner.outputs()
    assert cli.cmd_gained(usual_morning(), TODAY) == 0
    assert runner.outputs() == {"any": "true", "prices": "true", "indicators": "true", "etf": "true"}
    assert (runner.dir / cli.PATHS_FILE).read_text().splitlines() == ["/kadera", "/theme", "/theme/[theme]", "/stock/[code]", "/", "/etf", "/etf/[code]", "/dividend"]


def test_gained_with_nothing_new_leaves_the_paths_file_empty(runner):
    cli.cmd_plan(outage_morning(), TODAY)
    runner.outputs()
    assert cli.cmd_gained(outage_morning(), TODAY) == 0
    assert runner.outputs() == {"any": "false", "prices": "false", "indicators": "false", "etf": "false"}
    assert (runner.dir / cli.PATHS_FILE).read_text() == ""


def test_gained_after_a_forced_plan_only_counts_what_moved(runner):
    """전부 다시 받기(--force)여도 자료일이 그대로인 것은 받은 것이 아니다 — 화면을 헛비우지 않는다."""
    cli.cmd_plan(usual_morning(), TODAY, force=True)
    runner.outputs()
    assert cli.cmd_gained(usual_morning(), TODAY) == 0
    assert runner.outputs()["any"] == "false"


def test_unreadable_db_fails_the_step(runner, monkeypatch):
    import common.supabase_client as sc

    def boom():
        raise RuntimeError("502")

    monkeypatch.setattr(sc, "get_client", boom)
    monkeypatch.setattr(cli, "today_kst", lambda: TODAY)
    assert cli.main(["plan"]) == 1 and cli.main(["gained"]) == 1
    assert runner.outputs() == {}


def test_wait_never_touches_the_db_and_always_ends_zero(runner, monkeypatch):
    import common.supabase_client as sc

    monkeypatch.setattr(sc, "get_client", lambda: pytest.fail("wait 는 DB 를 읽지 않는다"))
    monkeypatch.setattr(cli, "today_kst", lambda: TODAY)
    for state, up in ((cli.UP, "true"), (cli.DOWN, "false")):
        monkeypatch.setattr(cli, "probe", lambda bas_dd, s=state: (s, "흉내"))
        monkeypatch.setattr(cli, "wait_for_krx", lambda bas_dd, deadline, s=state: s == cli.UP)
        assert cli.main(["wait", "--until", ""]) == 0
        assert runner.outputs() == {"up": up}
