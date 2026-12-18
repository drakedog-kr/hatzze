"""KRX Open API(data-dbg.krx.co.kr) 요청 공통 재시도 헬퍼.

GitHub Actions 실행 환경(해외 클라우드)에서 한국 서버로 요청을 보낼 때 가끔
연결 자체가 타임아웃/실패하는 경우가 있다 — ECOS에서 먼저 발견해
fetch_buffett_index.py에 재시도 로직을 넣었고, fetch_leverage_etf_volume.py도
KRX 요청에 자체 재시도 로직(_get_with_retry)을 갖고 있었다. 이 두 재시도
로직이 스크립트마다 따로 구현돼 있었는데, 매일 워크플로우 실행 중 서로 다른
스크립트가 번갈아 이런 네트워크 타임아웃으로 실패하는 걸 확인하고(2026-07-13
확인, 매일 다른 스텝이 실패) 재시도 로직이 없던 나머지 KRX 호출 스크립트들
(fetch_kospi_high_gap.py, fetch_kospi_volume.py, fetch_kosdaq_ratio.py,
fetch_vkospi.py, fetch_market_cap_concentration.py, fetch_buffett_index.py의
시가총액 조회)에도 동일하게 적용하기 위해 공통 헬퍼로 뽑아냈다.

재시도 대상은 세 가지다: (1) 연결 자체가 실패하는 경우(타임아웃, 연결 거부 등,
requests.exceptions.RequestException), (2) 서버가 5xx(500/503 등 일시적 서버
오류)를 반환하는 경우, (3) **403 Forbidden**. 전부 KRX 쪽의 일시적 문제일 가능성이
높아 몇 초 간격으로 재시도하고, 끝까지 안 되면 None을 반환해 호출자가 그 날짜만
건너뛰게 한다.

403을 재시도에 넣은 이유(2026-07-23 추가): 2026-07-22 오후 실행에서 KRX 호출이
전부 403을 받아 8개 스크립트가 한꺼번에 죽었다(신고가·버핏·쏠림·거래대금·VKOSPI·
풋콜·레버리지·안전장치). 그런데 **같은 키로 같은 날 아침 실행은 성공**했고 국내에서
연속 호출해도 전부 200이라, 승인 문제가 아니라 해외 러너 IP에 대한 일시적 차단으로
보인다. 재시도해도 안 바뀌는 4xx로 분류해 즉시 포기하던 게 문제였다.

반면 401은 그대로 반환한다 — 그건 KRX가 "개별 서비스 미승인"에 쓰는 코드라
재시도해도 결과가 안 바뀌고, 호출자가 승인 안내 메시지를 내야 한다.

**404 도 재시도한다**(2026-12-11 추가). KRX 가 한동안 응답을 못 하다가 돌아오는 끝자락에 주소가 멀쩡한데도
404 를 준다. 2026-12-03 아침 실행은 08:04~09:56 KST 내내 읽기 타임아웃이다가 09:57:07 · 09:57:10 에 404 를
받았고, 그 응답을 그대로 받은 fetch_vkospi · fetch_put_call_ratio 가 `raise_for_status()` 로 죽었다. 같은 실행의
다음 KRX 호출(09:57:16~21)은 정상이었다 — 9초만 기다렸으면 됐다. 2026-12-11 아침에도 08:53:43~08:55:01 KST 에
일곱 스크립트가 같은 404 로 죽었다(#842 · #843 · #846). 주소는 코드에 박혀 있고 전날까지 200 이었으니 이 404 는
'없는 주소'가 아니라 서버가 덜 올라온 것이다.

다만 끝까지 404 면 None 이 아니라 **그 응답을 돌려준다.** 정말로 주소가 없어진 경우(서비스 폐지 · 경로 변경)에
날짜만 조용히 건너뛰면 스크립트가 성공으로 끝나 알림이 안 울린다. 응답을 받은 호출자는 예전과 똑같이 처리한다
(`raise_for_status()` 로 죽거나, 200 이 아니면 경고를 찍고 그날을 건너뛴다) — 달라지는 것은 그 전에 몇 번 더
물어본다는 것뿐이다.

⚠️ 기다려도 404 가 안 풀렸으면 **그 프로세스의 다음 호출부터는 404 를 기다리지 않는다**(`_not_found_gave_up`).
날짜를 거슬러 가며 여러 번 부르는 호출자가 있어서다(fetch_krx_stocks · fetch_etf_dividends 는 열 번,
fetch_kr_overnight 는 여섯 번, fetch_leverage_inverse 는 밀린 날 수만큼). 호출마다 50초씩 기다리면 스텝 제한
10~15분을 넘긴다. 2026-12-11 에는 404 가 1분 18초 넘게 이어졌다(위 일곱 번 · 그 뒤 08:56 까지도 KRX 스텝 둘이 값을
못 받았다) — 이런 날은 한 스크립트가 50초를 한 번만 쓰고 예전처럼 끝난다. 재시도가 구하는 것은 12-03 처럼 몇 초
만에 풀리는 404 다.

## 답이 없는 날은 빨리 접는다(2026-12-18)

KRX Open API 는 12월에만 세 번 아침 08:00 KST 부터 한두 시간 답하지 않았다(12-03 08:04~09:56 · 12-11 ~08:56 ·
12-18 08:00~09:18 — 내내 읽기 타임아웃). 그런 날 위의 여섯 번 재시도는 날짜 하나에 3분 50초를 쓴다(30초 × 6 + 백오프
50초). 날짜를 여러 개 도는 스크립트는 그만큼을 날짜 수만큼 쓴다 — 12-18 아침 fetch_turnover_concentration.py 는 날짜
17개에 타임아웃 106번, **73분**을 쓰고 하나도 못 받았다. 그 뒤 스텝이 전부 밀려 아침 화면 비우기와 개장 전 발송이
09:24 KST 에 나갔다(평소 08:10~08:35).

그래서 여섯 번을 다 써도 답이 없었으면 '답 없음'을 적어 두고, 그 뒤의 호출은 길게 기다리지 않는다.

    답 없음을 적은 뒤의 호출   짧게 떠본다 — KRX_PROBE_TIMEOUT_SEC 초로 KRX_PROBE_TRIES 번
        받았다               → 적은 것을 지우고 평소대로(그 응답을 돌려준다 · 404 면 위의 404 재시도로)
        못 받았다            → None. 그 프로세스는 KRX_PROBE_GAP_SEC 초 동안 묻지도 않고 None
    KRX_DOWN_TTL_SEC 가 지나도록 다시 못 받은 적이 없으면 적은 것을 잊는다(평소대로 여섯 번)

적는 곳은 러너의 임시 폴더($RUNNER_TEMP/krx-down)다 — 스텝이 다르면 프로세스가 달라서, 파일이 아니면 스크립트마다
3분 50초를 다시 쓴다. 잡이 다르면 러너도 폴더도 달라 서로 안 본다. 러너 밖(로컬)에서는 그 프로세스 안에서만 기억한다.
스크립트마다 첫 호출은 방금 다른 스크립트가 못 받았어도 **반드시 한 번은 떠본다** — 그 사이 돌아왔을 수 있다.

12-18 아침에 이랬다면: 처음 걸린 스크립트가 3분 50초를 쓰고, 나머지 KRX 스텝은 저마다 32초(15초 × 2 + 2초)에 끝난다
(tests/test_krx_outage.py 가 그 아침을 시계까지 흉내 내 다시 돌린다).

⚠️ 맞바꾼 것: 예전엔 오래 기다리다 보니 KRX 가 돌아온 뒤에 도는 스텝은 그 아침에 값을 받았다(12-18 은 VKOSPI ·
   레버리지 둘 등). 이제는 KRX 가 돌아오기 전에 스텝이 다 지나가, 그 아침의 KRX 값이 저녁 실행으로 넘어간다. 대신 아침
   화면과 발송이 제때 나간다. 스텝이 도는 사이에 돌아오면 그 뒤 스텝은 떠보기에서 답을 받고 평소대로 받는다.
⚠️ None 은 예전과 뜻이 같다 — '이 날짜는 못 받았다'. 호출자는 그대로다.
"""

