"""트렌딩 메시지 카드의 창별 상위 목록을 미리 골라 저장한다(마이그레이션 029).

화면(/kadera '트렌딩 메시지')이 렌더마다 하던 일을 여기로 옮긴 것이다. 창마다
telegram_messages 를 **조회수 순 상위 200건** 받아 점수로 다시 줄 세우고 36건만 쓴다.
조회수 순과 점수 순이 달라서 후보를 넉넉히 받아야 하는 구조인데, 표가 11.8만 행이고
그 전부가 30일 창 안이라(수집 시작이 22일 전) 30일 창은 사실상 표 전체를 다룬다.

실측(2026-08-07 콜드 트레이스): 세 창 3왕복의 소요 합이 11,011ms, 웜에서는 596ms.

⚠️ 그 3왕복이 2026-08-12 저녁 실행에서 `57014`(statement timeout)로 죽었다. 조회수 순
정렬에 **본문까지 실어 나른 것**이 원인이라, 지금은 줄 세우기와 본문 받기를 나눴다
(pick_top 주석의 실측 참고).

⚠️ **조회수 순 200건을 고르는 일도 DB 에 맡기지 않는다**(2026-12-25). 그 질의는 '오늘' 창
(2026-10-08)에 이어 7일 창에서도 `57014` 로 죽었다(2026-12-24 · 12-25 저녁). 가장 넓은 창을
시각 순으로 한 번 읽어 세 창의 후보를 여기서 고른다(load_pool 주석의 실측 참고).

⚠️ **미장 전용 글은 뺀다.** 미국 종목만 붙은 글은 미장 카더라의 트렌딩 카드가 이미
싣는다. 국내 종목이 하나라도 붙어 있으면 빼지 않는다 — 'SK하이닉스 · 마이크론' 같은
글은 국장 이야기이기도 하다(2026-08-26 실측: 30일 창 36건 중 미국 태그가 11건이었고
그중 4건이 그런 글이었다). 종목 태그가 아무것도 없는 시황·금리 글도 그대로 남는다 —
빼는 기준은 '국내 것이 아님'이 아니라 '미장 것임'이다.

그래서 **extract_telegram_us_stocks.py 뒤에 실행해야 한다**(워크플로 순서가 이미
그렇다). 그 표가 비었거나 조회가 실패하면 아무것도 빼지 않고 지나간다 — 목록이 통째로
비는 것보다 미장 글이 몇 건 섞이는 쪽이 낫다.

**캐싱이 아니라 계산을 옮기는 것이다.** telegram_messages 는 파이프라인이 돌 때만
바뀐다 — 조회수·공유수도 그때 갱신된다. 실행 사이에 이 36줄은 상수다.

⚠️ **lib/telegram-data.ts 의 getTrendingMessages 를 손으로 옮긴 사본이다.** Python 과
TS 라 import 로 공유할 수 없다(common/surging.py·common/channel_breadth.py 와 같은
사정). 저쪽 가중치·후보 수·본문 정리 규칙을 바꾸면 여기도 바꿔야 한다. 그 사본이
어긋나면 화면 목록이 조용히 달라진다.

실행:
    cd data-pipeline && source .venv/bin/activate
    python scripts/calculate_telegram_trending.py [--dry-run]

fetch_telegram.py(수집) · extract_telegram_stocks.py(종목 태그) 다음에 실행한다.
"""

from __future__ import annotations

import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from common.supabase_client import PAGE_SIZE, get_client, load_window_keyset, replace_rows  # noqa: E402
from common.timeutil import KST, today_kst  # noqa: E402
from config.stock_extraction import is_house  # noqa: E402

# ⚠️ lib/telegram-data.ts 의 TREND_W_* 와 같은 값이어야 한다.
TREND_W_VIEWS = 0.5
TREND_W_FWD = 3.0
TREND_W_REPLIES = 1.5

# 후보 수도 저쪽(.limit(200))과 같아야 한다. 조회수 순으로 자른 뒤 점수로 다시 세우므로,
# 이 수를 줄이면 공유가 많고 조회가 적은 메시지가 목록에서 조용히 사라진다.
CANDIDATES = 200
# 화면이 6건씩 세 번 펼치므로 36건을 저장한다(app/kadera/page.tsx 의 getTrendingMessages 인자).
STORE_N = 36
# 종목 태그는 메시지당 최대 3개까지 화면에 붙는다.
STOCK_TAGS_PER_MESSAGE = 3
# 본문을 뒤늦게 받을 때 한 번에 묶는 id 수(위 fetch_texts 주석 참고).
TEXT_CHUNK = 50
# 태그 표를 id 로 걸을 때의 조각. 같은 이유로 나눈다 — `.in_()` 목록이 길면 요청이
# 안 나간다.
TAG_ID_CHUNK = 50

