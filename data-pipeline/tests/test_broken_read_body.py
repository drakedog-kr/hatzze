"""조회가 2xx 로 끝났는데 본문이 온전하지 않을 때(2026-12-17 #862 · #863).

postgrest 는 그런 본문을 예외 없이 글자나 빈 목록으로 넘긴다. 큰 표를 페이지로 이어 읽는 쪽은 그걸 '표의 끝'으로
읽을 수 있다. 여기서는 진짜 supabase 클라이언트에 가짜 전송만 끼워, 라이브러리가 바뀌어도 같은 길을 지나게 한다.
"""
import gzip
import json
import threading

import httpx
import pytest
from postgrest.exceptions import APIError

import common.supabase_client as sc

ROWS = [{"id": f"{i:02x}000000-0000-0000-0000-{n:012x}", "n": n} for i in range(0, 256, 8) for n in range(90)]
JSON = {"content-type": "application/json; charset=utf-8"}


def _ok(rows):
    return httpx.Response(200, headers=JSON, content=json.dumps(rows).encode())


def _gzip_cut(keep):
    """gzip 본문이 앞 keep 바이트만 오고 끊긴 200 응답."""
    body = gzip.compress(json.dumps(ROWS[:1000]).encode())
    return httpx.Response(200, headers={**JSON, "content-encoding": "gzip"}, stream=httpx.ByteStream(body[:keep]))


BROKEN = {
    "본문이 빔": lambda: httpx.Response(200, headers=JSON, content=b""),
    "gzip 이 앞에서 끊김": lambda: _gzip_cut(40),
    "gzip 이 가운데서 끊김": lambda: _gzip_cut(3000),
    "1,000자보다 짧게 잘림": lambda: httpx.Response(200, headers=JSON, content=json.dumps(ROWS[:5]).encode()[:200]),
    "길게 잘림": lambda: httpx.Response(200, headers=JSON, content=json.dumps(ROWS[:1000]).encode()[:-30]),
    "200 인데 HTML": lambda: httpx.Response(200, headers={"content-type": "text/html"}, content=b"<html>" + b"x" * 3000),
    "압축이 깨짐": lambda: httpx.Response(
        200, headers={**JSON, "content-encoding": "gzip"}, stream=httpx.ByteStream(b"not a gzip body")
    ),
}


class FakePostgrest:
    """id 조건 · 정렬 · limit 만 아는 PostgREST. broken(요청 번호, 요청) 이 응답을 주면 그걸 대신 돌려준다."""

    def __init__(self, broken=None):
        self.broken, self.requests, self._lock = broken, [], threading.Lock()

    def __call__(self, request):
        with self._lock:
            self.requests.append(request)
            n = len(self.requests)
        if self.broken and (res := self.broken(n, request)) is not None:
            return res
        if request.method != "GET":
            return httpx.Response(201, content=b"")  # return=minimal
        rows = ROWS
        for cond in request.url.params.get_list("id"):
            op, v = cond.split(".", 1)
            rows = [r for r in rows if {"gt": r["id"] > v, "gte": r["id"] >= v, "lt": r["id"] < v, "eq": r["id"] == v}[op]]
        start, limit = int(request.url.params.get("offset", 0)), int(request.url.params.get("limit", 1000))
        return _ok(rows[start : start + limit])


