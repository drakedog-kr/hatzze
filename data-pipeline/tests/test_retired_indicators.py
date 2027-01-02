"""내린 지표가 점수 · 정체 감시 · 워크플로에서 다 빠졌는지, 공개가 내려가는지.

2027-01-02 디씨 주갤 감성 지수를 내렸다(이슈 #885). 원천이 봇 확인 화면 뒤로 들어가 수집기를 돌릴 수가 없어서, 공개를
수집기가 아니라 calculate_score 가 내린다(config.indicator_weights.RETIRED_WITHOUT_COLLECTOR).

- 점수(INDICATOR_THRESHOLDS 를 돈다)와 정체 감시(INDICATOR_WEIGHTS 를 돈다)가 같은 지표 집합을 본다.
- 내린 지표는 두 목록 어디에도 없다 — 한쪽에만 남으면 멈춘 값이 점수에 섞이거나 정체 감시가 발송을 막는다.
- 워크플로가 그 수집기를 부르지 않는다(부르면 저녁마다 403 으로 실패해 알림이 열린다).
- hide_retired 는 공개돼 있는 행만 내리고, 이미 내려간 행에는 쓰지 않는다.
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "data-pipeline"))
sys.path.insert(0, str(ROOT / "data-pipeline" / "scripts"))

import calculate_score as cs  # noqa: E402
import fetch_dcinside_stock as dc  # noqa: E402
from config.indicator_thresholds import INDICATOR_THRESHOLDS  # noqa: E402
from config.indicator_weights import INDICATOR_WEIGHTS, RETIRED_WITHOUT_COLLECTOR  # noqa: E402


class FakeTable:
    def __init__(self, rows, log):
        self.rows, self.log, self.op, self.filters = rows, log, None, {}

    def select(self, cols):
        self.op = ("select", cols)
        return self

    def update(self, payload):
        self.op = ("update", payload)
        return self

    def in_(self, col, values):
        self.filters[col] = list(values)
        return self

    def eq(self, col, value):
        self.filters[col] = value
        return self

    def execute(self):
        self.log.append((self.op, dict(self.filters)))
        if self.op[0] == "select":
            return type("R", (), {"data": [r for r in self.rows if r["slug"] in self.filters["slug"]]})()
        return type("R", (), {"data": []})()


class FakeClient:
    def __init__(self, rows):
        self.rows, self.log = rows, []

    def table(self, name):
        assert name == "indicators"
        return FakeTable(self.rows, self.log)


def test_score_and_freshness_see_the_same_indicators():
    assert set(INDICATOR_WEIGHTS) == set(INDICATOR_THRESHOLDS)


def test_retired_indicator_is_in_neither_list():
    assert RETIRED_WITHOUT_COLLECTOR == ("dcinside_post_count",)
    for slug in RETIRED_WITHOUT_COLLECTOR:
        assert slug not in INDICATOR_WEIGHTS, slug
        assert slug not in INDICATOR_THRESHOLDS, slug
        assert slug not in cs.INDICATOR_ORDER, slug


def test_weight_sum_after_retiring_dcinside():
    # 나머지 28개는 그대로 두고 합만 줄였다(36.5 − 2.0). 무게를 다시 나눠 줄 때는 이 숫자와 머리말의 실측을 같이 고친다.
    assert len(INDICATOR_WEIGHTS) == 28
    assert abs(sum(INDICATOR_WEIGHTS.values()) - 34.5) < 1e-9


def test_collector_meta_keeps_the_indicator_hidden():
    assert dc.INDICATOR_META["slug"] == "dcinside_post_count"
    assert dc.INDICATOR_META["is_public"] is False


def test_workflows_do_not_run_the_blocked_collector():
    for wf in sorted((ROOT / ".github" / "workflows").glob("*.yml")):
        text = wf.read_text()
        runs = [m for m in re.findall(r"^\s*(?:run: )?python .*fetch_dcinside_stock\.py.*$", text, flags=re.M)]
        assert not runs, f"{wf.name}: {runs}"
    daily = (ROOT / ".github" / "workflows" / "daily-update.yml").read_text()
    assert "steps.dcinside.outcome" not in daily
    assert '"fetch_dcinside_stock.py"' not in daily


def test_hide_retired_lowers_only_public_rows():
    client = FakeClient([
        {"id": "a", "slug": "dcinside_post_count", "is_public": True},
        {"id": "b", "slug": "news_sentiment", "is_public": True},
    ])
    assert cs.hide_retired(client) == ["dcinside_post_count"]
    updates = [(op, f) for op, f in client.log if op[0] == "update"]
    assert updates == [(("update", {"is_public": False}), {"id": "a"})]


def test_hide_retired_writes_nothing_when_already_hidden():
    client = FakeClient([{"id": "a", "slug": "dcinside_post_count", "is_public": False}])
    assert cs.hide_retired(client) == []
    assert [op for op, _ in client.log if op[0] == "update"] == []


def test_hide_retired_tolerates_a_missing_row():
    client = FakeClient([])
    assert cs.hide_retired(client) == []
    assert len(client.log) == 1 and client.log[0][0][0] == "select"