# '오늘' 창이 어제 0시에서 오늘 0시로 넘어가는 시각(KST). 발사(06:10)가 아니라 아침 트렌딩
# 스텝이 도는 시각에 맞춘다 — 그 스텝은 '트렌딩 '오늘' 기준(07:00 KST) 대기' 뒤라 늘 07시 이후다
# (2026-10-16 에 8 → 7. 카더라 블록 중간의 KRX 08:00 대기를 걷었다 — daily-update.yml).
# ⚠️ lib/trending-window.ts 의 FIRST_COLLECTION_HOUR_KST 와 같은 값이어야 한다
#    (tests/trending-window.test.ts 가 대조한다).
FIRST_COLLECTION_HOUR_KST = 7

# 화면 탭과 일대일. (저장 키, 창 길이) — 'today' 는 아래에서 따로 계산한다.
WINDOWS: list[tuple[str, int | None]] = [("today", None), ("w7", 7), ("w30", 30)]


def window_start(days: int | None, now: datetime | None = None) -> datetime:
    """창의 시작 시각. `days` 가 None 이면 '오늘' 창.

    '오늘' 창은 자정에 갑자기 비지 않도록 **FIRST_COLLECTION_HOUR_KST 전에는 어제 0시**로
    물러난다(lib/trending-window.ts 의 trendingTodayStartISO 와 같은 규칙). 트렌딩 스텝은
    그 시각 이후에만 도므로 저장값의 시작점은 늘 '그 날 0시'가 되고, 새벽 방문자가 화면에서
    보던 '어제 0시'와 같은 지점이다.

    ⚠️ 이 값이 9 로 남아 있던 동안(발사를 06:30 으로 당긴 2026-09-23 부터) 08시대 아침
    실행이 '어제 0시'를 저장했고, 09시부터 저녁 실행까지 화면이 그 목록을 버리고 느린 길로
    뽑았다. `now` 는 테스트가 시각을 박으려고 받는다(tests/test_trending_window.py).
    """
    if days is not None:
        return (now or datetime.now(timezone.utc)) - timedelta(days=days)
    kst_now = (now or datetime.now(KST)).astimezone(KST)
    start = kst_now.replace(hour=0, minute=0, second=0, microsecond=0)
    if kst_now.hour < FIRST_COLLECTION_HOUR_KST:
        start -= timedelta(days=1)
    return start


# 공백 포함 이 글자 수 미만인 본문은 트렌딩에 안 올린다(2026-09-06 실측: "귀뜸 😂"·"❤️❤️❤️" 같은
# 한마디가 조회수만으로 카드에 올라왔다). 프론트(lib/telegram-data.ts TREND_MIN_CHARS)와 같은 값.
MIN_TEXT_CHARS = 10


def clean_text(raw: str | None) -> str:
    """본문 정리 — 저쪽 `.replace(/\\s+/g, " ").trim()` 과 같은 규칙."""
    return re.sub(r"\s+", " ", raw or "").strip()


def score(m: dict) -> float:
    return (
        (m.get("views") or 0) * TREND_W_VIEWS
        + (m.get("forwards") or 0) * TREND_W_FWD
        + (m.get("replies") or 0) * TREND_W_REPLIES
    )


def fetch_texts(db, ids: list[str]) -> dict[str, str]:
    """id → 본문. 줄 세우기가 끝난 뒤 **이긴 후보의 본문만** 따로 받는다.

    한 번에 다 받지 않고 쪼개는 이유: `.in_()` 목록이 길면 URL 이 커져 **요청 자체가
    안 나간다**(테마 팝오버가 그렇게 조용히 죽었다 — PR #336). 200건이면 네 번이고
    한 번이 0.02초대라 왕복이 늘어도 체감이 없다.
    """
    out: dict[str, str] = {}
    for i in range(0, len(ids), TEXT_CHUNK):
        page = (
            db.table("telegram_messages")
            .select("id,text")
            .in_("id", ids[i : i + TEXT_CHUNK])
            .execute()
            .data
        ) or []
        for r in page:
            out[r["id"]] = r["text"]
    return out


