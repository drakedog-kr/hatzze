"""세이브로 서울 경유(2026-12-18 · #866) — 러너가 어느 길로 묻고, 그 길이 안 될 때 무엇을 하는지.

세이브로는 12-15 부터 해외 IP 를 막아, 러너에서 직접 물으면 서비스 답 대신 안내 화면이 200 으로 온다. 그래서 러너는
사이트의 /api/seibro(서울)에 맡긴다. 여기서는 common/seibro.py `ask` 와 그것을 쓰는 두 수집기를 본다.
라우트 쪽(비밀 · 허락한 서비스)은 tests/seibro-relay.test.ts.
"""
import http.client
import re
import urllib.error

import pytest

import fetch_etf_dividends as etf
import fetch_etf_info as info
from common import seibro

PROXY = "https://hatzze.fun/api/seibro"
SRC = "https://seibro.or.kr/websquare/control.jsp?w2xPath=/IPORTAL/user/etf/BIP_CNTS06030V.xml&menuNo=179"
BODY = '<reqParam action="a" task="t"></reqParam>'
COUNT = '<?xml version="1.0"?>\n<result result="1"><LIST_CNT value="1"/></result>'
PAGE = (
    '<result result="1"><data><result><ISIN value="KR7069500007"/><KOR_SECN_NM value="KODEX 200"/><RGT_STD_DT value="20261215"/>'
    '<TH1_PAY_TERM_BEGIN_DT value="20261217"/><ESTM_STDPRC value="120"/><RGT_RSN_DTAIL_NM value="이익분배"/>'
    '<REP_SECN_NM value="삼성자산운용"/></result></data></result>'
)
KODEX = '<result result="1"><ISIN value="KR7069500007"/><KOR_SECN_NM value="KODEX 200"/><TOT_RECM_RATE value=".15"/></result>'
# 러너가 받는 안내 화면의 꼴 — 머리에 긴 스타일이 있고 보이는 글은 뒤에 있다(12-18 러너에서 6,036바이트).
NOTICE = (
    "<!DOCTYPE html>\n<html lang=\"en\">\n<head><meta charset=\"utf-8\"><title>SERVICE NOTICE</title>\n<style>\n"
    + "  .box { margin: 0 auto; padding: 24px; }\n" * 120
    + "</style></head>\n<body><div class=\"box\"><h1>SERVICE NOTICE</h1>\n"
    "<h2>SEIBro Notice: Access Restrictions for Overseas IP Addresses</h2><p>Contact Information</p></div></body></html>"
)


class _Reply:
    status = 200

    def __init__(self, text, ctype="text/xml; charset=UTF-8", relayed=False):
        self.raw, self.headers = text.encode(), {"Content-Type": ctype}
        if relayed:
            self.headers[seibro.UPSTREAM_HEADER] = "200"

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False

    def read(self):
        return self.raw


def _http_error(url, code, upstream=False):
    hdrs = http.client.HTTPMessage()
    if upstream:
        hdrs[seibro.UPSTREAM_HEADER] = str(code)
    return urllib.error.HTTPError(url, code, "x", hdrs, None)


@pytest.fixture
def net(monkeypatch):
    """경유 · 직접 길이 줄 답을 차례로 정한다. 부른 요청(길 · 머리 · 본문 · 시간 상한)을 calls 에 담는다."""

    class Net:
        calls: list[dict] = []
        relay: list = []
        direct: list = []

        def paths(self):
            return [c["path"] for c in self.calls]

    n = Net()
    n.calls, n.relay, n.direct = [], [], []

    def urlopen(req, timeout=None):
        path = "경유" if req.full_url == PROXY else "직접"
        assert path == "경유" or req.full_url == seibro.URL
        n.calls.append({"path": path, "auth": req.get_header("Authorization"), "referer": req.get_header("Referer"), "ua": req.get_header("User-agent"), "body": req.data.decode(), "timeout": timeout})
        queue = n.relay if path == "경유" else n.direct
        r = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(r, Exception):
            raise r
        return r

    monkeypatch.setenv("SEIBRO_PROXY_URL", PROXY + "/")
    monkeypatch.setenv("SEIBRO_PROXY_SECRET", "s3cret")
    monkeypatch.setattr(seibro, "_relay_off", False)
    monkeypatch.setattr(seibro, "_relay_announced", False)
    monkeypatch.setattr(seibro.urllib.request, "urlopen", urlopen)
    for mod in (etf, info):
        monkeypatch.setattr(mod.time, "sleep", lambda _s: None)
    return n


# ── 길 고르기 ────────────────────────────────────────────────────────────────────────────────


