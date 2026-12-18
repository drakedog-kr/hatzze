"""KRX Open API 가 답하지 않는 날 — 여섯 번을 다 쓴 뒤로는 길게 기다리지 않는다(2026-12-18 · #867).

12-18 아침 KRX 는 08:00 KST 부터 09:18 쯤까지 읽기 타임아웃이었다. fetch_turnover_concentration.py 가 날짜 17개를 여섯 번씩
기다려 73분을 썼고, 그 뒤 스텝이 다 밀려 아침 화면 비우기와 개장 전 발송이 09:24 에 나갔다. 여기서는 시계를 흉내 내
그 아침을 다시 돌려 본다 — 요청이 타임아웃이면 그 시간만큼, 잠들면 그만큼 시계가 간다.
"""

from __future__ import annotations

import pytest
import requests

import common.krx_client as m

URL = "https://data-dbg.krx.co.kr/svc/apis/sto/stk_bydd_trd"
REAL_STATE_PATH = m._state_path  # conftest 가 테스트마다 갈아 끼우기 전의 것
# 재시도를 다 쓰는 데 드는 시간 — 30초 × 6 + 백오프 2 · 4 · 8 · 16 · 20.
FULL_WAIT = m.KRX_REQUEST_TIMEOUT_SEC * m.KRX_MAX_RETRIES + 50
PROBE_WAIT = m.KRX_PROBE_TIMEOUT_SEC * m.KRX_PROBE_TRIES + m.KRX_RETRY_BASE_DELAY_SEC


class _Resp:
    def __init__(self, status: int):
        self.status_code = status


class World:
    """KRX 와 시계. down_until 전에는 읽기 타임아웃, 그 뒤로는 1초 만에 200 이다. script 가 있으면 그 답을 먼저 쓴다."""

    def __init__(self):
        self.t = 1_800_000_000.0
        self.down_until = float("inf")
        self.script: list = []
        self.requests: list[tuple[str, float]] = []  # (basDd, timeout)

    def get(self, url, params=None, headers=None, timeout=None):
        self.requests.append((params["basDd"], timeout))
        if self.script:
            a = self.script.pop(0)
            if isinstance(a, Exception):
                self.t += timeout
                raise a
            self.t += 1
            return _Resp(a)
        if self.t < self.down_until:
            self.t += timeout
            raise requests.exceptions.ReadTimeout(f"Read timed out. (read timeout={timeout})")
        self.t += 1
        return _Resp(200)

    def sleep(self, sec):
        self.t += sec

    def new_script(self):
        """다음 스텝 — 프로세스가 바뀌어 변수는 비고 파일만 남는다."""
        m._down_at = m._missed_at = None
        m._not_found_gave_up = False


@pytest.fixture
def krx(monkeypatch, tmp_path):
    w = World()
    monkeypatch.setattr(m.requests, "get", w.get)
    monkeypatch.setattr(m.time, "sleep", w.sleep)
    monkeypatch.setattr(m, "_clock", lambda: w.t)
    monkeypatch.setattr(m, "_state_path", lambda: tmp_path / m.KRX_DOWN_FILE)
    monkeypatch.setattr(m, "_not_found_gave_up", False)
    w.file = tmp_path / m.KRX_DOWN_FILE
    return w


def test_the_full_wait_is_what_the_comment_says():
    assert FULL_WAIT == 230  # 3분 50초


def test_six_misses_are_written_down_and_the_next_date_is_not_asked(krx, capsys):
    start = krx.t
    assert m.krx_get(URL, "20261217") is None
    assert len(krx.requests) == m.KRX_MAX_RETRIES and krx.t - start == FULL_WAIT
    assert krx.file.exists()
    # 날짜를 거슬러 도는 호출자 — 남은 날짜는 요청 없이 지나간다.
    for day in ("20261216", "20261215", "20261214"):
        assert m.krx_get(URL, day) is None
    assert len(krx.requests) == m.KRX_MAX_RETRIES and krx.t - start == FULL_WAIT
    assert capsys.readouterr().out.count("묻지 않고 이 날짜를 건너뜁니다") == 3


