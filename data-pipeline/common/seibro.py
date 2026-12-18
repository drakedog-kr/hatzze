"""세이브로(예탁결제원 증권정보포털) 서비스 호출 — 어느 길로 묻는지, 받은 것이 서비스 답인지, 아니면 무엇이 왔는지.

fetch_etf_dividends.py(분배금)와 fetch_etf_info.py(총보수 · 설정일)가 쓴다. 둘 다 `callServletService.jsp` 에 XML 을
POST 하고 XML 을 받는다. 서비스 답은 맞는 자료가 없어도 `<result …>` 로 싸여 온다(2026-12-17 실측 — 없는 종목은
`result="0"` 에 빈 목록, 분배 건수는 `<LIST_CNT value="122"/>`).

## 서울 경유(2026-12-18)

세이브로는 2026-12-15 부터 해외 IP 의 접속을 막는다. 깃헙 러너(미국)에서 물으면 서비스 답 대신 그 안내 화면이 200 ·
text/html 로 온다(자동 취약점 탐색과 해킹 시도가 늘어 국내 IP 만 받는다는 내용 · 러너에서 직접 읽었다). 그날 저녁부터
러너는 두 스크립트 모두 한 번도 자료를 못 받았다(#866). 일시 장애가 아니라 정책이라 기다려도 돌아오지 않는다.

그래서 `SEIBRO_PROXY_URL`(사이트의 /api/seibro · 서울 icn1)이 있으면 그 길로 묻는다. 둘 다 없는 곳(로컬 · 국내 IP)은
예전처럼 직접 묻는다.
    SEIBRO_PROXY_URL     https://hatzze.fun/api/seibro
    SEIBRO_PROXY_SECRET  사이트의 SEIBRO_PROXY_SECRET(없으면 REVALIDATE_SECRET)과 같은 값 — 워크플로가 REVALIDATE_SECRET 을 넣는다
경유 응답에는 X-Seibro-Upstream 머리가 붙는다(app/api/seibro). 머리가 있으면 상태 코드와 본문이 세이브로의 것이다. 없으면
경유 자체의 실패다 — 그때는 같은 시도 안에서 직접 묻는다(비밀이 틀린 401 · 허락 밖 400 · 비밀 없는 503 · 라우트 없는 404
는 이 프로세스에서 다시 경유로 묻지 않는다).
⚠️ 서울에서도 안내 화면이 오면(사이트 서버의 IP 까지 막으면) 그 화면이 그대로 온다. `describe` 가 '서울 경유'와 '해외 IP
   접속 제한 안내'를 같이 적으니 로그 한 줄로 갈린다.
"""

from __future__ import annotations

import html
import http.client
import os
import re
import urllib.error
import urllib.request
from dataclasses import dataclass

URL = "https://seibro.or.kr/websquare/engine/proworks/callServletService.jsp"
UA = "hatzze/1.0 (+https://hatzze.fun; contact: support@hatzze.fun)"
TIMEOUT_SEC = 40
# 경유 라우트가 세이브로를 기다리는 시간(40초 · app/api/seibro/route.ts)보다 길게 둔다.
RELAY_TIMEOUT_SEC = 50
UPSTREAM_HEADER = "X-Seibro-Upstream"
# 경유 자체가 이 상태를 주면 다시 물어도 같다 — 이 프로세스에서는 직접만 묻는다.
RELAY_OFF_STATUSES = frozenset({400, 401, 404, 503})
# 해외 IP 안내 화면의 제목(2026-12-18 러너에서 받은 것).
OVERSEAS_NOTICE = "Access Restrictions for Overseas IP"
HEAD_CHARS = 200
VIA_RELAY = "서울 경유"
VIA_DIRECT = "직접"

_relay_off = False
_relay_announced = False


class RelayDown(OSError):
    """서울 경유가 이번 시도에 안 됐고 직접 길도 서비스 답을 못 받았다. 다시 걸어 볼 만한 실패라 끊김과 같이 다룬다."""


@dataclass(frozen=True)
class Reply:
    """받은 것. status · content_type · raw 는 세이브로의 것이고 via 는 어느 길로 받았는지다."""

    status: int
    content_type: str | None
    raw: bytes
    via: str

    @property
    def text(self) -> str:
        return self.raw.decode("utf-8", "ignore")


def _relay() -> tuple[str, str] | None:
    base = os.environ.get("SEIBRO_PROXY_URL", "").strip().rstrip("/")
    secret = os.environ.get("SEIBRO_PROXY_SECRET", "").strip()
    return (base, secret) if base and secret and not _relay_off else None