def test_asks_through_seoul_when_configured(net, capsys):
    net.relay = [_Reply(COUNT, relayed=True)]
    reply = seibro.ask(BODY, SRC)
    assert (reply.via, reply.status, reply.text) == (seibro.VIA_RELAY, 200, COUNT)
    (call,) = net.calls
    assert call == {"path": "경유", "auth": "Bearer s3cret", "referer": SRC, "ua": seibro.UA, "body": BODY, "timeout": seibro.RELAY_TIMEOUT_SEC}
    seibro.ask(BODY, SRC)
    assert capsys.readouterr().out.count("서울 경유로 묻습니다") == 1  # 실행에 한 번만 적는다


def test_asks_directly_without_the_env(net, monkeypatch):
    # 로컬 · 국내 IP — 예전 그대로다.
    monkeypatch.delenv("SEIBRO_PROXY_URL")
    net.direct = [_Reply(COUNT)]
    assert seibro.ask(BODY, SRC).via == seibro.VIA_DIRECT
    (call,) = net.calls
    assert (call["path"], call["auth"], call["timeout"]) == ("직접", None, seibro.TIMEOUT_SEC)


def test_secret_never_goes_to_seibro(net):
    net.relay = [_http_error(PROXY, 401)]
    net.direct = [_Reply(COUNT)]
    seibro.ask(BODY, SRC)
    assert [(c["path"], c["auth"]) for c in net.calls] == [("경유", "Bearer s3cret"), ("직접", None)]


@pytest.mark.parametrize("code", sorted(seibro.RELAY_OFF_STATUSES))
def test_relay_refusal_turns_it_off_for_the_run(net, capsys, code):
    # 비밀이 틀림 · 허락 밖 · 비밀 없음 · 라우트 없음 — 다시 물어도 같다. 직접 길의 답을 그대로 준다.
    net.relay = [_http_error(PROXY, code)]
    net.direct = [_Reply(NOTICE, "text/html")]
    first, second = seibro.ask(BODY, SRC), seibro.ask(BODY, SRC)
    assert net.paths() == ["경유", "직접", "직접"] and first.via == second.via == seibro.VIA_DIRECT
    assert f"서울 경유가 {code} 를 줘 이 실행에서는 직접 묻습니다" in capsys.readouterr().out


def test_wrong_address_is_not_taken_as_an_answer(net, capsys):
    # 200 인데 경유 머리가 없다 — 우리 라우트가 준 것이 아니다.
    net.relay = [_Reply("<html><body>hello</body></html>", "text/html")]
    net.direct = [_Reply(COUNT)]
    assert seibro.ask(BODY, SRC).via == seibro.VIA_DIRECT and net.paths() == ["경유", "직접"]
    assert "라우트의 답을 주지 않아" in capsys.readouterr().out
    seibro.ask(BODY, SRC)
    assert net.paths() == ["경유", "직접", "직접"]


@pytest.mark.parametrize("failure", [_http_error(PROXY, 504), _http_error(PROXY, 500), TimeoutError("timed out"), http.client.RemoteDisconnected("x")], ids=["504", "500", "시간 초과", "끊김"])
def test_one_relay_slip_is_a_retryable_failure(net, failure):
    # 경유가 한 번 삐끗하면 직접 묻는다. 러너에서는 안내 화면뿐이라, 그걸 답으로 주지 않고 다시 걸 실패로 올린다.
    net.relay = [failure]
    net.direct = [_Reply(NOTICE, "text/html")]
    with pytest.raises(seibro.RelayDown, match="서울 경유 .*실패.* · 직접은 해외 IP 접속 제한 안내"):
        seibro.ask(BODY, SRC)
    assert net.paths() == ["경유", "직접"] and seibro._relay() is not None  # 경유는 켜 둔다


def test_relay_slip_falls_back_when_direct_works(net):
    net.relay = [_http_error(PROXY, 504)]
    net.direct = [_Reply(COUNT)]
    assert seibro.ask(BODY, SRC).text == COUNT


def test_seibro_error_through_seoul_is_raised_as_is(net):
    # 세이브로가 서울에 준 오류 상태다(경유 머리가 있다). 직접 길로 넘어가지 않는다.
    net.relay = [_http_error(PROXY, 500, upstream=True)]
    with pytest.raises(urllib.error.HTTPError) as exc:
        seibro.ask(BODY, SRC)
    assert exc.value.code == 500 and net.paths() == ["경유"]


# ── 수집기가 그 길로 받는다 ──────────────────────────────────────────────────────────────────


def test_dividends_month_through_seoul(net):
    net.relay = [_Reply(COUNT, relayed=True), _Reply(PAGE, relayed=True)]
    (r,) = etf.seibro_month(2026, 12)
    assert (r["code"], r["amount"]) == ("069500", 120.0) and net.paths() == ["경유", "경유"]