def tagged_keys(db, table: str, ids: list[int]) -> set[tuple[str, int]]:
    """`table` 에 행이 있는 (채널, 번호) 짝. 종목 이름은 안 받는다 — 있는지만 본다.

    ⚠️ message_id 는 채널 안에서만 유일하다(stock_tags 주석과 같은 함정). 번호로 좁혀
    받은 뒤 **(채널, 번호)** 로 짝짓는다. 한 번호가 여러 채널에 있어 행이 1,000행 상한에
    걸릴 수 있으므로 페이징한다.
    """
    out: set[tuple[str, int]] = set()
    for i in range(0, len(ids), TAG_ID_CHUNK):
        chunk = ids[i : i + TAG_ID_CHUNK]
        start = 0
        while True:
            page = (
                db.table(table)
                .select("channel_handle,message_id")
                .in_("message_id", chunk)
                .order("id")
                .range(start, start + PAGE_SIZE - 1)
                .execute()
                .data
            ) or []
            out.update((r["channel_handle"], r["message_id"]) for r in page)
            if len(page) < PAGE_SIZE:
                break
            start += PAGE_SIZE
    return out


def us_only_keys(db, rows: list[dict]) -> set[tuple[str, int]]:
    """후보 중 **미국 종목만** 붙은 메시지. 국장 목록에서 뺄 것들이다(머리 주석 참고).

    국내 태그를 확인하는 두 번째 조회는 **미국 태그가 붙은 것만** 대상으로 한다. 후보
    200건 전부의 국내 태그를 받으면 한 건이 여러 종목을 갖는 표라 행이 수천으로 불어난다.

    조회가 실패하면 빈 집합을 돌려준다 — 그날 목록에 미장 글이 섞일 뿐, 카드가 비지는
    않는다. 이 갈래가 트렌딩 전체를 데려가지 않게 하는 것이 우선이다.

    화자 행(method="house")도 태그로 센다 — '국내 글인가'를 묻는 자리다(common.market_tags 머리 주석).
    """
    want = {(m["channel_handle"], m["message_id"]) for m in rows}
    if not want:
        return set()
    try:
        us = tagged_keys(db, "telegram_message_us_stocks", sorted({k[1] for k in want})) & want
        if not us:
            return set()
        kr = tagged_keys(db, "telegram_message_stocks", sorted({k[1] for k in us}))
    except Exception as e:  # noqa: BLE001 — 무엇이 터지든 목록은 남긴다
        print(f"[경고] 미장 글을 못 가려냈습니다. 이번 회차는 그대로 둡니다: {e}")
        return set()
    return us - kr


# 줄 세울 때 받는 열. 본문은 없다 — 점수가 조회·공유·댓글만 쓴다(pick_top 주석).
RANK_COLS = "id,channel_handle,message_id,views,forwards,replies,posted_at"


def load_pool(db, since: datetime) -> list[dict]:
    """`since` 이후에 올라온 본문 있는 글 전부(RANK_COLS 만). 세 창이 이 한 번 읽은 것을 나눠 쓴다.

    창이 서로 안에 들어 있어(오늘 ⊂ 7일 ⊂ 30일) 가장 넓은 창을 한 번만 읽으면 된다.
    `(posted_at, id)` 키셋(load_window_keyset)이라 쪽마다 창의 한 토막만 읽는다 — 한 쪽의
    비용이 표 크기와 무관하고, 전체 비용은 30일 동안 올라온 글 수에만 묶인다.

    ⛔ **조회수 순 상위 200건을 DB 에 맡기지 않는다.** 예전 질의는 이랬다.

        where posted_at >= :창시작 and text is not null
        order by views desc nulls last limit 200

    플래너는 조회수 인덱스(migration_026)를 위에서부터 걸으며 행마다 힙에서 posted_at 을
    확인하고, 창 안의 글을 200건 만나면 멈춘다. **걷는 길이는 '표 전체에서 조회수가 창의
    200번째 이상인 글의 수'다.** 창 밖의 조회수 높은 옛 글은 표에 계속 쌓이는데 창의
    200번째 조회수는 제자리라, 기록이 쌓이는 만큼 길어진다. 창 안 글의 조회수가 낮은 주
    (연말)에는 더 길어진다. 걷는 행은 표 곳곳에 흩어져 있어 버퍼가 식어 있으면 행마다
    디스크를 한 번씩 읽는다.

    실측(2026-12-25 저녁, 표 83.3만 행 · 본문 있는 글 기준):

        창      창 안 글    200번째 조회수   걸어야 하는 글
        오늘        771         1,107        273,298
        3일      10,078         8,682         28,066
        7일      21,602        13,860         13,626
        14일     51,112        17,859          5,815
        30일    117,008        24,337          1,806

    - '오늘' 창은 2026-10-08 저녁에 이 질의로 죽어(run 37750316790 · 표 41.9만 행) 그때부터
      창을 통째로 읽었다. 7일 창은 2026-12-24 · 12-25 저녁에 죽었다(run 51542791708 ·
      51753027917). 식은 상태에서 그대로 던지니 8.08초(57014) → 6.54초 → 0.08초였고, 30일 창을
      한 번 읽고 난 8분 뒤에는 다시 2.44초였다 — 한 번 따뜻해진 것이 오래가지 않는다.
    - 아침 · 저녁을 가리지 않는다. 11-21~12-25 실행 70회에서 7일 창 구간('오늘' 줄에서 7일
      줄까지)이 11월 말 5~7초 → 12월 중순 12~19초로 올랐고, 12-24 · 12-25 아침도 18.0초 ·
      14.8초였다.
    - 본문을 같이 실어 나르면 더 일찍 죽는다(2026-08-12 저녁, pick_top 주석).

    새 방식(같은 때, 로컬에서): 30일 창 117,008행 · 118쪽 · 쪽 중앙 0.18초 · 쪽 최악 0.97초 ·
    합 26.3초. 여기서 고른 200건은 DB 가 고른 것과 같다 — 14일 · 30일 창은 한 건도 다르지
    않았고, 7일 창은 200번째와 조회수가 같은 글(13,860) 두 건만 서로 달랐다.
    """
    return load_window_keyset(
        db, "telegram_messages", RANK_COLS, since.isoformat(), narrow=lambda q: q.not_.is_("text", "null")
    )