from __future__ import annotations

import os
import time
from pathlib import Path

import requests

from common.config import KRX_API_KEY
from common.retry import backoff_delay

# 해외 러너→KRX 간헐 타임아웃 대응: 넉넉한 타임아웃 + 다회 재시도 + 지수 백오프.
KRX_REQUEST_TIMEOUT_SEC = 30
KRX_MAX_RETRIES = 6
KRX_RETRY_BASE_DELAY_SEC = 2
KRX_RETRY_MAX_DELAY_SEC = 20

# 이 프로세스에서 404 를 기다려 봤는데 끝까지 404 였다 — 다음 호출부터는 안 기다린다(모듈 주석).
_not_found_gave_up = False

# ── 답이 없는 날 빨리 접기(모듈 주석) ────────────────────────────────────────────────────────
KRX_DOWN_FILE = "krx-down"
# 마지막으로 못 받은 지 이만큼 지나면 적은 것을 잊는다.
KRX_DOWN_TTL_SEC = 30 * 60
# 떠보기 — 평소 응답은 몇 초 안에 온다. 한 번의 우연한 끊김으로 접지 않게 두 번 묻는다.
KRX_PROBE_TIMEOUT_SEC = 15
KRX_PROBE_TRIES = 2
# 못 받은 직후 같은 프로세스가 다시 묻지 않는 동안. 날짜를 거슬러 도는 호출자가 이 안에 다 지나간다.
KRX_PROBE_GAP_SEC = 30

