"""KRX 시세를 못 받은 날 국내 ETF 를 어제 표로 거르는지(fetch_etf_dividends.main).

평소엔 그날 시세 목록에 없는 코드(상장폐지·만기·코드 변경)를 뺀다. 2026-10-10 에 KRX 가 403 을 주자 이 거름이
꺼져 상장폐지·만기 ETF 26개가 종가 없이 실렸다 — carry_close 는 어제 종가가 있던 코드만 채운다. 그날 검색창에
그 ETF 들이 떴다. 어제 표에 종가가 있던 코드만 싣고, 정리 단계는 평소처럼 돈다.

아래쪽은 시세 날짜가 뒤로 가지 않는지다. 2026-12-11 아침 KRX 가 사흘치에 타임아웃을 내고 12-07 만 주자, 못 받은 날을
휴장일처럼 건너뛰어 국내 968행의 종가가 12-09 치에서 12-07 치로 되돌아갔다(krx_latest · table_price_day_ahead).
"""
import sys
from datetime import date

import pytest

import fetch_etf_dividends as etf

TODAY = date(2026, 10, 10)


class _Q:
    def __init__(self, db):
        self.db, self.op, self.market, self.data = db, None, None, None

    def upsert(self, rows, on_conflict=None):
        self.db.upserted.extend(rows)
        return self

    def select(self, _cols):
        self.op = "select"
        return self

    def eq(self, _col, value):
        self.market = value
        return self

    def delete(self):
        self.op = "delete"
        return self

    def in_(self, _col, codes):
        self.db.deleted.extend(codes)
        return self

    def execute(self):
        if self.op == "select":
            self.data = [{"code": c} for c in self.db.stored.get(self.market, [])]
        return self


class _DB:
    def __init__(self, stored):
        self.stored, self.upserted, self.deleted = stored, [], []

    def table(self, _name):
        return _Q(self)


def _paid(code):
    return {"code": code, "name": f"ETF {code}", "record": "2026-09-30", "pay": "2026-10-02", "amount": 100.0, "kind": "이익분배", "issuer": "운용사"}


def _last(close):
    return {"close": close, "price_date": "2026-10-08" if close else None, "usdkrw": None, "usdkrw_date": None}


def _run(monkeypatch, latest, codes, last, stored, fails=None):
    db = _DB(stored)
    monkeypatch.setattr(sys, "argv", ["fetch_etf_dividends.py"])
    monkeypatch.setattr(etf, "today_kst", lambda: TODAY)
    monkeypatch.setattr(etf, "krx_latest", lambda start=None: None if start else latest)
    monkeypatch.setattr(etf, "seibro_history", lambda today: [_paid(c) for c in codes])
    monkeypatch.setattr(etf, "get_client", lambda: db)
    monkeypatch.setattr(etf, "load_last_quotes", lambda db, table, key: last)
    monkeypatch.setattr(etf, "tiger_taxable", lambda today: {})
    monkeypatch.setattr(etf, "stored_taxable", lambda db: {})
    monkeypatch.setattr(etf, "usdkrw", lambda: None)
    monkeypatch.setattr(etf, "FINNHUB_API_KEY", None)
    monkeypatch.setattr(etf, "US_ETFS", [])
    monkeypatch.setattr(etf, "MIN_ROWS_TO_PRUNE", 2)
    if fails is None:
        etf.main()
    else:
        monkeypatch.setattr(etf, "kr_last_received", lambda _db: TODAY)
        with pytest.raises(RuntimeError, match=fails):
            etf.main()
    return db


def test_krx_down_keeps_only_codes_with_yesterday_close(monkeypatch):
    # 069500·091160 은 어제 종가가 있다. 448600 은 어제 표에 종가 없이 남은 만기 ETF(10-10 의 26개 꼴),
    # 0099X0 은 어제 표에 없던 코드다. 100000 은 지난 1년 지급이 끊겨 이번 분배 내역에 없다.
    codes = ["069500", "091160", "448600", "0099X0"]
    last = {"069500": _last(40000.0), "091160": _last(12500.0), "448600": _last(None), "100000": _last(9000.0)}
    db = _run(monkeypatch, None, codes, last, {"KR": ["069500", "091160", "448600", "100000"]})
    by_code = {r["code"]: r for r in db.upserted}
    assert set(by_code) == {"069500", "091160"}
    assert all(r["close"] for r in db.upserted)
    # 물려받은 종가는 그 종가의 날짜를 그대로 둔다(common/carry_quote.py).
    assert by_code["069500"]["close"] == 40000.0 and by_code["069500"]["price_date"] == "2026-10-08"
    assert by_code["069500"]["ttm_yield_pct"] == 0.25
    # 정리 단계는 평소처럼 돈다 — 이번에 안 나온 100000 과 종가 없이 남았던 448600 이 지워진다.
    assert sorted(db.deleted) == ["100000", "448600"]


def test_krx_down_and_table_unread_writes_no_kr(monkeypatch):
    # 어제 표까지 못 읽은 날은 국내를 하나도 안 싣는다. 국내가 문턱 밑이라 정리도 안 해 어제 행이 그대로 남는다.
    # 세이브로는 받았어도 국내가 안 움직였으니 실패로 끝난다.
    codes = ["069500", "091160", "448600"]
    db = _run(monkeypatch, None, codes, {}, {"KR": codes}, fails="시세가 붙은 종목이 없음")
    assert db.upserted == [] and db.deleted == []


