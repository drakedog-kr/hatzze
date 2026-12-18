"""세이브로를 못 받은 날 — 무엇을 받았는지 적고, 조용히 성공으로 끝내지 않는다(2026-12-17).

12-15 저녁부터 세이브로가 깃헙 러너에 200 으로 자료가 아닌 답을 줬다. 분배금 수집은 국내를 건너뛰고 성공으로 끝나서
다섯 번 내리 못 받는 동안 알림이 없었고, 총보수 수집은 '화면 구조가 바뀌었다'는 틀린 말로 죽었다.
"""
import sys
from datetime import date, datetime, timedelta, timezone

import pytest

import fetch_etf_dividends as etf
import fetch_etf_info as info
from common import seibro
from common.step_health import judge, read_overdue

TODAY = date(2026, 12, 17)
BLOCK_PAGE = "<html>\n  <head><title>Access Denied</title></head>\n  <body>" + "x" * 900 + "</body></html>"
NO_DATA = '<?xml version="1.0"?>\n<result beforeServletCall="1" result="0">\n  <R002 type="java.util.Vector" value=""></R002></result>'
COUNT = '<?xml version="1.0"?>\n<result result="1"><LIST_CNT value="1"/></result>'
PAGE = (
    '<result result="1"><data><result><ISIN value="KR7069500007"/><KOR_SECN_NM value="KODEX 200"/><RGT_STD_DT value="20261215"/>'
    '<TH1_PAY_TERM_BEGIN_DT value="20261217"/><ESTM_STDPRC value="120"/><RGT_RSN_DTAIL_NM value="이익분배"/>'
    '<REP_SECN_NM value="삼성자산운용"/></result></data></result>'
)
KODEX = '<result result="1"><ISIN value="KR7069500007"/><KOR_SECN_NM value="KODEX 200"/><TOT_RECM_RATE value=".15"/></result>'


class _Reply:
    status = 200

    def __init__(self, text, ctype="text/xml; charset=UTF-8"):
        self.raw, self.headers = text.encode(), {"Content-Type": ctype}

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False

    def read(self):
        return self.raw


def _answers(monkeypatch, *replies):
    """urlopen 이 차례로 줄 답. 예외를 넣으면 던진다. 마지막 답을 되풀이한다. 부른 횟수를 담은 목록을 돌려준다."""
    calls = []

    def urlopen(_req, timeout=None):
        calls.append(timeout)
        r = replies[min(len(calls), len(replies)) - 1]
        if isinstance(r, Exception):
            raise r
        return r

    # 직접 묻는 길만 본다. 서울 경유는 test_seibro_relay.py.
    monkeypatch.delenv("SEIBRO_PROXY_URL", raising=False)
    monkeypatch.setattr(seibro.urllib.request, "urlopen", urlopen)
    for mod in (etf, info):
        monkeypatch.setattr(mod.time, "sleep", lambda _s: None)
    return calls


# ── 분배금: 무엇을 받았는지 ──────────────────────────────────────────────────────────────────


def test_month_reads_a_normal_reply(monkeypatch):
    _answers(monkeypatch, _Reply(COUNT), _Reply(PAGE))
    (r,) = etf.seibro_month(2026, 12)
    assert (r["code"], r["record"], r["pay"], r["amount"]) == ("069500", "2026-12-15", "2026-12-17", 120.0)


def test_month_says_what_came_instead_of_data(monkeypatch, capsys):
    calls = _answers(monkeypatch, _Reply(BLOCK_PAGE, "text/html"))
    assert etf.seibro_month(2026, 12) is None
    out = capsys.readouterr().out
    assert "서비스 답이 아닌 것" in out and "HTTP 200 · text/html · " in out and "앞부분 'Access Denied x" in out  # 화면은 보이는 글만
    assert max(len(line) for line in out.splitlines()) < 400  # 긴 답이 로그를 덮지 않는다
    assert len(calls) == 1  # 막힌 곳에 되풀이해 걸지 않는다


def test_month_says_so_when_count_is_missing(monkeypatch, capsys):
    _answers(monkeypatch, _Reply(NO_DATA))
    assert etf.seibro_month(2026, 12) is None
    assert "건수 칸이 없습니다" in capsys.readouterr().out


def test_month_says_why_it_was_cut(monkeypatch, capsys):
    calls = _answers(monkeypatch, TimeoutError("timed out"))
    assert etf.seibro_month(2026, 12) is None
    assert "세 번 다 끊겼습니다 — TimeoutError: timed out" in capsys.readouterr().out and len(calls) == 3


def test_empty_last_page_is_not_a_failure(monkeypatch):
    # 건수에는 들지만 날짜가 빈 건은 버린다. 그러면 자료 없는 다음 쪽까지 한 번 더 묻는데, 그 답은 실패가 아니다.
    no_pay_date = PAGE.replace('<TH1_PAY_TERM_BEGIN_DT value="20261217"/>', '<TH1_PAY_TERM_BEGIN_DT value=""/>')
    calls = _answers(monkeypatch, _Reply(COUNT), _Reply(no_pay_date), _Reply(NO_DATA))
    assert etf.seibro_month(2026, 12) == [] and len(calls) == 3


# ── 분배금: 실패로 끝내기 ────────────────────────────────────────────────────────────────────


class _Q:
    def __init__(self, db):
        self.db, self.cols = db, ""

    def upsert(self, rows, on_conflict=None):
        self.db.upserted.extend(rows)
        return self

    def select(self, cols):
        self.cols = cols
        return self

    def __getattr__(self, _name):  # eq · order · limit · delete · in_
        return lambda *_a, **_kw: self

    def execute(self):
        self.data = [{"computed_for": self.db.kr_day}] if self.cols == "computed_for" and self.db.kr_day else []
        return self