def test_after_the_gap_it_asks_briefly(krx):
    m.krx_get(URL, "20261217")
    krx.t += m.KRX_PROBE_GAP_SEC
    before, start = len(krx.requests), krx.t
    assert m.krx_get(URL, "20261216") is None
    assert krx.requests[before:] == [("20261216", m.KRX_PROBE_TIMEOUT_SEC)] * m.KRX_PROBE_TRIES
    assert krx.t - start == PROBE_WAIT
    # 떠보고 못 받았으니 다시 그만큼은 묻지 않는다.
    assert m.krx_get(URL, "20261215") is None and len(krx.requests) == before + m.KRX_PROBE_TRIES


def test_the_next_script_always_asks_once(krx):
    # 방금 다른 스크립트가 못 받았어도 첫 호출은 떠본다 — 그 사이 돌아왔을 수 있다.
    m.krx_get(URL, "20261217")
    krx.new_script()
    before = len(krx.requests)
    assert m.krx_get(URL, "20261217") is None
    assert len(krx.requests) == before + m.KRX_PROBE_TRIES


def test_when_krx_is_back_the_probe_answer_is_used_and_the_note_is_gone(krx, capsys):
    m.krx_get(URL, "20261217")
    krx.new_script()
    krx.down_until = krx.t  # 돌아왔다
    before = len(krx.requests)
    resp = m.krx_get(URL, "20261217")
    assert resp is not None and resp.status_code == 200 and len(krx.requests) == before + 1
    assert not krx.file.exists() and "다시 답합니다" in capsys.readouterr().out
    # 그 뒤로는 평소대로 — 30초 타임아웃으로 묻는다.
    m.krx_get(URL, "20261216")
    assert krx.requests[-1] == ("20261216", m.KRX_REQUEST_TIMEOUT_SEC)


def test_one_chance_miss_in_the_probe_does_not_fold(krx):
    m.krx_get(URL, "20261217")
    krx.new_script()
    krx.script = [requests.exceptions.ReadTimeout("x"), 200]
    resp = m.krx_get(URL, "20261217")
    assert resp is not None and resp.status_code == 200 and not krx.file.exists()


@pytest.mark.parametrize("status", [500, 503, 403])
def test_an_error_status_in_the_probe_is_still_no_answer(krx, status):
    m.krx_get(URL, "20261217")
    krx.new_script()
    krx.script = [status, status]
    assert m.krx_get(URL, "20261217") is None and krx.file.exists()


def test_a_404_in_the_probe_goes_to_the_usual_404_wait(krx):
    # 돌아오는 끝자락의 404(12-18 은 2분쯤) — 서버가 답하기 시작했으니 '답 없음'은 지우고, 404 는 평소대로 기다린다.
    m.krx_get(URL, "20261217")
    krx.new_script()
    krx.script = [404, 404, 404, 200]
    resp = m.krx_get(URL, "20261217")
    assert resp is not None and resp.status_code == 200 and not krx.file.exists()
    assert [t for _, t in krx.requests[-3:]] == [m.KRX_REQUEST_TIMEOUT_SEC] * 3


def test_a_401_in_the_probe_is_returned_as_it_is(krx):
    # 미승인은 장애가 아니다 — 호출자가 승인 안내를 낸다.
    m.krx_get(URL, "20261217")
    krx.new_script()
    krx.script = [401]
    assert m.krx_get(URL, "20261217").status_code == 401 and not krx.file.exists()


def test_the_note_is_forgotten_after_the_ttl(krx):
    m.krx_get(URL, "20261217")
    krx.new_script()
    krx.t += m.KRX_DOWN_TTL_SEC
    before = len(krx.requests)
    assert m.krx_get(URL, "20261217") is None
    assert krx.requests[before:] == [("20261217", m.KRX_REQUEST_TIMEOUT_SEC)] * m.KRX_MAX_RETRIES


def test_off_the_runner_it_is_remembered_only_inside_the_script(krx, monkeypatch):
    monkeypatch.setattr(m, "_state_path", lambda: None)
    m.krx_get(URL, "20261217")
    assert m.krx_get(URL, "20261216") is None and len(krx.requests) == m.KRX_MAX_RETRIES
    krx.new_script()
    m.krx_get(URL, "20261217")
    assert len(krx.requests) == m.KRX_MAX_RETRIES * 2


def test_a_broken_note_is_not_read_as_down(krx):
    krx.file.write_text("어제\n", encoding="utf-8")
    krx.down_until = krx.t
    assert m.krx_get(URL, "20261217").status_code == 200
    assert krx.requests == [("20261217", m.KRX_REQUEST_TIMEOUT_SEC)]


