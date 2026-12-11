"""창을 자른 큰 표 읽기는 `(시각, id)` 키셋으로 받고, 돌려주는 순서는 예전과 같은 id 순이다.

2026-12-06 · 12-09 · 12-10 · 12-11 아침(KST) 분류 스텝과 11-23 · 11-30 · 12-07 미국 사전 주간 스캔이 같은 조회 꼴에서
`57014`(statement timeout)로 죽었다(#844). 창을 시각으로 자르고 id 순으로 끊으면 기본키를 걸으며 창 밖 행까지
거르는 계획이 후보에 남는다(common/supabase_client.load_window_keyset 주석). 읽는 길은 그 함수로 옮기고,
뒤쪽이 입력 순서를 보는 자리는 id 순으로 돌려놓았다 — 이 파일은 그 둘이 다시 풀리지 않게 잡아 둔다.

분류 결과 표(telegram_message_analysis)의 16일 창도 같은 길이다. 시각 열이 analyzed_at 이고 마이그레이션 107 의
`(analyzed_at, id)` 인덱스가 받친다. 이쪽은 (핸들, 메시지ID) 사전으로 돌려주고 쓰는 쪽이 찾기만 해서 순서를 돌려놓지 않는다.

DB 는 부르지 않는다. 읽기 함수를 가짜로 갈아 끼워 무엇을 어떻게 불렀는지만 본다. 맨 아래 하나만 메모리 위 가짜 표로
진짜 load_window_keyset 을 돌린다.
"""
import uuid
from datetime import datetime, timedelta, timezone

import pytest

import analyze_telegram_market as market
import analyze_telegram_messages as messages
import common.supabase_client as supabase_client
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
    # 이 모듈은 이제 load_keyset 을 들여오지 않는다. 누가 다시 들여와 창 조회에 쓰면 잡히게 없는 이름에도 건다.
    monkeypatch.setattr(messages, "load_keyset", _forbid, raising=False)

    got = messages.load_recent_messages(db=None)

    assert [r["id"] for r in got] == ID_ORDER
    (call,) = rec.calls
    assert call["table"] == "telegram_messages" and call["ts"] == "posted_at"
    # 다음 장의 시작점을 마지막 행에서 뽑으므로 두 키가 select 에 있어야 한다
    assert {"id", "posted_at", "text"} <= set(call["columns"].split(","))
    assert _days_ago(call["since"]) == pytest.approx(messages.SCAN_DAYS, abs=0.01)


# (analyzed_at, id) 순으로 온 분류 행 — id 순과 일부러 어긋나게 둔다. 앞 둘은 upsert 한 번에 들어와 analyzed_at 이 같다.
ANALYSIS_ROWS = [
    {"id": "c0000000-0000-0000-0000-000000000003", "channel_handle": "a", "message_id": 3,
     "sentiment": "positive", "keywords": ["반도체"], "analyzed_at": "2026-12-01T00:00:00.123456+00:00"},
    {"id": "d0000000-0000-0000-0000-000000000004", "channel_handle": "b", "message_id": 2,
     "sentiment": "negative", "keywords": None, "analyzed_at": "2026-12-01T00:00:00.123456+00:00"},
    {"id": "a0000000-0000-0000-0000-000000000001", "channel_handle": "a", "message_id": 1,
     "sentiment": "neutral", "keywords": [], "analyzed_at": "2026-12-02T00:00:00.654321+00:00"},
]
ANALYSIS_DICT = {
    ("a", 3): {"sentiment": "positive", "keywords": ["반도체"]},
    ("b", 2): {"sentiment": "negative", "keywords": []},
    ("a", 1): {"sentiment": "neutral", "keywords": []},
}


def test_recent_analysis_uses_window_keyset_on_analyzed_at(monkeypatch):
    rec = Recorder(ANALYSIS_ROWS)
    monkeypatch.setattr(messages, "load_window_keyset", rec)
    monkeypatch.setattr(messages, "load_keyset", _forbid, raising=False)

    got = messages.load_recent_analysis(db=None)

    assert got == ANALYSIS_DICT
    (call,) = rec.calls
    assert call["table"] == "telegram_message_analysis"
    # 시각 열은 posted_at(기본값)이 아니라 analyzed_at 이다 — 마이그레이션 107 의 (analyzed_at, id) 인덱스가 받치는 정렬
    assert call["ts"] == "analyzed_at" and call["key"] == "id"
    # 다음 장의 시작점을 마지막 행에서 뽑으므로 두 키가 select 에 있어야 한다
    assert {"id", "analyzed_at", "channel_handle", "message_id", "sentiment", "keywords"} <= set(call["columns"].split(","))
    assert _days_ago(call["since"]) == pytest.approx(messages.ANALYSIS_LOOKBACK_DAYS, abs=0.01)


