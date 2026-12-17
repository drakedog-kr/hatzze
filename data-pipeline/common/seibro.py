"""세이브로(예탁결제원 증권정보포털)가 보낸 것이 서비스 답인지 가르고, 아니면 무엇이 왔는지 로그에 적을 말을 만든다.

fetch_etf_dividends.py(분배금)와 fetch_etf_info.py(총보수 · 설정일)가 쓴다. 둘 다 `callServletService.jsp` 에 XML 을
POST 하고 XML 을 받는다. 서비스 답은 맞는 자료가 없어도 `<result …>` 로 싸여 온다(2026-12-17 실측 — 없는 종목은
`result="0"` 에 빈 목록, 분배 건수는 `<LIST_CNT value="122"/>`).

## 왜 있나

2026-12-15 저녁부터 깃헙 러너에서 두 스크립트가 다섯 번 내리 자료를 못 받았다. 시간 초과가 아니라 1초 안에 200 으로 답이
왔고, 서울에서 보낸 같은 요청은 정상이었다. 그런데 분배금 쪽은 '못 받음', 총보수 쪽은 '빈 응답'이라고만 적어서 러너가
실제로 무엇을 받았는지(차단 안내인지 · 점검 화면인지 · 빈 결과인지) 로그로 알 수 없었다.
"""

from __future__ import annotations

import re

HEAD_CHARS = 200


def is_service_reply(text: str) -> bool:
    """서비스 답인가. 자료가 없다는 답도 서비스 답이다."""
    return "<result" in text


def describe(reply, raw: bytes) -> str:
    """받은 것을 한 줄로 — 상태 코드 · 형식 · 길이 · 앞 글자. reply 는 urlopen 이 준 응답이다."""
    return f"HTTP {reply.status} · {reply.headers.get('Content-Type')} · {len(raw):,}바이트 · 앞부분 {snippet(raw.decode('utf-8', 'ignore'))!r}"


def snippet(text: str) -> str:
    """로그 한 줄에 담을 앞부분. 줄바꿈 · 들여쓰기는 빈칸 하나로 줄인다."""
    return re.sub(r"\s+", " ", text).strip()[:HEAD_CHARS]
