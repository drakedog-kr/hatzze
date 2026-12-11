"""창을 자른 큰 표 읽기는 `(시각, id)` 키셋으로 받고, 돌려주는 순서는 예전과 같은 id 순이다.

2026-12-06 · 12-09 · 12-10 · 12-11 아침(KST) 분류 스텝과 11-23 · 11-30 · 12-07 미국 사전 주간 스캔이 같은 조회 꼴에서
`57014`(statement timeout)로 죽었다(#844). 창을 시각으로 자르고 id 순으로 끊으면 기본키를 걸으며 창 밖 행까지
거르는 계획이 후보에 남는다(common/supabase_client.load_window_keyset 주석). 읽는 길은 그 함수로 옮기고,
뒤쪽이 입력 순서를 보는 자리는 id 순으로 돌려놓았다 — 이 파일은 그 둘이 다시 풀리지 않게 잡아 둔다.

DB 는 부르지 않는다. 읽기 함수를 가짜로 갈아 끼워 무엇을 어떻게 불렀는지만 본다.
"""
from datetime import datetime, timedelta, timezone

import pytest

import analyze_telegram_market as market
import analyze_telegram_messages as messages
import scan_us_stock_candidates as scan

# (시각, id) 순으로 온 행 — id 순과 일부러 어긋나게 둔다.
ROWS = [
    {"id": "c0000000-0000-0000-0000-000000000003", "channel_handle": "a", "message_id": 3,
     "posted_at": "2026-12-01T00:00:00+00:00", "text": "셋"},
    {"id": "a0000000-0000-0000-0000-000000000001", "channel_handle": "a", "message_id": 1,
     "posted_at": "2026-12-02T00:00:00+00:00", "text": "하나"},
    {"id": "b0000000-0000-0000-0000-000000000002", "channel_handle": "b", "message_id": 2,
     "posted_at": "2026-12-03T00:00:00+00:00", "text": "둘"},
]
ID_ORDER = [
    "a0000000-0000-0000-0000-000000000001",
    "b0000000-0000-0000-0000-000000000002",
    "c0000000-0000-0000-0000-000000000003",
]


class Recorder:
    """load_window_keyset 자리에 앉아 받은 인자를 적어 두고 정해 둔 행을 돌려준다."""

    def __init__(self, rows):
        self.rows, self.calls = rows, []

    def __call__(self, db, table, columns, since, ts="posted_at", key="id", narrow=None):
        self.calls.append({"table": table, "columns": columns, "since": since, "ts": ts, "key": key, "narrow": narrow})
        return [dict(r) for r in self.rows]


def _forbid(*_a, **_k):
    raise AssertionError("창을 자른 조회가 id 순 키셋(load_keyset)으로 갔다")


def _days_ago(iso: str) -> float:
    return (datetime.now(timezone.utc) - datetime.fromisoformat(iso)) / timedelta(days=1)


def test_recent_messages_use_window_keyset_and_return_id_order(monkeypatch):
    rec = Recorder(ROWS)
    monkeypatch.setattr(messages, "load_window_keyset", rec)
    monkeypatch.setattr(messages, "load_keyset", _forbid)

    got = messages.load_recent_messages(db=None)

    assert [r["id"] for r in got] == ID_ORDER
    (call,) = rec.calls
    assert call["table"] == "telegram_messages" and call["ts"] == "posted_at"
    # 다음 장의 시작점을 마지막 행에서 뽑으므로 두 키가 select 에 있어야 한다
    assert {"id", "posted_at", "text"} <= set(call["columns"].split(","))
    assert _days_ago(call["since"]) == pytest.approx(messages.SCAN_DAYS, abs=0.01)


def test_market_label_new_reads_messages_by_window_keyset(monkeypatch, capsys):
    rec = Recorder(ROWS)
    seen: list[list[str]] = []
    monkeypatch.setattr(market, "load_window_keyset", rec)
    # 이미 판정한 글(판정 표)은 작은 표라 예전 길 그대로다 — 여기선 비워 둔다.
    monkeypatch.setattr(market, "load_keyset", lambda *_a, **_k: [])

    def spy(m):
        seen.append(m["id"])
        return False  # 후보가 없으면 모델을 부르지 않고 끝난다

    monkeypatch.setattr(market, "is_candidate", spy)

    market.label_new(db=None, days=14, dry_run=True, limit=None)

    # 후보를 고르는 순서가 예전(id 순)과 같다. is_candidate 는 후보 고르기와 비중 계산에서 한 번씩, 글마다 두 번 불린다.
    assert seen == ID_ORDER + ID_ORDER
    (call,) = rec.calls
    assert call["table"] == "telegram_messages" and call["ts"] == "posted_at"
    assert _days_ago(call["since"]) == pytest.approx(14, abs=0.01)


def test_scan_reads_recent_days_by_window_keyset(monkeypatch):
    rec = Recorder(ROWS)
    monkeypatch.setattr(scan, "load_window_keyset", rec)
    monkeypatch.setattr(scan, "load_keyset", _forbid)

    got = scan.load_messages(db=None, days=30)

    assert [r["id"] for r in got] == ID_ORDER
    (call,) = rec.calls
    assert call["table"] == "telegram_messages" and call["ts"] == "posted_at"
    assert call["narrow"] is not None  # 본문이 있는 글만
    assert _days_ago(call["since"]) == pytest.approx(30, abs=0.01)


def test_scan_whole_corpus_walks_primary_key(monkeypatch):
    calls = []

    def fake_keyset(db, table, columns, key="id", narrow=None):
        calls.append((table, columns, key, narrow))
        return [dict(r) for r in sorted(ROWS, key=lambda r: r["id"])]

    monkeypatch.setattr(scan, "load_keyset", fake_keyset)
    monkeypatch.setattr(scan, "load_window_keyset", _forbid)

    got = scan.load_messages(db=None, days=0)

    assert [r["id"] for r in got] == ID_ORDER
    ((table, _columns, key, narrow),) = calls
    assert table == "telegram_messages" and key == "id" and narrow is not None