# 이 프로세스가 아는 '답이 없던 때'와 '마지막으로 못 받은 때'(epoch 초).
_down_at: float | None = None
_missed_at: float | None = None
_clock = time.time


def _state_path() -> Path | None:
    tmp = os.environ.get("RUNNER_TEMP")
    return Path(tmp) / KRX_DOWN_FILE if tmp else None


def _down_since(now: float) -> float | None:
    """'답 없음'이 적혀 있고 아직 안 잊었으면 그 때. 파일을 못 읽으면 이 프로세스가 아는 것만 본다."""
    at = _down_at
    path = _state_path()
    if path is not None:
        try:
            on_disk = float(path.read_text(encoding="utf-8").strip())
            at = on_disk if at is None else max(at, on_disk)
        except (OSError, ValueError):
            pass
    return at if at is not None and 0 <= now - at < KRX_DOWN_TTL_SEC else None


def _mark_down(now: float) -> None:
    global _down_at, _missed_at
    _down_at = _missed_at = now
    path = _state_path()
    if path is not None:
        try:
            path.write_text(f"{now}\n", encoding="utf-8")
        except OSError as exc:
            print(f"[KRX] '답 없음'을 파일에 못 적었습니다({type(exc).__name__}) — 이 스크립트 안에서만 기억합니다")


def _clear_down() -> None:
    global _down_at, _missed_at
    _down_at = _missed_at = None
    path = _state_path()
    if path is not None:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass  # 남아도 다음 호출이 떠보고 지운다


def _probe(url: str, bas_dd: str, now: float) -> requests.Response | None:
    """'답 없음' 상태에서의 호출 한 번. 받으면 상태를 지우고 그 응답을, 못 받으면 None 을 준다(모듈 주석)."""
    if _missed_at is not None and 0 <= now - _missed_at < KRX_PROBE_GAP_SEC:
        print(f"[KRX] {bas_dd} 방금 답이 없었습니다 — 묻지 않고 이 날짜를 건너뜁니다")
        return None
    why = ""
    for attempt in range(1, KRX_PROBE_TRIES + 1):
        try:
            resp = requests.get(url, params={"basDd": bas_dd}, headers={"AUTH_KEY": KRX_API_KEY}, timeout=KRX_PROBE_TIMEOUT_SEC)
        except requests.exceptions.RequestException as e:
            why = str(e)
        else:
            if resp.status_code < 500 and resp.status_code != 403:
                _clear_down()
                print(f"[KRX] {bas_dd} 다시 답합니다 — 평소대로 묻습니다")
                return resp
            why = "일시 차단 403" if resp.status_code == 403 else f"서버 오류 {resp.status_code}"
        if attempt < KRX_PROBE_TRIES:
            time.sleep(KRX_RETRY_BASE_DELAY_SEC)
    _mark_down(_clock())
    print(f"[KRX] {bas_dd} 아직 답이 없어 이 날짜를 건너뜁니다(짧게 {KRX_PROBE_TRIES}번 물음): {why}")
    return None


