"""버핏지수의 시가총액 기준일이 뒤로 가지 않는지(fetch_buffett_index).

행 날짜가 '계산한 날'이라 며칠 전 시가총액도 오늘 행에 들어간다(기준일은 details.source_date). KRX 를 못 받은 날을
휴장일처럼 건너뛰면 어제 행보다 옛 시가총액이 오늘 값이 된다 — 2026-12-11 아침 ETF 분배금 표에서 같은 꼴로 종가가
이틀 되돌아갔다(test_etf_krx_down.py 아래쪽).
"""
from datetime import date

import pytest
import requests

import fetch_buffett_index as m


class _Resp:
    """지수 시세 응답. cap 이 None 이면 코스피 행이 없는 날, "" 이면 행은 오는데 시가총액이 빈 날."""

    def __init__(self, cap=None, status=200):
        self.status_code = status
        self.records = [] if cap is None else [{"IDX_NM": "코스피", "MKTCAP": cap}, {"IDX_NM": "코스피 200", "MKTCAP": "1"}]

    def json(self):
        return {"OutBlock_1": self.records}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code} Client Error")


def _krx(monkeypatch, today, by_day):
    """basDd → 응답. 여기 없는 날은 재시도가 다 실패한 날(krx_get 이 None)."""
    asked = []

    def fake(_url, bas_dd):
        asked.append(bas_dd)
        return by_day.get(bas_dd)

    monkeypatch.setattr(m, "krx_get", fake)
    monkeypatch.setattr(m, "today_kst", lambda: today)
    return asked


def test_latest_market_cap_stops_at_day_it_could_not_get(monkeypatch):
    # 2026-12-11 아침 꼴 — 12-11 은 공표 전이라 빈 응답, 12-10 · 12-09 · 12-08 은 타임아웃, 12-07 만 받아진다.
    asked = _krx(monkeypatch, date(2026, 12, 11), {"20261211": _Resp(), "20261207": _Resp("4,300,392,482,274,439")})
    with pytest.raises(RuntimeError, match="20261210"):
        m.fetch_latest_market_cap()
    assert asked == ["20261211", "20261210"]  # 못 받은 12-10 에서 멈춘다 — 12-07 시가총액을 오늘 값으로 안 쓴다


def test_latest_market_cap_walks_past_days_it_got_empty(monkeypatch):
    # 받아진 빈 날(행이 없음 · 시가총액이 빔)은 전처럼 건너뛴다 — 월요일 아침에 금요일 치를 찾는다.
    asked = _krx(monkeypatch, date(2026, 12, 14), {
        "20261214": _Resp(),
        "20261213": _Resp(""),
        "20261212": _Resp(),
        "20261211": _Resp("4,312,220,087,693,515"),
    })
    assert m.fetch_latest_market_cap() == ("2026-12-11", 4312220087693515.0)
    assert asked == ["20261214", "20261213", "20261212", "20261211"]


def test_unapproved_and_missing_address_still_fail_loudly(monkeypatch):
    # 401(미승인) · 끝까지 404 는 전과 같이 예외다 — 날짜를 건너뛰지 않는다.
    _krx(monkeypatch, date(2026, 12, 11), {"20261211": _Resp(status=401)})
    with pytest.raises(PermissionError):
        m.fetch_latest_market_cap()
    _krx(monkeypatch, date(2026, 12, 11), {"20261211": _Resp(status=404)})
    with pytest.raises(requests.HTTPError):
        m.fetch_latest_market_cap()


def test_older_than_table():
    assert m.older_than_table("2026-12-07", 20261209)
    assert not m.older_than_table("2026-12-09", 20261209)  # 같은 기준일 — 주말 · 휴장일에 앞 거래일 값을 다시 쓰는 날
    assert not m.older_than_table("2026-12-10", 20261209)
    assert not m.older_than_table("2026-12-07", None)  # 표에 견줄 기준일이 없다(첫 실행 · 옛 행)


class _Q:
    def __init__(self, db):
        self.db = db

    def upsert(self, row, on_conflict=None):
        self.db.upserted.append(row)
        return self

    def select(self, _cols):
        return self

    def eq(self, *_a):
        return self

    def order(self, *_a, **_k):
        return self

    def limit(self, _n):
        return self

    def execute(self):
        self.data = self.db.latest
        return self


class _DB:
    def __init__(self, latest):
        self.latest, self.upserted = latest, []

    def table(self, _name):
        return _Q(self)


def _run(monkeypatch, found, latest):
    db = _DB(latest)
    monkeypatch.setattr(m, "get_client", lambda: db)
    monkeypatch.setattr(m, "ensure_indicator", lambda _client, meta: meta["slug"])
    monkeypatch.setattr(m, "today_kst", lambda: date(2026, 12, 11))
    monkeypatch.setattr(m, "fetch_latest_market_cap", lambda: found)
    monkeypatch.setattr(m, "fetch_annualized_gdp", lambda: ("2026Q3", 2.0e15))
    m.main()
    return db


def test_main_keeps_table_when_krx_day_is_older_than_table(monkeypatch):
    # KRX 가 받아 둔 거래일(12-09)을 비워 줘 12-08 을 최신으로 준 날 — 오늘 행을 안 쓴다(원본 · 버핏지수 둘 다).
    db = _run(monkeypatch, ("2026-12-08", 4.0e15), [{"date": "2026-12-10", "details": {"source_date": 20261209}}])
    assert db.upserted == []


def test_main_writes_today_row_with_source_date(monkeypatch):
    # 평소 — 어제 행보다 늦은 거래일을 받았다. 같은 기준일(주말 복사 행)과 표가 빈 첫 실행도 쓴다.
    for found_day, latest in (
        ("2026-12-10", [{"date": "2026-12-10", "details": {"source_date": 20261209}}]),
        ("2026-12-09", [{"date": "2026-12-10", "details": {"source_date": 20261209}}]),
        ("2026-12-10", []),
        ("2026-12-10", [{"date": "2026-12-10", "details": None}]),
    ):
        db = _run(monkeypatch, (found_day, 4.0e15), latest)
        raw, buffett = db.upserted
        assert (raw["indicator_id"], raw["date"], raw["raw_value"]) == ("kospi_market_cap_raw", "2026-12-11", 4.0e15)
        assert (buffett["indicator_id"], buffett["date"], buffett["raw_value"]) == ("buffett_index", "2026-12-11", 200.0)
        assert buffett["details"]["source_date"] == int(found_day.replace("-", ""))