def test_krx_up_uses_listing_not_yesterday(monkeypatch):
    # KRX 를 받은 날은 그날 시세 목록이 기준이다 — 어제 표에 없던 새 ETF 도 싣고, 목록에서 빠진 코드는 어제 종가가 있어도 뺀다.
    latest = ("2026-10-08", {"069500": {"ISU_CD": "069500", "TDD_CLSPRC": "41000"}, "0099X0": {"ISU_CD": "0099X0", "TDD_CLSPRC": "10000"}})
    codes = ["069500", "0099X0", "448600"]
    last = {"069500": _last(40000.0), "448600": _last(10000.0)}
    db = _run(monkeypatch, latest, codes, last, {"KR": ["069500", "448600"]})
    by_code = {r["code"]: r for r in db.upserted}
    assert set(by_code) == {"069500", "0099X0"}
    assert by_code["069500"]["close"] == 41000.0
    assert db.deleted == ["448600"]


class _Resp:
    def __init__(self, status, items=None):
        self.status_code, self.items = status, items or []

    def json(self):
        return {"OutBlock_1": self.items}


def _item(code, close, value=1000):
    return {"ISU_CD": code, "TDD_CLSPRC": str(close), "ACC_TRDVAL": str(value)}


def _krx(monkeypatch, by_day):
    """basDd → 응답. 여기 없는 날은 재시도가 다 실패한 날(krx_get 이 None)."""
    asked = []

    def fake(_url, bas_dd):
        asked.append(bas_dd)
        return by_day.get(bas_dd)

    monkeypatch.setattr(etf, "krx_get", fake)
    return asked


def test_krx_latest_stops_at_day_it_could_not_get(monkeypatch):
    # 2026-12-11 아침 꼴 — 12-11 은 공표 전이라 빈 응답, 12-10 · 12-09 · 12-08 은 타임아웃, 12-07 만 받아진다.
    asked = _krx(monkeypatch, {"20261211": _Resp(200), "20261207": _Resp(200, [_item("069500", 40000)])})
    assert etf.krx_latest(date(2026, 12, 11)) is None
    assert asked == ["20261211", "20261210"]  # 못 받은 12-10 에서 멈춘다 — 12-07 까지 내려가지 않는다


def test_krx_latest_stops_at_non_200(monkeypatch):
    # 끝까지 404 인 날은 krx_get 이 그 응답을 그대로 준다 — 이것도 못 받은 날이다.
    asked = _krx(monkeypatch, {"20261211": _Resp(404), "20261210": _Resp(200, [_item("069500", 40000)])})
    assert etf.krx_latest(date(2026, 12, 11)) is None
    assert asked == ["20261211"]


def test_krx_latest_walks_past_days_it_got_empty(monkeypatch):
    # 받아진 휴장일(빈 응답 · 행은 와도 거래대금 0)은 전처럼 건너뛴다 — 월요일 아침에 금요일 치를 찾는다.
    asked = _krx(monkeypatch, {
        "20261214": _Resp(200),
        "20261213": _Resp(200, [_item("069500", 41000, 0)]),
        "20261212": _Resp(200),
        "20261211": _Resp(200, [_item("069500", 41000)]),
    })
    day, by_code = etf.krx_latest(date(2026, 12, 14))
    assert day == "2026-12-11" and by_code["069500"]["TDD_CLSPRC"] == "41000"
    assert asked == ["20261214", "20261213", "20261212", "20261211"]


def test_table_price_day_ahead_looks_at_kr_codes_only():
    latest = ("2026-10-07", {"069500": {}, "091160": {}})
    us = {"close": 25.0, "price_date": "2026-10-09", "usdkrw": None, "usdkrw_date": None}
    assert etf.table_price_day_ahead(latest, {"069500": _last(40000.0), "SCHD": us}) == "2026-10-08"
    # 같은 날 · 더 늦은 날을 받았으면 평소대로 쓴다. 미국 ETF 의 날짜(10-09)는 세지 않는다.
    assert etf.table_price_day_ahead(("2026-10-08", latest[1]), {"069500": _last(40000.0), "SCHD": us}) is None
    assert etf.table_price_day_ahead(("2026-10-09", latest[1]), {"069500": _last(40000.0)}) is None
    # 견줄 것이 없는 날 — KRX 를 못 받았거나, 표를 못 읽었거나, 표에 종가 없이 남은 행뿐이거나.
    assert etf.table_price_day_ahead(None, {"069500": _last(40000.0)}) is None
    assert etf.table_price_day_ahead(latest, {}) is None
    assert etf.table_price_day_ahead(latest, {"069500": _last(None)}) is None


def test_krx_day_older_than_table_keeps_table_close(monkeypatch):
    # KRX 가 받아 둔 거래일(10-08)을 비워 줘 하루 앞(10-07)을 최신으로 준 날 — 못 받은 날과 같은 길로 간다.
    latest = ("2026-10-07", {"069500": {"ISU_CD": "069500", "TDD_CLSPRC": "39000"}, "0099X0": {"ISU_CD": "0099X0", "TDD_CLSPRC": "10000"}})
    codes = ["069500", "0099X0"]
    db = _run(monkeypatch, latest, codes, {"069500": _last(40000.0)}, {"KR": ["069500"]})
    by_code = {r["code"]: r for r in db.upserted}
    assert set(by_code) == {"069500"}  # 표에 종가가 있던 코드만
    assert (by_code["069500"]["close"], by_code["069500"]["price_date"]) == (40000.0, "2026-10-08")
    assert by_code["069500"]["ttm_yield_pct"] == 0.25