def in_window(rows: list[dict], start: datetime) -> list[dict]:
    """posted_at 이 start 이후인 행. calculate_us_trending.in_window 와 같은 규칙이다.

    ⚠️ **문자열로 견주지 않는다.** DB 는 posted_at 을 UTC('+00:00')로 주는데 '오늘' 창의
    start 는 KST('+09:00')다. 글자로 견주면 00~09시 KST 글이 통째로 빠진다.
    """
    return [m for m in rows if datetime.fromisoformat(m["posted_at"]) >= start]


def top_by_views(rows: list[dict]) -> list[dict]:
    """조회수 많은 순 CANDIDATES 건 — DB 의 `order by views desc nulls last limit 200` 과 같은 순서."""
    return sorted(rows, key=lambda m: (m.get("views") is None, -(m.get("views") or 0)))[:CANDIDATES]


def pick_top(db, pool: list[dict], start: datetime) -> tuple[list[dict], int]:
    """창 안에서 점수 상위 STORE_N 건과, 그 앞에서 뺀 미장 전용 글의 수.

    후보는 `pool`(load_pool 이 읽어 둔 재료) 중 창 안의 글을 조회수 순으로 CANDIDATES 건 자른 것이다.
    조회수 순과 점수 순이 달라서 후보를 넉넉히 잡는다.

    ⚠️ **줄 세울 때는 본문을 받지 않는다.** 점수(score)가 조회·공유·댓글만 쓰므로 본문은
    정렬에 아무 쓸모가 없는데, 같이 실으면 **본문을 품은 넓은 행 수만 건**을 나르게 된다.
    2026-08-12 저녁 실행에서 본문까지 실은 조회수 순 질의가 `57014`(statement timeout)로
    죽어 그날 트렌딩 카드가 갱신되지 않았다.

    실측(2026-08-13, 창 3일 · 표 156,180행):
        본문 포함  콜드 1.99초 · 웜 0.08초
        본문 제외  콜드 0.05초 · 웜 0.04초   ← 40배

    본문은 아래에서 후보 id 로 따로 받는다(fetch_texts). 천장은 statement 하나에 걸리지
    총 소요에 걸리지 않는다 — 볼 값은 콜드 최악값이다.
    """
    rows = top_by_views(in_window(pool, start))
    # 미장 전용 글은 **본문을 받기 전에** 뺀다 — 어차피 안 실을 것의 본문까지 나를
    # 이유가 없다.
    drop = us_only_keys(db, rows)
    if drop:
        rows = [m for m in rows if (m["channel_handle"], m["message_id"]) not in drop]
    texts = fetch_texts(db, [m["id"] for m in rows])
    cleaned = []
    for m in rows:
        t = clean_text(texts.get(m["id"]))
        if len(t) < MIN_TEXT_CHARS:  # 공백뿐이거나 한마디뿐인 본문은 화면에서도 걸러진다
            continue
        cleaned.append({**m, "text": t, "_score": score(m)})
    cleaned.sort(key=lambda m: -m["_score"])
    return cleaned[:STORE_N], len(drop)