def test_recent_analysis_is_the_same_dict_in_any_row_order(monkeypatch):
    """행이 (analyzed_at, id) 순으로 오든 예전처럼 id 순으로 오든 사전은 같다 — 그래서 순서를 돌려놓지 않는다."""
    monkeypatch.setattr(messages, "load_window_keyset", Recorder(sorted(ANALYSIS_ROWS, key=lambda r: r["id"])))

    assert messages.load_recent_analysis(db=None) == ANALYSIS_DICT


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


def _cmp(value):
    """시각 문자열은 시각으로 견준다(DB 가 하는 대로). 그 밖의 값은 그대로."""
    try:
        return datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return value


class _Query:
    """load_window_keyset 이 쓰는 PostgREST 꼴만 흉내 낸다 — order 둘 · limit · gte · or_("열.gt.값,열.gt.값")."""

    def __init__(self, db):
        self.db, self.filters, self.orders, self.n = db, [], [], None

    def select(self, _columns):
        return self

    def order(self, col):
        self.orders.append(col)
        return self

    def limit(self, n):
        self.n = n
        return self

    def gte(self, col, v):
        self.filters.append(lambda r: _cmp(r[col]) >= _cmp(v))
        return self

    def or_(self, expr):
        # 값에 점(마이크로초)이 있어 둘째 점까지만 가른다
        conds = [c.split(".", 2) for c in expr.split(",")]
        assert all(op == "gt" for _col, op, _v in conds)
        self.filters.append(lambda r: any(_cmp(r[col]) > _cmp(v) for col, _op, v in conds))
        return self

    def execute(self):
        got = [r for r in self.db.rows if all(f(r) for f in self.filters)]
        got.sort(key=lambda r: tuple(_cmp(r[c]) for c in self.orders))
        page = [dict(r) for r in got[: self.n]]
        self.db.pages.append((tuple(self.orders), len(page)))
        return type("R", (), {"data": page})()


class _DB:
    def __init__(self, rows):
        self.rows, self.pages = rows, []

    def table(self, _name):
        return _Query(self)


def test_recent_analysis_walks_same_timestamp_batches_across_pages(monkeypatch):
    """analyzed_at 은 upsert 한 번(500행)이 같은 값을 받아, 장 경계가 늘 같은 시각 묶음 한가운데에 놓인다.

    운영 표 16일 창 56,750행에 서로 다른 analyzed_at 이 147개였다(2026-12-11). 묶음이 장보다 커도, 묶음 사이에서
    장이 끝나도 빠지거나 겹치는 행이 없어야 한다 — 빠진 행은 '미분류'로 보여 모델에 다시 간다.
    """
    now = datetime.now(timezone.utc)
    rows, n = [], 0
    # (며칠 전, 행 수) — 20일 전 묶음은 16일 창 밖이다. 장 크기 4 에 묶음 5 · 7 · 4 · 1 을 둔다.
    for days_ago, size in ((20, 3), (10, 5), (6, 7), (2, 4), (1, 1)):
        stamp = (now - timedelta(days=days_ago)).isoformat(timespec="microseconds")
        for _ in range(size):
            n += 1
            rows.append({
                # id 는 시각과 무관하게 흩어져 있다(uuid) — 들어온 차례와 id 순이 어긋나게 둔다
                "id": str(uuid.UUID(int=(n * 0x9E3779B97F4A7C15F39CC0605CEDC834) % 2**128)),
                "channel_handle": "ch", "message_id": n, "sentiment": "neutral", "keywords": ["k"],
                "analyzed_at": stamp,
            })
    db = _DB(rows)
    monkeypatch.setattr(supabase_client, "PAGE_SIZE", 4)

    got = messages.load_recent_analysis(db)

    in_window = {("ch", r["message_id"]) for r in rows[3:]}
    assert set(got) == in_window and len(in_window) == 17
    assert all(v == {"sentiment": "neutral", "keywords": ["k"]} for v in got.values())
    # 정렬은 장마다 (analyzed_at, id) 이고, 17행이 4 · 4 · 4 · 4 · 1 로 온다(겹쳐 받은 행이 없다)
    assert db.pages == [(("analyzed_at", "id"), k) for k in (4, 4, 4, 4, 1)]