def test_dividends_retry_a_relay_slip(net):
    # 한 번 삐끗하고 다음 시도에 받는다 — 그 달을 버리지 않는다.
    net.relay = [_http_error(PROXY, 504), _Reply(COUNT, relayed=True), _Reply(PAGE, relayed=True)]
    net.direct = [_Reply(NOTICE, "text/html")]
    assert len(etf.seibro_month(2026, 12)) == 1 and net.paths() == ["경유", "직접", "경유", "경유"]


def test_dividends_give_up_after_three_slips(net, capsys):
    net.relay = [_http_error(PROXY, 504)]
    net.direct = [_Reply(NOTICE, "text/html")]
    assert etf.seibro_month(2026, 12) is None
    out = capsys.readouterr().out
    assert "세 번 다 끊겼습니다 — RelayDown: 서울 경유 실패 HTTP 504 · 직접은 해외 IP 접속 제한 안내" in out and net.paths().count("경유") == 3


def test_seoul_blocked_too_is_said_in_one_line(net, capsys):
    # 사이트 서버의 IP 까지 막힌 날 — 안내 화면이 경유로 온다. 되풀이해 걸지 않고 무엇이 왔는지 적는다.
    net.relay = [_Reply(NOTICE, "text/html", relayed=True)]
    assert etf.seibro_month(2026, 12) is None
    out = capsys.readouterr().out
    assert "서비스 답이 아닌 것을 받았습니다 — 서울 경유 · HTTP 200 · text/html · " in out and "바이트 · 해외 IP 접속 제한 안내 · 앞부분 'SERVICE NOTICE SERVICE NOTICE SEIBro Notice" in out
    assert net.paths() == ["경유"]


def test_info_canary_through_seoul(net):
    net.relay = [_Reply(KODEX, relayed=True)]
    info.check_canary()
    assert net.paths() == ["경유"]


def test_info_canary_says_the_notice(net, capsys):
    net.relay = [_http_error(PROXY, 401)]
    net.direct = [_Reply(NOTICE, "text/html")]
    with pytest.raises(RuntimeError, match="KODEX 200 을 못 받았다"):
        info.check_canary()
    out = capsys.readouterr().out
    assert "서울 경유가 401 를 줘" in out and "HTTP 200 · text/html · " in out and "해외 IP 접속 제한 안내" in out


# ── 라우트가 받아 주는 꼴 ────────────────────────────────────────────────────────────────────

# lib/seibro-relay.ts 의 HEAD_RE · MAX_BODY_BYTES · SEIBRO_SERVICES · seibroReferer 와 같은 잣대.
ROUTE_HEAD = re.compile(r'^<reqParam action="([A-Za-z0-9]+)" task="([A-Za-z0-9.]+)">')
ROUTE_SERVICES = {
    "ksd.safe.bip.cnts.etf.process.EtfExerInfoPTask": {"exerInfoDtramtPayStatPlistCnt", "exerInfoDtramtPayStatPlist"},
    "ksd.safe.bip.cnts.etf.process.EtfCompstInfoPTask": {"compstInfoSecnDetailList"},
}


def test_what_the_scripts_send_passes_the_route(net):
    net.relay = [_Reply(COUNT, relayed=True), _Reply(PAGE, relayed=True), _Reply(KODEX, relayed=True)]
    etf.seibro_month(2026, 12)
    info.fetch_info("KR7069500007")
    assert len(net.calls) == 3
    for call in net.calls:
        m = ROUTE_HEAD.match(call["body"])
        assert m and m.group(1) in ROUTE_SERVICES[m.group(2)], call["body"][:120]
        assert call["body"].endswith("</reqParam>") and len(call["body"].encode()) <= 2048
        assert call["referer"].startswith("https://seibro.or.kr/websquare/control.jsp?") and len(call["referer"]) <= 300


# ── 로그에 적는 말 ───────────────────────────────────────────────────────────────────────────


def test_snippet_shows_what_a_person_would_see():
    assert seibro.snippet(NOTICE).startswith("SERVICE NOTICE SERVICE NOTICE SEIBro Notice: Access Restrictions for Overseas IP Addresses Contact")
    assert len(seibro.snippet(NOTICE)) <= seibro.HEAD_CHARS and seibro.is_overseas_notice(NOTICE) and not seibro.is_service_reply(NOTICE)


def test_snippet_keeps_a_service_reply_as_it_is():
    # 서비스 답은 칸 이름이 곧 내용이다 — 태그를 걷으면 아무것도 안 남는다.
    assert seibro.snippet(COUNT) == '<?xml version="1.0"?> <result result="1"><LIST_CNT value="1"/></result>'
    assert seibro.snippet("<html><head><style>a{}</style></head><body></body></html>").startswith("<html>")  # 보이는 글이 없으면 그대로