def stock_tags(db, top: list[dict]) -> dict[tuple[str, int], list[str]]:
    """메시지별 종목명 태그.

    ⚠️ message_id 는 채널 안에서만 유일하다. 채널을 안 걸면 다른 채널의 같은 번호
    메시지가 딸려 오므로(한 번호가 최대 60행) **(채널, 번호)** 로 짝짓는다. 행이 많아
    1,000행 상한에 걸릴 수 있어 페이징한다 — 안 하면 태그가 조용히 사라진다.
    """
    if not top:
        return {}
    ids = [m["message_id"] for m in top]
    rows: list[dict] = []
    start = 0
    while True:
        page = (
            db.table("telegram_message_stocks")
            .select("channel_handle,message_id,stock_code,method")
            .in_("message_id", ids)
            .order("id")
            .range(start, start + PAGE_SIZE - 1)
            .execute()
            .data
        ) or []
        # 증권사 화자 행(config.HOUSE_METHOD 주석)은 태그로 안 붙인다. 글은 그대로 후보다.
        rows.extend(r for r in page if not is_house(r))
        if len(page) < PAGE_SIZE:
            break
        start += PAGE_SIZE
    if not rows:
        return {}

    codes = sorted({r["stock_code"] for r in rows})
    name_of: dict[str, str] = {}
    for i in range(0, len(codes), 500):  # .in() 목록이 길면 응답이 잘린다
        chunk = codes[i : i + 500]
        for s in (
            db.table("stocks").select("code,name").in_("code", chunk).execute().data or []
        ):
            name_of[s["code"]] = s["name"]

    by_msg: dict[tuple[str, int], list[str]] = {}
    for r in rows:
        key = (r["channel_handle"], r["message_id"])
        arr = by_msg.setdefault(key, [])
        nm = name_of.get(r["stock_code"])
        if nm and nm not in arr:
            arr.append(nm)
    return by_msg


def main() -> None:
    dry_run = "--dry-run" in sys.argv[1:]
    db = get_client()
    today = today_kst().isoformat()
    payload: list[dict] = []

    starts = {key: window_start(days) for key, days in WINDOWS}
    # 세 창이 서로 안에 들어 있어 가장 넓은 창을 한 번만 읽는다(load_pool 주석).
    since = min(starts.values())
    pool = load_pool(db, since)
    print(f"[트렌딩] 재료 {len(pool):,}건 (창 시작 {since.isoformat()})")

    for key, _days in WINDOWS:
        start = starts[key]
        top, dropped = pick_top(db, pool, start)
        tags = stock_tags(db, top)
        for rank, m in enumerate(top, 1):
            payload.append(
                {
                    "window_key": key,
                    "rank": rank,
                    "channel_handle": m["channel_handle"],
                    "message_id": m["message_id"],
                    "text": m["text"],
                    "views": m.get("views") or 0,
                    "forwards": m.get("forwards") or 0,
                    "replies": m.get("replies") or 0,
                    "posted_at": m["posted_at"],
                    "stocks": tags.get((m["channel_handle"], m["message_id"]), [])[
                        :STOCK_TAGS_PER_MESSAGE
                    ],
                    "window_start": start.isoformat(),
                    "computed_for": today,
                    "updated_at": datetime.now(timezone.utc).isoformat(),
                }
            )
        print(
            f"[트렌딩] {key}: {len(top)}건 (창 시작 {start.isoformat()}) · 미장 전용 {dropped}건 제외"
        )

    if dry_run:
        for r in payload[:5]:
            print(f"  {r['window_key']} #{r['rank']} {r['text'][:40]}… 조회{r['views']} 종목{r['stocks']}")
        print(f"[dry-run] 총 {len(payload)}건 — 저장하지 않았습니다.")
        return

    if not payload:
        # 창이 전부 비었으면 **지우지 않는다.** 수집이 실패한 날 옛 목록이라도 남는 편이
        # 빈 카드보다 낫고, 화면은 어차피 창을 대조하지 않고 최신 저장분을 쓴다.
        print("[트렌딩] 저장할 것이 없어 기존 목록을 그대로 둡니다.")
        return

    # 정원이 줄어든 날(예: 36 → 20) 옛 뒷줄이 남지 않게 갈아 끼운다 — 먼저 넣고, 이번에 안 쓴 옛 줄만 지운다.
    # 창별로 먼저 지우던 때는 지운 뒤 upsert 가 끊기면 카드가 빈 채로 남았다(replace_rows 주석).
    replace_rows(db, "telegram_trending_message", payload, "window_key,rank", stamp_col="updated_at")
    print(f"[트렌딩] 총 {len(payload)}건 저장")


if __name__ == "__main__":
    main()
