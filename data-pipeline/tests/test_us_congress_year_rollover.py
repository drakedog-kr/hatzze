"""하원 색인의 해 넘김(fetch_us_congress) — 2027-01-01 저녁 실행이 `2027FD.ZIP` 404 로 죽었다(이슈 #884).

색인은 접수한 해 단위라 새해 첫 신고가 올라오기 전에는 그 해 파일이 없다. 그 며칠은 작년 색인만 읽고 성공해야 하고,
그 밖의 404 는 전처럼 실패해야 한다(주소가 바뀐 것을 조용히 넘기면 화면이 소리 없이 낡는다).
"""
import datetime as dt
import urllib.error

import pytest

import fetch_us_congress as cg


def _rows(year, n=2):
    return [{"last": "A", "first": "B", "state_dst": "CA01", "filed": f"12/3{i}/{year}", "doc_id": f"2003{i:04d}", "year": year} for i in range(n)]


# ── 읽을 해 ─────────────────────────────────────────────────────────────
def test_mid_year_reads_this_year_only():
    assert cg.years_to_read(dt.date(2026, 8, 19), "2026-08-17") == [2026]


def test_new_year_reads_last_year_first_while_cutoff_is_in_last_year():
    # 그날 DB 의 최근 접수일이 2026-12-28 이었다 — 기준선 12-21 이 작년이라 2026 색인을 같이 읽는다.
    assert cg.years_to_read(dt.date(2027, 1, 1), "2026-12-28") == [2026, 2027]
    # 새해 접수분이 들어와도 기준선(−7일)이 작년이면 아직 둘 다다: 01-05 − 7일 = 12-29.
    assert cg.years_to_read(dt.date(2027, 1, 6), "2027-01-05") == [2026, 2027]


def test_back_to_one_year_once_cutoff_crosses_into_this_year():
    assert cg.years_to_read(dt.date(2027, 1, 10), "2027-01-08") == [2027]
    assert cg.years_to_read(dt.date(2027, 1, 20), "2027-01-19") == [2027]


def test_empty_table_reads_this_year_only():
    assert cg.years_to_read(dt.date(2027, 1, 1), None) == [2027]


def test_at_most_two_years_even_when_collection_stopped_for_long():
    assert cg.years_to_read(dt.date(2027, 3, 1), "2025-06-01") == [2026, 2027]


def test_cutoff_is_newest_minus_lookback():
    assert cg.cutoff_of("2026-12-28") == "2026-12-21"
    assert cg.cutoff_of("2027-01-05") == "2026-12-29"
    assert cg.cutoff_of(None) is None


@pytest.mark.parametrize(
    "day, expected",
    [
        (dt.date(2027, 1, 1), True),
        (dt.date(2027, 1, 14), True),
        (dt.date(2027, 1, 15), False),
        (dt.date(2027, 2, 1), False),
        (dt.date(2026, 12, 31), False),
    ],
)
def test_grace_is_the_first_fourteen_days_of_january(day, expected):
    assert cg.new_year_grace(day) is expected


# ── 색인 읽기: 어느 404 를 봐주나 ────────────────────────────────────────
def _reader(missing):
    def read(year):
        if year in missing:
            raise cg.IndexMissing(year)
        return _rows(year)

    return read


def test_missing_new_year_index_is_skipped_and_last_year_is_read(capsys):
    got = cg.read_indexes([2026, 2027], dt.date(2027, 1, 1), explicit=False, reader=_reader({2027}))
    assert [r["year"] for r in got] == [2026, 2026]
    assert "2027년 색인이 아직 없다" in capsys.readouterr().out


def test_both_years_are_read_once_the_new_index_opens():
    got = cg.read_indexes([2026, 2027], dt.date(2027, 1, 4), explicit=False, reader=_reader(set()))
    assert [r["year"] for r in got] == [2026, 2026, 2027, 2027]


def test_missing_new_year_index_after_the_grace_days_fails():
    with pytest.raises(SystemExit, match="2027"):
        cg.read_indexes([2026, 2027], dt.date(2027, 1, 15), explicit=False, reader=_reader({2027}))


def test_missing_last_year_index_fails():
    # 작년 것이 없으면 주소 체계가 바뀐 것이다 — 올해 것이 없다는 이유로 넘어가면 안 된다.
    with pytest.raises(SystemExit, match="2026"):
        cg.read_indexes([2026, 2027], dt.date(2027, 1, 1), explicit=False, reader=_reader({2026, 2027}))


def test_missing_index_fails_when_only_this_year_is_read():
    # 올해 접수분을 이미 받은 뒤(기준선이 올해)거나 평소의 404 — 1월 초여도 실패다.
    with pytest.raises(SystemExit):
        cg.read_indexes([2027], dt.date(2027, 1, 10), explicit=False, reader=_reader({2027}))
    with pytest.raises(SystemExit):
        cg.read_indexes([2026], dt.date(2026, 8, 19), explicit=False, reader=_reader({2026}))


def test_missing_index_for_an_explicit_year_fails():
    with pytest.raises(SystemExit):
        cg.read_indexes([2027], dt.date(2027, 1, 1), explicit=True, reader=_reader({2027}))


# ── 색인 ZIP 받기: '없다'와 '못 받았다'를 가른다 ─────────────────────────
def _http_error(code):
    return urllib.error.HTTPError("https://example.invalid/x.zip", code, "x", {}, None)


def test_404_is_index_missing_without_retry(monkeypatch):
    calls = []

    def urlopen(req, timeout=None):
        calls.append(req.full_url)
        raise _http_error(404)

    monkeypatch.setattr(cg.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(cg.time, "sleep", lambda s: None)
    with pytest.raises(cg.IndexMissing):
        cg.fetch_index_zip(2027)
    assert calls == ["https://disclosures-clerk.house.gov/public_disc/financial-pdfs/2027FD.ZIP"]


def test_other_failures_retry_then_exit(monkeypatch):
    calls = []

    def urlopen(req, timeout=None):
        calls.append(1)
        raise _http_error(503) if len(calls) % 2 else ConnectionResetError("reset")

    monkeypatch.setattr(cg.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(cg.time, "sleep", lambda s: None)
    with pytest.raises(SystemExit, match="못 받았다"):
        cg.fetch_index_zip(2026)
    assert len(calls) == 4


def test_success_after_a_reset_returns_the_bytes(monkeypatch):
    class Resp:
        def read(self):
            return b"zip-bytes"

    calls = []

    def urlopen(req, timeout=None):
        calls.append(1)
        if len(calls) == 1:
            raise ConnectionResetError("reset")
        return Resp()

    monkeypatch.setattr(cg.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(cg.time, "sleep", lambda s: None)
    assert cg.fetch_index_zip(2026) == b"zip-bytes"
    assert len(calls) == 2


def test_index_rows_carry_the_year_of_their_index(monkeypatch):
    import io
    import zipfile

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(
            "2026FD.txt",
            "Prefix\tLast\tFirst\tSuffix\tFilingType\tStateDst\tYear\tFilingDate\tDocID\r\n"
            "\tDoe\tJane\t\tP\tCA12\t2026\t12/30/2026\t20031234\r\n"
            "\tRoe\tRick\t\tO\tTX01\t2026\t12/30/2026\t10005678\r\n",
        )
    monkeypatch.setattr(cg, "fetch_index_zip", lambda year: buf.getvalue())
    rows = cg.index_rows(2026)
    assert rows == [{"last": "Doe", "first": "Jane", "state_dst": "CA12", "filed": "12/30/2026", "doc_id": "20031234", "year": 2026}]
