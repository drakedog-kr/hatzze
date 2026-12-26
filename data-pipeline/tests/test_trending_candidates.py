"""calculate_telegram_trending 의 후보 고르기 — 가장 넓은 창을 한 번 읽어 세 창이 나눠 쓴다.

조회수 순 상위 200건을 DB 에 맡기던 질의가 '오늘' 창(2026-10-08)에 이어 7일 창에서도 시간 제한(57014)으로
죽었다(2026-12-24 · 12-25 저녁). 그 질의가 돌아오지 않게, 재료 읽기가 한 번뿐이고 그 밖의 줄 세우기는
여기서 한다는 것을 본다. DB 는 부르지 않는다.
"""
from datetime import datetime, timedelta, timezone

import calculate_telegram_trending as KR
from common.timeutil import KST

NOW = datetime(2026, 12, 25, 18, 0, tzinfo=KST)
TODAY = datetime(2026, 12, 25, tzinfo=KST)
BODY = "본문이 열 글자를 넘는 글"


def _msg(n, views, posted, **more):
    return {
        "id": f"id-{n}",
        "channel_handle": "ch",
        "message_id": n,
        "views": views,
        "forwards": 0,
        "replies": 0,
        "posted_at": posted.astimezone(timezone.utc).isoformat(),
        **more,
    }


def _no_db(monkeypatch):
    monkeypatch.setattr(KR, "us_only_keys", lambda db, rows: set())
    monkeypatch.setattr(KR, "fetch_texts", lambda db, ids: {i: BODY for i in ids})


def test_in_window_compares_instants_not_strings():
    # 00:00~09:00 KST 글은 UTC 로 전날 날짜다. '+09:00' 문자열과 견주면 통째로 빠진다.
    late = {"posted_at": "2026-12-24T14:59:59+00:00"}  # 12-24 23:59:59 KST
    first = {"posted_at": "2026-12-24T15:00:00+00:00"}  # 12-25 00:00 KST
    dawn = {"posted_at": "2026-12-24T20:30:00.5+00:00"}  # 12-25 05:30 KST · 초 아래 자리
    zulu = {"posted_at": "2026-12-25T03:00:00Z"}
    assert KR.in_window([late, first, dawn, zulu], TODAY) == [first, dawn, zulu]


def test_top_by_views_orders_like_db():
    # DB 의 `order by views desc nulls last` — 조회수가 없는 글은 맨 뒤다.
    rows = [_msg(1, 10, NOW), _msg(2, None, NOW), _msg(3, 300, NOW), _msg(4, 0, NOW), _msg(5, 20, NOW)]
    assert [m["message_id"] for m in KR.top_by_views(rows)] == [3, 5, 1, 4, 2]


def test_top_by_views_caps_at_candidates_and_keeps_order_on_ties():
    rows = [_msg(n, 5, NOW) for n in range(KR.CANDIDATES + 50)]
    top = KR.top_by_views(rows)
    assert len(top) == KR.CANDIDATES
    assert [m["message_id"] for m in top] == list(range(KR.CANDIDATES))


def test_pick_top_takes_candidates_by_views_inside_window_then_ranks_by_score(monkeypatch):
    _no_db(monkeypatch)
    start = NOW - timedelta(days=7)
    old_hit = _msg(1, 99_999, NOW - timedelta(days=8))  # 창 밖 — 조회수가 아무리 높아도 후보가 아니다
    shared = _msg(2, 100, NOW - timedelta(days=1), forwards=1_000)  # 조회는 적고 공유가 많다
    viewed = _msg(3, 5_000, NOW - timedelta(days=2))
    top, dropped = KR.pick_top(None, [old_hit, viewed, shared], start)
    assert [m["message_id"] for m in top] == [2, 3]
    assert dropped == 0
    assert top[0]["text"] == BODY


def test_pick_top_drops_low_view_rows_before_scoring(monkeypatch):
    # 후보는 조회수 순 CANDIDATES 건에서 끊는다 — 그 밖의 글은 공유가 많아도 안 오른다(화면 사본과 같은 규칙).
    _no_db(monkeypatch)
    crowd = [_msg(n, 1_000, NOW) for n in range(KR.CANDIDATES)]
    outsider = _msg(9_999, 1, NOW, forwards=1_000_000)
    top, _ = KR.pick_top(None, crowd + [outsider], NOW - timedelta(days=1))
    assert 9_999 not in [m["message_id"] for m in top]
    assert len(top) == KR.STORE_N


def test_pick_top_counts_us_only_rows_it_dropped(monkeypatch):
    _no_db(monkeypatch)
    monkeypatch.setattr(KR, "us_only_keys", lambda db, rows: {("ch", 1)})
    top, dropped = KR.pick_top(None, [_msg(1, 10, NOW), _msg(2, 5, NOW)], NOW - timedelta(days=1))
    assert [m["message_id"] for m in top] == [2]
    assert dropped == 1


def test_main_reads_the_widest_window_once_and_ranks_here(monkeypatch, capsys):
    _no_db(monkeypatch)
    pool = [
        _msg(1, 10, NOW - timedelta(days=20)),
        _msg(2, 20, NOW - timedelta(days=3)),
        _msg(3, 30, NOW - timedelta(hours=2)),
    ]
    reads = []

    def fake_read(db, table, columns, since, **kw):
        reads.append((table, columns, since))
        return list(pool)

    real_start = KR.window_start
    monkeypatch.setattr(KR, "window_start", lambda days, now=None: real_start(days, NOW))
    monkeypatch.setattr(KR, "load_window_keyset", fake_read)
    # 진짜 클라이언트가 아니다 — main 이 표를 직접 조회하면(옛 조회수 순 질의) 여기서 AttributeError 로 죽는다.
    monkeypatch.setattr(KR, "get_client", lambda: object())
    monkeypatch.setattr(KR, "stock_tags", lambda db, top: {})
    monkeypatch.setattr(KR.sys, "argv", ["calculate_telegram_trending.py", "--dry-run"])

    KR.main()

    assert len(reads) == 1
    table, columns, since = reads[0]
    assert table == "telegram_messages"
    assert "text" not in columns.split(",")  # 줄 세울 때는 본문을 안 받는다
    assert datetime.fromisoformat(since) == NOW - timedelta(days=30)
    out = capsys.readouterr().out
    assert "[트렌딩] today: 1건" in out
    assert "[트렌딩] w7: 2건" in out
    assert "[트렌딩] w30: 3건" in out