def test_an_unwritable_note_does_not_break_the_call(krx, monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(m, "_state_path", lambda: tmp_path / "없는 폴더" / m.KRX_DOWN_FILE)
    assert m.krx_get(URL, "20261217") is None
    assert "파일에 못 적었습니다" in capsys.readouterr().out
    assert m.krx_get(URL, "20261216") is None and len(krx.requests) == m.KRX_MAX_RETRIES  # 이 스크립트 안에서는 기억한다


def test_the_note_lives_in_the_runner_temp_folder(monkeypatch, tmp_path):
    monkeypatch.setenv("RUNNER_TEMP", str(tmp_path))
    assert REAL_STATE_PATH() == tmp_path / "krx-down"
    monkeypatch.delenv("RUNNER_TEMP")
    assert REAL_STATE_PATH() is None


def test_a_healthy_day_is_untouched(krx):
    krx.down_until = krx.t
    for day in ("20261217", "20261216"):
        assert m.krx_get(URL, day).status_code == 200
    assert krx.requests == [("20261217", 30), ("20261216", 30)] and not krx.file.exists()


def test_a_short_blip_inside_the_retries_never_writes_the_note(krx):
    krx.script = [requests.exceptions.ReadTimeout("x")] * 3 + [200]
    assert m.krx_get(URL, "20261217").status_code == 200 and not krx.file.exists()


# ── 12-18 아침을 다시 돌려 본다 ──────────────────────────────────────────────────────────────

# update 잡이 08:00 KST 뒤에 차례로 도는 KRX 스텝과, 그 스텝이 거슬러 묻는 날짜 수. 잰 값은 거래대금 쏠림의 17(12-18 로그)뿐이고
# 나머지는 어림이다 — 못 받은 뒤의 날짜는 묻지 않고 지나가니 결과가 날짜 수에 달리지 않는다.
MORNING = [("fetch_buffett_index.py", 1), ("fetch_turnover_concentration.py", 17), ("fetch_kospi_volume.py", 5), ("fetch_vkospi.py", 5),
           ("fetch_put_call_ratio.py", 5), ("fetch_leverage_etf_volume.py", 5), ("fetch_leverage_inverse.py", 3), ("fetch_limit_up_breadth.py", 2)]


def _run_morning(krx, between_sec=10.0):
    """스텝을 차례로 돌린다 → 스텝별 (걸린 초, 받은 날짜 수). 스텝 사이는 between_sec 초다."""
    out = {}
    for name, days in MORNING:
        krx.new_script()
        start, got = krx.t, 0
        for d in range(days):
            got += m.krx_get(URL, f"202612{17 - d:02d}") is not None
        out[name] = (krx.t - start, got)
        krx.t += between_sec
    return out


def test_the_morning_of_1218_no_longer_stalls(krx):
    start = krx.t
    krx.down_until = start + 78 * 60  # 08:00 ~ 09:18
    took = _run_morning(krx)
    assert took["fetch_buffett_index.py"] == (FULL_WAIT, 0)  # 처음 걸린 스크립트만 끝까지 묻는다
    # 12-18 에 73분을 쓴 스텝.
    assert took["fetch_turnover_concentration.py"] == (PROBE_WAIT, 0)
    for name, _ in MORNING[1:]:
        assert took[name][0] <= PROBE_WAIT, name
    total = krx.t - start
    assert total < 9 * 60, f"{total / 60:.1f}분"
    # 예전에는 그 스텝 하나가 날짜마다 끝까지 물었다 — 17 × 3분 50초(12-18 에 잰 것은 73분).
    assert 17 * FULL_WAIT > 60 * 60


def test_steps_that_run_after_krx_is_back_get_their_data(krx):
    # 처음 두 스텝이 도는 사이에 돌아온 날(4분 30초 뒤) — 셋째 스텝부터는 떠보기에서 답을 받고 평소대로 다 받는다.
    krx.down_until = krx.t + 270
    took = _run_morning(krx)
    assert took["fetch_buffett_index.py"][1] == 0 and took["fetch_turnover_concentration.py"][1] == 0
    for name, days in MORNING[2:]:
        assert took[name][1] == days, name
    assert not krx.file.exists()