@pytest.fixture
def connect(monkeypatch):
    """get_client 가 만드는 클라이언트마다 전송만 가짜로 바꾼다. 검사 훅은 get_client 가 건 그대로다."""
    monkeypatch.setattr(sc.time, "sleep", lambda _s: None)
    monkeypatch.setattr(sc, "SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setattr(sc, "SUPABASE_SECRET_KEY", "test-key")
    monkeypatch.setattr(sc, "create_client", _patched_create(sc.create_client, holder := {}))

    def _connect(server):
        holder["server"] = server
        return sc.get_client()

    return _connect


def _patched_create(real, holder):
    def create(url, key):
        client = real(url, key)
        client.postgrest.session._transport = httpx.MockTransport(holder["server"])
        client.postgrest.session._mounts = {}
        return client

    return create


@pytest.mark.parametrize("broken", BROKEN.values(), ids=BROKEN.keys())
def test_split_read_survives_one_broken_page(connect, monkeypatch, capsys, broken):
    # 12-17 의 모양 — 큰 표를 여러 갈래로 나눠 읽는 중에 한 장만 깨져 온다.
    monkeypatch.setenv("KEYSET_WORKERS", "4")
    server = FakePostgrest(lambda n, _r: broken() if n == 5 else None)
    assert sc.load_all_keyset(connect(server), "t", "id,n") == sorted(ROWS, key=lambda r: r["id"])
    assert "응답 본문이 온전하지 않아" in capsys.readouterr().out


@pytest.mark.parametrize("broken", BROKEN.values(), ids=BROKEN.keys())
def test_paged_reads_do_not_stop_early(connect, monkeypatch, broken):
    monkeypatch.setenv("KEYSET_WORKERS", "1")
    want = sorted(ROWS, key=lambda r: r["id"])
    assert sc.load_all_keyset(connect(FakePostgrest(lambda n, _r: broken() if n == 2 else None)), "t", "id,n") == want
    got = sc.load_all(connect(FakePostgrest(lambda n, _r: broken() if n == 2 else None)), "t", "id,n")
    assert len(got) == len(ROWS)


@pytest.mark.parametrize("broken", BROKEN.values(), ids=BROKEN.keys())
def test_gives_up_loudly_when_it_keeps_breaking(connect, monkeypatch, broken):
    # 끝까지 깨져 오면 예외로 끝난다. 일부만 든 결과를 돌려주지 않는다.
    monkeypatch.setenv("KEYSET_WORKERS", "1")
    server = FakePostgrest(lambda n, _r: broken() if n >= 2 else None)
    with pytest.raises(sc.BrokenBodyError) as e:
        sc.load_all_keyset(connect(server), "t", "id,n")
    assert len(server.requests) == 1 + sc.TRANSPORT_RETRIES + 1
    assert "t 200" in str(e.value) and "test-key" not in str(e.value)


def test_plain_execute_does_not_return_broken_body(connect):
    # execute_with_retry 를 안 거치는 조회도 글자나 빈 목록을 받지 않는다.
    db = connect(FakePostgrest(lambda _n, _r: BROKEN["본문이 빔"]()))
    with pytest.raises(sc.BrokenBodyError):
        db.table("t").select("id").limit(1).execute()


def test_no_matching_row_is_still_an_empty_list(connect):
    server = FakePostgrest()
    res = sc.execute_with_retry(connect(server).table("t").select("id,n").eq("id", "없는 값"))
    assert res.data == [] and len(server.requests) == 1


def test_writes_and_head_counts_may_have_empty_body(connect):
    def empty(_n, request):
        if request.method == "HEAD":
            return httpx.Response(200, headers={**JSON, "content-range": "*/7"}, content=b"")
        return None

    server = FakePostgrest(empty)
    db = connect(server)
    db.table("t").upsert([{"id": "a"}], on_conflict="id", returning="minimal").execute()
    db.table("t").delete().eq("id", "a").execute()
    assert db.table("t").select("id", count="exact", head=True).execute().count == 7
    assert [r.method for r in server.requests] == ["POST", "DELETE", "HEAD"]


def test_postgrest_errors_still_come_up_as_api_error(connect):
    body = {"message": "canceling statement due to statement timeout", "code": "57014", "hint": None, "details": None}
    server = FakePostgrest(lambda _n, _r: httpx.Response(500, headers=JSON, json=body))
    with pytest.raises(APIError) as e:
        sc.execute_with_retry(connect(server).table("t").select("id").limit(1))
    assert e.value.code == "57014" and len(server.requests) == 1
