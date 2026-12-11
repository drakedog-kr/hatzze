"""krx_get 의 404 재시도 — 서버가 덜 올라온 404 는 기다리고, 안 풀리는 404 는 그대로 돌려준다.

2026-12-03 · 12-11 아침에 KRX 가 한 시간쯤 읽기 타임아웃이다가 404 를 줬고, 그 응답을 바로 받은 스크립트가
`raise_for_status()` 로 죽었다(#842 · #843 · #846). 12-03 은 9초 뒤 호출이 정상이었다.
"""

from __future__ import annotations

import pytest
import requests

import common.krx_client as m

URL = "https://data-dbg.krx.co.kr/svc/apis/idx/kospi_dd_trd"


class _Resp:
    def __init__(self, status: int):
        self.status_code = status

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise requests.exceptions.HTTPError(f"{self.status_code} Client Error")


@pytest.fixture
def krx(monkeypatch):
    """requests.get 을 준 답 순서대로 돌려주고, 잠든 초를 적는다. 답이 모자라면 테스트가 죽는다."""

    class Krx:
        def __init__(self):
            self.answers: list = []
            self.calls = 0
            self.slept: list[float] = []

        def get(self, url, params=None, headers=None, timeout=None):
            self.calls += 1
            a = self.answers.pop(0)
            if isinstance(a, Exception):
                raise a
            return _Resp(a)

    k = Krx()
    monkeypatch.setattr(m.requests, "get", k.get)
    monkeypatch.setattr(m.time, "sleep", k.slept.append)
    monkeypatch.setattr(m, "_not_found_gave_up", False)
    return k


def test_404_then_200_is_rescued(krx):
    # 12-03 꼴 — 404 두 번 뒤에 정상.
    krx.answers = [404, 404, 200]
    resp = m.krx_get(URL, "20261202")
    assert resp is not None and resp.status_code == 200
    assert krx.slept == [2, 4]
    assert m._not_found_gave_up is False


def test_404_to_the_end_returns_the_response_not_none(krx):
    # 정말 없어진 주소 — 날짜만 조용히 건너뛰면 안 된다. 호출자가 raise_for_status 로 죽을 수 있게 응답을 준다.
    krx.answers = [404] * m.KRX_MAX_RETRIES
    resp = m.krx_get(URL, "20261210")
    assert resp is not None and resp.status_code == 404
    assert krx.calls == m.KRX_MAX_RETRIES
    assert krx.slept == [2, 4, 8, 16, 20]
    with pytest.raises(requests.exceptions.HTTPError):
        resp.raise_for_status()


def test_after_giving_up_the_next_calls_do_not_wait(krx):
    # 날짜를 거슬러 열 번 부르는 호출자 — 50초를 한 번만 쓴다.
    krx.answers = [404] * m.KRX_MAX_RETRIES + [404, 404, 404]
    m.krx_get(URL, "20261210")
    waited = list(krx.slept)
    for day in ("20261209", "20261208", "20261207"):
        resp = m.krx_get(URL, day)
        assert resp is not None and resp.status_code == 404
    assert krx.slept == waited  # 더 안 잤다
    assert krx.calls == m.KRX_MAX_RETRIES + 3


def test_after_giving_up_a_200_still_comes_through(krx):
    krx.answers = [404] * m.KRX_MAX_RETRIES + [200]
    m.krx_get(URL, "20261210")
    resp = m.krx_get(URL, "20261209")
    assert resp is not None and resp.status_code == 200


def test_timeouts_then_404_on_last_attempt_does_not_mark_giving_up(krx):
    # 타임아웃만 이어지다 마지막 시도에 404 — 404 를 기다려 본 적이 없으니 다음 호출은 여전히 기다린다.
    timeout = requests.exceptions.ReadTimeout("read timeout=30")
    krx.answers = [timeout] * (m.KRX_MAX_RETRIES - 1) + [404]
    resp = m.krx_get(URL, "20261202")
    assert resp is not None and resp.status_code == 404
    assert m._not_found_gave_up is False

    krx.answers = [404, 200]
    resp = m.krx_get(URL, "20261202")
    assert resp is not None and resp.status_code == 200


def test_timeout_then_404_then_200(krx):
    # 장애가 풀리는 끝자락 — 타임아웃 · 404 · 정상 순서.
    krx.answers = [requests.exceptions.ReadTimeout("read timeout=30"), 404, 200]
    resp = m.krx_get(URL, "20261202")
    assert resp is not None and resp.status_code == 200
    assert krx.slept == [2, 4]


def test_401_is_returned_at_once(krx):
    # 미승인 — 기다려도 안 바뀐다.
    krx.answers = [401]
    resp = m.krx_get(URL, "20261210")
    assert resp is not None and resp.status_code == 401
    assert krx.calls == 1 and krx.slept == []


@pytest.mark.parametrize("status", [403, 500, 503])
def test_403_and_5xx_still_end_in_none(krx, status):
    # 예전 그대로 — 끝까지 안 되면 None(호출자가 그 날짜만 건너뛴다).
    krx.answers = [status] * m.KRX_MAX_RETRIES
    assert m.krx_get(URL, "20261210") is None
    assert krx.slept == [2, 4, 8, 16, 20]
    assert m._not_found_gave_up is False


def test_timeouts_to_the_end_still_end_in_none(krx):
    krx.answers = [requests.exceptions.ReadTimeout("read timeout=30")] * m.KRX_MAX_RETRIES
    assert m.krx_get(URL, "20261210") is None
