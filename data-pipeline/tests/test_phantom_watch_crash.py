"""급부상 유령 감시가 돌다 죽은 실행은 '유령 의심'이 아니다(2026-12-20 #872).

12-20 아침(KST) 실행에서 check_phantom_stocks.py 가 조회 시간 제한(57014)으로 죽었다. 의심도 죽은 것도 1 로 끝나던
때라 알림 스텝이 '⚠️ 급부상 카드에 유령 종목이 의심됩니다' 이슈에 "로그를 못 읽었습니다"라고 댓글을 달았다.

이 파일이 잡아 두는 것 셋:
  · 스크립트는 의심일 때만 EXIT_SUSPECT 로 끝나고, 워크플로가 그 숫자로 가른다
  · 죽은 실행은 '유령 의심' 이슈로 안 가고 마지막 성공 문턱(common/step_health.py · 묶음 키 phantom)으로 간다
  · 죽은 그 조회(common/channel_breadth._mentions_by_code)는 종목으로 좁힐 때 `(stock_code, id)` 키셋으로 읽는다

DB 는 부르지 않는다.
"""
import re
from pathlib import Path

import pytest

import check_phantom_stocks as cp
import common.channel_breadth as cb

WORKFLOW = (Path(__file__).resolve().parents[2] / ".github" / "workflows" / "daily-update.yml").read_text(encoding="utf-8")


def _step(name: str) -> str:
    """이름으로 스텝 하나의 글을 잘라 온다(다음 `- name:` 앞까지)."""
    start = WORKFLOW.index(f"      - name: {name}\n")
    nxt = WORKFLOW.find("\n      - name: ", start + 1)
    return WORKFLOW[start : nxt if nxt != -1 else len(WORKFLOW)]


# ── 끝나는 코드 ──────────────────────────────────────────────────────────────


def _card(reasons: list[str]) -> dict:
    return {
        "code": "009270", "name": "신원", "mentions": 4, "dup": 0.75, "traced": 1, "has_code": False,
        "risky": ["신원"], "reasons": reasons, "clusters": ["57126f97"],
    }


@pytest.fixture
def one_card(monkeypatch):
    """main() 이 DB 없이 카드 한 장만 보게 한다. 돌려줄 카드는 테스트가 채운다."""
    box: dict = {}
    monkeypatch.setattr(cp, "get_client", lambda: None)
    monkeypatch.setattr(cp, "load_tagger", lambda _db: None)
    monkeypatch.setattr(cp, "judged_from_env", lambda: {})
    monkeypatch.setattr(cp.surging, "window_end_for", lambda *_a, **_k: "2026-12-19")
    monkeypatch.setattr(cp, "run_once", lambda *_a, **_k: box["cards"])
    monkeypatch.setattr(cp.sys, "argv", ["check_phantom_stocks.py"])
    return box


def test_a_suspect_ends_with_its_own_exit_code(one_card, capsys):
    one_card["cards"] = [_card(["흔적 1/4"])]
    with pytest.raises(SystemExit) as stop:
        cp.main()
    assert stop.value.code == cp.EXIT_SUSPECT
    # 알림 스텝이 옮기는 줄 — '  - ' 로 여는 줄은 의심뿐이다
    assert "  - 신원(009270): 흔적 1/4" in capsys.readouterr().out


def test_a_clean_card_ends_with_zero(one_card, capsys):
    one_card["cards"] = [_card([])]
    cp.main()  # SystemExit 없이 돌아온다
    assert "이상 없음" in capsys.readouterr().out


def test_a_crash_does_not_end_with_the_suspect_code(one_card):
    # 파이썬은 잡히지 않은 예외에 1 로 끝난다. 의심 코드가 그 숫자(와 argparse 의 2)를 피해야 워크플로가 가른다.
    assert cp.EXIT_SUSPECT not in (0, 1, 2)

    def boom(*_a, **_k):
        raise RuntimeError("57014 canceling statement due to statement timeout")

    one_card["cards"] = None
    cp.run_once = boom  # one_card 가 monkeypatch 로 걸어 둔 자리라 테스트 뒤에 되돌아간다
    with pytest.raises(RuntimeError):
        cp.main()


# ── 워크플로 ─────────────────────────────────────────────────────────────────


def test_the_workflow_tells_a_suspect_from_a_crash_by_that_exit_code():
    step = _step("(텔레그램) 급부상 카드 유령 감시")
    assert "id: telegram_phantom" in step
    # 파이프 뒤의 tee 가 아니라 파이썬의 코드를 본다
    assert "code=${PIPESTATUS[0]}" in step
    assert f'{cp.EXIT_SUSPECT}) echo "result=suspect" >> "$GITHUB_OUTPUT"' in step
    assert '0) echo "result=clear" >> "$GITHUB_OUTPUT"' in step
    assert '*) echo "result=crashed" >> "$GITHUB_OUTPUT"' in step
    # 파이썬이 0 이 아닌 코드로 끝나도 case 까지 가야 한다 — 그 줄 앞에서 errexit 를 끈다
    assert step.index("set +e") < step.index("check_phantom_stocks.py | tee /tmp/phantom.log") < step.index("set -e")


def test_only_a_suspect_reaches_the_phantom_issue():
    step = _step("Alert on 급부상 유령 의심 (open/update GitHub issue)")
    cond = re.search(r"^        if: (.+)$", step, re.M).group(1)
    assert "steps.telegram_phantom.outputs.result == 'suspect'" in cond
    # 스텝이 실패했다는 것만으로 열면 죽은 실행이 같이 온다(#872 의 둘째 댓글)
    assert "outcome" not in cond