def _open(url: str, data: bytes, headers: dict[str, str], timeout: float, via: str) -> tuple[Reply, bool]:
    """POST 한 번 → (받은 것, 경유 머리가 붙었는가)."""
    with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=headers), timeout=timeout) as r:
        raw = r.read()
        return Reply(r.status, r.headers.get("Content-Type"), raw, via), r.headers.get(UPSTREAM_HEADER) is not None


def ask(body: str, referer: str) -> Reply:
    """서비스 호출 한 번 → 받은 것. 서울 경유가 있으면 그 길이 먼저다(머리말).

    끊김 · 오류 상태는 예외로 나간다(OSError · http.client.HTTPException) — 호출부가 다시 건다. 받은 것이 서비스 답인지는
    호출부가 `is_service_reply` 로 가른다. referer 는 그 서비스를 쓰는 세이브로 화면 주소다.
    """
    global _relay_off, _relay_announced
    data = body.encode("utf-8")
    headers = {"User-Agent": UA, "Referer": referer, "Content-Type": "application/xml; charset=UTF-8"}
    failure = ""
    relay = _relay()
    if relay:
        base, secret = relay
        try:
            reply, relayed = _open(base, data, {**headers, "Authorization": f"Bearer {secret}"}, RELAY_TIMEOUT_SEC, VIA_RELAY)
        except urllib.error.HTTPError as exc:
            if exc.headers is not None and exc.headers.get(UPSTREAM_HEADER) is not None:
                raise  # 세이브로가 서울에 준 오류 상태다. 러너에서 직접 물어도 안내 화면뿐이라 그대로 올린다.
            failure = f"{VIA_RELAY} 실패 HTTP {exc.code}"
            if exc.code in RELAY_OFF_STATUSES:
                print(f"[세이브로] {VIA_RELAY}가 {exc.code} 를 줘 이 실행에서는 직접 묻습니다")
                _relay_off = True
        except (OSError, http.client.HTTPException) as exc:
            failure = f"{VIA_RELAY} 요청 실패 {type(exc).__name__}"
        else:
            if relayed:
                if not _relay_announced:
                    print(f"[세이브로] {VIA_RELAY}로 묻습니다({base})")
                    _relay_announced = True
                return reply
            # 200 인데 경유 머리가 없다 — 우리 라우트의 답이 아니다(주소가 틀렸다).
            print(f"[세이브로] {VIA_RELAY} 주소가 라우트의 답을 주지 않아 이 실행에서는 직접 묻습니다 — {describe(reply)}")
            _relay_off = True
    reply, _ = _open(URL, data, headers, TIMEOUT_SEC, VIA_DIRECT)
    if failure and not _relay_off and not is_service_reply(reply.text):
        # 경유가 한 번 삐끗한 것이고 직접 길은 러너에서 안내 화면뿐이다. 그 화면을 답으로 돌려주면 호출부가 바로 접는다.
        raise RelayDown(f"{failure} · 직접은 {'해외 IP 접속 제한 안내' if is_overseas_notice(reply.text) else f'HTTP {reply.status} {reply.content_type}'}")
    return reply


def is_service_reply(text: str) -> bool:
    """서비스 답인가. 자료가 없다는 답도 서비스 답이다."""
    return "<result" in text


def is_overseas_notice(text: str) -> bool:
    """해외 IP 의 접속을 막는다는 안내 화면인가(머리말)."""
    return OVERSEAS_NOTICE in text


def describe(reply: Reply) -> str:
    """받은 것을 한 줄로 — 길(경유일 때만) · 상태 코드 · 형식 · 길이 · 앞 글자. 해외 IP 안내 화면이면 그렇다고 적는다."""
    via = f"{reply.via} · " if reply.via == VIA_RELAY else ""
    notice = " · 해외 IP 접속 제한 안내" if is_overseas_notice(reply.text) else ""
    return f"{via}HTTP {reply.status} · {reply.content_type} · {len(reply.raw):,}바이트{notice} · 앞부분 {snippet(reply.text)!r}"


def snippet(text: str) -> str:
    """로그 한 줄에 담을 앞부분. 줄바꿈 · 들여쓰기는 빈칸 하나로 줄인다.

    HTML 화면이면 보이는 글만 남긴다 — 안내 화면은 앞 6,000자가 스타일이라 그대로 자르면 무슨 화면인지 안 보였다(2026-12-18).
    서비스 답(XML)은 칸 이름이 곧 내용이라 그대로 둔다.
    """
    if re.search(r"<html[\s>]|<!doctype html", text[:2000], flags=re.I):
        seen = re.sub(r"<(style|script)\b.*?</\1\s*>|<!--.*?-->", " ", text, flags=re.S | re.I)
        seen = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", seen))).strip()
        if seen:
            return seen[:HEAD_CHARS]
    return re.sub(r"\s+", " ", text).strip()[:HEAD_CHARS]