def krx_get(url: str, bas_dd: str) -> requests.Response | None:
    """basDd 파라미터로 KRX API에 GET 요청을 보낸다.

    연결 실패(타임아웃 등)나 5xx 서버 오류 · 403 은 최대 KRX_MAX_RETRIES번 재시도하고,
    그래도 안 되면 None을 반환한다 — 호출자는 이 날짜만 건너뛰면 되고, 스크립트
    전체를 실패시키지 않아도 된다. 404 도 같은 횟수만큼 재시도하되 끝까지 404 면 그 응답을
    반환한다(모듈 주석). 그 밖의 4xx(401 등)는 재시도 없이 그대로 반환한다.

    앞선 호출(다른 스크립트 포함)이 여섯 번을 다 쓰고도 못 받았으면 길게 기다리지 않는다 — 짧게 떠보고,
    그래도 답이 없으면 바로 None 이다(모듈 주석 '답이 없는 날은 빨리 접는다').
    """
    global _not_found_gave_up
    if _down_since(_clock()) is not None:
        probed = _probe(url, bas_dd, _clock())
        if probed is None or probed.status_code != 404:
            return probed
        # 404 — 서버가 올라오는 중이다. 아래에서 평소대로 기다린다.
    last_error: str | None = None
    not_found_waits = 0
    for attempt in range(1, KRX_MAX_RETRIES + 1):
        try:
            resp = requests.get(
                url,
                params={"basDd": bas_dd},
                headers={"AUTH_KEY": KRX_API_KEY},
                timeout=KRX_REQUEST_TIMEOUT_SEC,
            )
        except requests.exceptions.RequestException as e:
            last_error = str(e)
            print(f"[KRX] {bas_dd} 요청 실패 ({attempt}/{KRX_MAX_RETRIES}): {e}")
            if attempt < KRX_MAX_RETRIES:
                time.sleep(backoff_delay(attempt, KRX_RETRY_BASE_DELAY_SEC, KRX_RETRY_MAX_DELAY_SEC))
            continue

        if resp.status_code >= 500 or resp.status_code == 403:
            last_error = (
                f"일시 차단 403" if resp.status_code == 403 else f"서버 오류 {resp.status_code}"
            )
            print(f"[KRX] {bas_dd} {last_error} ({attempt}/{KRX_MAX_RETRIES})")
            if attempt < KRX_MAX_RETRIES:
                time.sleep(backoff_delay(attempt, KRX_RETRY_BASE_DELAY_SEC, KRX_RETRY_MAX_DELAY_SEC))
            continue

        if resp.status_code == 404:
            if attempt < KRX_MAX_RETRIES and not _not_found_gave_up:
                # 서버가 덜 올라온 404(모듈 주석).
                print(f"[KRX] {bas_dd} 404 — 서버가 올라오는 중일 수 있어 다시 묻습니다 ({attempt}/{KRX_MAX_RETRIES})")
                not_found_waits += 1
                time.sleep(backoff_delay(attempt, KRX_RETRY_BASE_DELAY_SEC, KRX_RETRY_MAX_DELAY_SEC))
                continue
            if not_found_waits:
                # 기다렸는데도 404 다. 이 프로세스의 남은 호출은 기다리지 않고 바로 받는다.
                _not_found_gave_up = True

        return resp

    # 여섯 번을 다 써도 답이 없다. 뒤의 호출이 같은 시간을 또 쓰지 않게 적어 둔다(모듈 주석).
    _mark_down(_clock())
    print(
        f"[WARNING] {bas_dd} 요청이 {KRX_MAX_RETRIES}번 모두 실패해 이 날짜는 "
        f"건너뜁니다: {last_error}"
    )
    return None