def test_a_crash_goes_to_the_last_success_threshold_under_its_own_title():
    health = _step("Summarize 급부상 유령 감시")
    assert "id: phantom_health" in health
    assert "step_health.py --group phantom" in health
    # 추출이 실패해 감시를 건너뛴 실행(result 가 비었다)은 안 센다
    assert "steps.telegram_phantom.outputs.result != ''" in health
    # 의심을 찾은 실행도 끝까지 돈 것이다 — 죽은 것만 실패로 넘긴다
    assert '= "crashed" ] && outcome=failure' in health
    assert '"check_phantom_stocks.py=$outcome"' in health

    alert = _step("Alert on 급부상 유령 감시 중단 (open/update GitHub issue)")
    assert "steps.phantom_health.outputs.failed == '1'" in alert
    assert 'title="⚠️ 급부상 유령 감시 중단"' in alert
    # 유령 의심 이슈와 제목이 달라야 서로의 열린 이슈에 댓글을 달지 않는다
    assert "유령 종목이 의심됩니다" not in alert


# ── 죽은 그 조회 ─────────────────────────────────────────────────────────────


class _Query:
    """_mentions_by_code 가 쓰는 PostgREST 꼴만 흉내 낸다 — in_ · order · limit · gt · gte · or_("열.gt.값,열.gt.값")."""

    def __init__(self, db):
        self.db, self.filters, self.orders, self.n, self.shape = db, [], [], None, []

    def select(self, _columns):
        return self

    def order(self, col):
        self.orders.append(col)
        return self

    def limit(self, n):
        self.n = n
        return self

    def in_(self, col, values):
        self.shape.append("in")
        self.filters.append(lambda r: r[col] in set(values))
        return self

    def gt(self, col, v):
        self.shape.append(f"gt:{col}")
        self.filters.append(lambda r: r[col] > v)
        return self

    def gte(self, col, v):
        self.shape.append(f"gte:{col}")
        self.filters.append(lambda r: r[col] >= v)
        return self

    def or_(self, expr):
        conds = [c.split(".", 2) for c in expr.split(",")]
        assert all(op == "gt" for _col, op, _v in conds)
        self.shape.append("or:" + ",".join(col for col, _op, _v in conds))
        self.filters.append(lambda r: any(r[col] > v for col, _op, v in conds))
        return self

    def execute(self):
        got = [r for r in self.db.rows if all(f(r) for f in self.filters)]
        got.sort(key=lambda r: tuple(r[c] for c in self.orders))
        page = [dict(r) for r in got[: self.n]]
        self.db.pages.append({"orders": tuple(self.orders), "shape": tuple(self.shape), "rows": len(page)})
        return type("R", (), {"data": page})()


class _DB:
    def __init__(self, rows):
        self.rows, self.pages = rows, []

    def table(self, name):
        assert name == "telegram_message_stocks"
        return _Query(self)


def _rows() -> list[dict]:
    """세 종목 13행. id 는 종목과 무관하게 섞여 있다(uuid 가 그렇다)."""
    plan = [("000270", 5), ("009270", 6), ("035720", 2)]
    rows, n = [], 0
    for code, count in plan:
        for i in range(count):
            n += 1
            rows.append({
                # 뒤집은 번호로 id 순과 종목 순이 어긋나게 한다
                "id": f"{(n * 7919) % 97:08d}-0000-0000-0000-000000000000",
                "channel_handle": f"ch{i % 3}", "message_id": 1000 + n, "stock_code": code, "method": "dict",
            })
    # 증권사 화자 행 — 그 증권사를 다룬 채널로 안 센다
    rows.append({"id": "99999999-0000-0000-0000-000000000000", "channel_handle": "house", "message_id": 1,
                 "stock_code": "009270", "method": "house"})
    return rows


def test_narrow_read_pages_by_stock_code_then_id(monkeypatch):
    monkeypatch.setattr(cb, "PAGE", 4)  # 한 종목(6행)이 쪽 경계에 걸치게
    db = _DB(_rows())

    got = cb._mentions_by_code(db, {"000270", "009270"})

    assert {c: len(v) for c, v in got.items()} == {"000270": 5, "009270": 6}  # 증권사 화자 행은 빠진다
    want = {(r["channel_handle"], r["message_id"]) for r in _rows() if r["stock_code"] == "009270" and r["method"] == "dict"}
    assert set(got["009270"]) == want and len(got["009270"]) == len(want)  # 쪽 경계에서 겹치거나 빠진 행이 없다
    assert "035720" not in got
    # 정렬은 필터와 같은 축이다 — id 만으로 끊으면 기본키를 걸으며 다른 종목 행까지 거르는 계획이 후보에 남는다
    assert all(p["orders"] == ("stock_code", "id") for p in db.pages)
    assert db.pages[0]["shape"] == ("in",)
    assert all(p["shape"] == ("in", "gte:stock_code", "or:stock_code,id") for p in db.pages[1:])
    assert [p["rows"] for p in db.pages] == [4, 4, 4, 0]  # 11행 + 증권사 화자 1행. 마지막 쪽이 꽉 차 한 번 더 묻는다


def test_wide_read_still_walks_the_whole_table_by_id(monkeypatch):
    # 종목이 상한을 넘으면 서버에서 안 좁히고 전부 받는다. 표 전체를 읽을 땐 기본키 걷기가 옳은 계획이라 id 순 그대로다.
    monkeypatch.setattr(cb, "PAGE", 5)
    monkeypatch.setattr(cb, "IN_LIST_MAX", 1)
    db = _DB(_rows())

    got = cb._mentions_by_code(db, {"000270", "009270"})

    assert {c: len(v) for c, v in got.items()} == {"000270": 5, "009270": 6}
    assert all(p["orders"] == ("id",) for p in db.pages)
    assert db.pages[0]["shape"] == () and all(p["shape"] == ("gt:id",) for p in db.pages[1:])