class _DB:
    def __init__(self, kr_day):
        self.kr_day, self.upserted = kr_day, []

    def table(self, _name):
        return _Q(self)


def _run(monkeypatch, tmp_path, db, hist, *argv):
    paid = [{"ex": "2026-09-20", "record": "2026-09-20", "pay": "2026-09-29", "amount": 0.5}]
    monkeypatch.setenv("RUNNER_TEMP", str(tmp_path))
    monkeypatch.setattr(sys, "argv", ["fetch_etf_dividends.py", *argv])
    monkeypatch.setattr(etf, "today_kst", lambda: TODAY)
    monkeypatch.setattr(etf, "krx_latest", lambda start=None: ("2026-12-16", {"069500": {"ISU_CD": "069500", "TDD_CLSPRC": "40000"}}))
    monkeypatch.setattr(etf, "seibro_history", lambda _today: hist)
    monkeypatch.setattr(etf, "get_client", lambda: db)
    monkeypatch.setattr(etf, "load_last_quotes", lambda *_a: {})
    monkeypatch.setattr(etf, "tiger_taxable", lambda _today: {})
    monkeypatch.setattr(etf, "stored_taxable", lambda _db: {})
    monkeypatch.setattr(etf, "kr_young", lambda _today, _db: ({"069500"}, set()))
    monkeypatch.setattr(etf, "usdkrw", lambda: None)
    monkeypatch.setattr(etf, "FINNHUB_API_KEY", None)
    monkeypatch.setattr(etf, "US_ETFS", [{"code": "SCHD", "name_ko": "SCHD", "name_en": "SCHD", "cadence": "분기", "source": "x"}])
    monkeypatch.setattr(etf, "dividend_page", lambda _code, _kind: (paid, {}))
    etf.main()


HIST = [{"code": "069500", "name": "KODEX 200", "record": "2026-12-15", "pay": "2026-12-17", "amount": 120.0, "kind": "이익분배", "issuer": "삼성자산운용"}]


def test_normal_day_ends_well(monkeypatch, tmp_path):
    db = _DB("2026-12-16")
    _run(monkeypatch, tmp_path, db, HIST)
    assert {r["code"] for r in db.upserted} == {"069500", "SCHD"} and read_overdue() == set()


@pytest.mark.parametrize("kr_day, days, overdue", [("2026-12-17", 0, False), ("2026-12-15", 2, False), ("2026-12-14", 3, True)])
def test_missing_kr_fails_after_saving_us(monkeypatch, tmp_path, kr_day, days, overdue):
    db = _DB(kr_day)
    with pytest.raises(RuntimeError, match=f"표의 국내 값은 {kr_day} 에 받은 것이다\\({days}일 전\\)"):
        _run(monkeypatch, tmp_path, db, None)
    assert [r["code"] for r in db.upserted] == ["SCHD"]  # 미국은 저장했다
    assert read_overdue() == ({"fetch_etf_dividends.py"} if overdue else set())


def test_missing_kr_with_empty_table_fails(monkeypatch, tmp_path):
    with pytest.raises(RuntimeError, match="표에도 국내 행이 없다"):
        _run(monkeypatch, tmp_path, _DB(None), None)


def test_dry_run_does_not_fail(monkeypatch, tmp_path):
    db = _DB("2026-12-01")
    _run(monkeypatch, tmp_path, db, None, "--dry-run")
    assert db.upserted == [] and read_overdue() == set()


def test_one_miss_is_held_and_a_long_one_alerts():
    # 실패로 끝내도 한두 번 못 받은 것으로는 이슈가 안 열린다. 12-15 아침이 마지막 성공이면 12-18 아침에 열린다.
    kst = timezone(timedelta(hours=9))
    ok = {"fetch_etf_dividends.py": datetime(2026, 12, 15, 8, 19, tzinfo=kst)}
    at = lambda d, h: judge({"fetch_etf_dividends.py": "failure"}, ok, datetime(2026, 12, d, h, tzinfo=kst))[0].alert  # noqa: E731
    assert [at(15, 18), at(16, 8), at(17, 18), at(18, 8)] == [False, False, False, True]


# ── 총보수 · 설정일 ──────────────────────────────────────────────────────────────────────────


def test_canary_passes_on_a_normal_reply(monkeypatch):
    _answers(monkeypatch, _Reply(KODEX))
    info.check_canary()


@pytest.mark.parametrize(
    "reply, said, logged",
    [
        (TimeoutError("timed out"), "KODEX 200 을 못 받았다", "세이브로 실패: timed out"),
        (_Reply(BLOCK_PAGE, "text/html"), "KODEX 200 을 못 받았다", "HTTP 200 · text/html · "),
        (_Reply(NO_DATA), "서울에서 같은 요청을 보내 볼 것", "이름 칸이 없습니다 — 앞부분"),
    ],
    ids=["끊김", "서비스 답이 아님", "칸이 없음"],
)
def test_canary_fails_and_says_which_kind(monkeypatch, capsys, reply, said, logged):
    _answers(monkeypatch, reply)
    with pytest.raises(RuntimeError, match=said):
        info.check_canary()
    assert logged in capsys.readouterr().out


def test_unknown_etf_is_still_an_empty_row(monkeypatch, capsys):
    # 세이브로에 없는 종목은 자료 없는 서비스 답이다. 예전처럼 조용히 '없는 종목'으로 친다.
    _answers(monkeypatch, _Reply(NO_DATA))
    assert info.to_row("0182R0", info.fetch_info("KR70182R0003")) is None and capsys.readouterr().out == ""
