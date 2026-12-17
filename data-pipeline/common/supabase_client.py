import json
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import httpx  # supabase(postgrest)가 쓰는 HTTP 클라이언트. 전송 예외 타입만 빌려 온다.
from postgrest.exceptions import APIError
from supabase import Client, create_client

from .config import SUPABASE_SECRET_KEY, SUPABASE_URL
from .timeutil import KST

PAGE_SIZE = 1000  # PostgREST 기본 상한

# 표 전체를 키셋으로 읽을 때 uuid 키를 구간으로 나눠 함께 읽는 갈래 수(load_keyset 주석 '나눠 읽기').
# 환경 변수 KEYSET_WORKERS 로 바꾼다. 1 이면 예전처럼 차례로만 읽는다(끄는 스위치).
KEYSET_WORKERS_DEFAULT = 8
KEYSET_WORKERS_MAX = 16
UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
# uuid 첫 글자(0~f)로 자른 16구간의 경계. 첫 구간은 아래가, 끝 구간은 위가 열려 있어 어떤 값도 빠지지 않는다.
_UUID_CUTS = [f"{h}0000000-0000-0000-0000-000000000000" for h in "123456789abcdef"]
UUID_RANGES: list[tuple[str | None, str | None]] = list(zip([None, *_UUID_CUTS], [*_UUID_CUTS, None]))

# 연결이 끊겼을 때 같은 페이지를 다시 받는 횟수와 그 사이 대기(초).
TRANSPORT_RETRIES = 3
TRANSPORT_BACKOFF = (1, 3, 8)


def execute_with_retry(q):
    """조회를 실행하되 **전송이 끊긴 경우에만** 같은 요청을 다시 던진다.

    2026-08-27 아침 파이프라인(run #156)이 `calculate_telegram_sentiment.py` 에서
    `httpx.RemoteProtocolError: <ConnectionTerminated error_code:0>` 로 죽었다.
    Supabase 앞단이 keep-alive 연결을 **정상 종료(GOAWAY)** 하면서, 마침 그 위에 실려
    있던 페이지 요청 하나가 예외가 된 것이다. 표가 잘린 것도 질의가 틀린 것도 아니라
    **연결만 끊긴 것**이라, 같은 요청을 새 연결로 다시 던지면 그대로 이어진다.

    **왜 postgrest 의 재시도로는 안 되나.** 거기에도 재시도가 있지만
    (`send_with_retry`) **HTTP 503·520 응답만** 본다. 전송 계층 예외는 애초에 응답이
    없어 그 조건에 안 걸리고 그대로 올라온다.

    **왜 하필 페이징이 위험한가.** 10만 행대 표는 1,000행씩 끊어 받으므로 스크립트
    하나가 **한 연결에 요청을 수백 번** 쏟는다(실측 2026-08-27: 위 스크립트가 읽는 표
    셋에서 567회·52초). 한 번의 확률은 작아도 요청 수만큼 쌓이고, 표가 자랄수록 매일
    커진다. 같은 이유로 이건 **재현되지 않는다** — 같은 조회를 로컬에서 완주시켜도
    멀쩡하고 직전 8회 실행 로그에도 없었다. "다시 돌리니 되던데"로 닫을 종류가 아니다.

    **앞단 게이트웨이의 5xx 도 다시 던진다**(2026-10-15). 그날 저녁 Supabase 디스크가 자동으로 늘어난 직후
    키셋 읽기 두 번이 Cloudflare `502: Bad gateway`(HTML 본문)로 죽어 카더라 센티먼트 집계와 시장 판정 집계가
    멈췄다(#734 · #735). postgrest 는 GET 503 · 520 만 다시 던지고, 그 밖의 코드는 `APIError` 로 올린다. 게이트웨이
    코드(GATEWAY_CODES)만 받고 PostgREST 자체 오류(문자열 코드 '57014' 등)는 그대로 올린다 — 질의가 틀린 것이다.

    ⚠️ **insert 에는 쓰지 않는다.** 요청은 닿았는데 응답만 못 받은 경우 다시 던지면 같은 행이
    두 번 들어간다. 조회는 몇 번을 던져도 결과가 같아서(키셋 페이지는 `key > last` 라 이전
    페이지와 무관하다) 안전하다. 유일 키 upsert 와 조건 delete 도 같다 — 같은 키를 같은 값으로
    덮고, 지운 행을 또 지울 뿐이다(replace_rows 가 그래서 쓴다).

    **쓰기에도 감싼다**(2026-11-04). 저녁 배당 잡에서 예탁원 배당 기록 upsert 가 500행씩 144번 중
    4번째에 Cloudflare 502 한 번을 받고 스텝째 죽었다(#804 · 코드는 문자열 '502'). 그 자리가 쓰기라
    읽기만 감싼 10-15 보강이 못 잡았다. 실행마다 요청을 수백 번 보내는 스크립트일수록 맞는다.

    **성공(2xx)인데 본문이 온전하지 않은 응답도 다시 던진다**(2026-12-17). 그런 응답은 예외가 아니라서 여기까지
    올라오지 않는다. get_client 가 만든 클라이언트가 받는 즉시 BrokenBodyError 로 바꿔 준다(check_read_body 주석).
    """
    for attempt in range(TRANSPORT_RETRIES + 1):
        try:
            return q.execute()
        except (httpx.TransportError, APIError) as exc:
            if isinstance(exc, APIError) and not is_gateway_error(exc):
                raise
            if attempt == TRANSPORT_RETRIES:
                raise
            delay = TRANSPORT_BACKOFF[attempt]
            if isinstance(exc, APIError):
                what = "게이트웨이가 5xx 를 돌려줘"
            elif isinstance(exc, BrokenBodyError):
                what = "응답 본문이 온전하지 않아"
            else:
                what = "연결이 끊겨"
            print(
                f"[재시도] {what} {delay}초 뒤 같은 페이지를 다시 받습니다 "
                f"({attempt + 1}/{TRANSPORT_RETRIES}) — {type(exc).__name__}: {str(exc)[:400]}",
                flush=True,
            )
            time.sleep(delay)


# 다시 던질 게이트웨이 응답 코드 — 502 · 503 · 504 와 Cloudflare 520~524. postgrest 의 APIError 는 HTML 본문을 못 읽으면
# 응답 코드를 정수로 code 에 담는다(10-15 로그: {'message': 'JSON could not be generated', 'code': 502, …}).
GATEWAY_CODES = frozenset({502, 503, 504, 520, 521, 522, 523, 524})


def is_gateway_error(exc: APIError) -> bool:
    try:
        return int(getattr(exc, "code", None)) in GATEWAY_CODES
    except (TypeError, ValueError):
        return False


def replace_rows(
    db, table: str, rows: list[dict], on_conflict: str, stamp_col: str = "created_at", where: dict | None = None
) -> None:
    """표를 이번 결과로 **갈아 끼운다** — 도중에 죽어도 표가 반쪽이 되거나 비지 않게.

    태그 표(extract_telegram_stocks · extract_telegram_us_stocks)와 집계 표(종목·테마 일별, 센티먼트·화제어,
    이슈 키워드)가 쓴다.

    예전엔 전량 delete 뒤 500행씩 insert 했다. 그중 한 요청만 끊겨도(execute_with_retry 주석의 GOAWAY) 앞 배치만 든
    표가 남았고, delete 와 insert 사이 몇 초 동안 들어온 페이지 요청은 빈 표를 읽었다. 다음 스텝이 그 표를 '전량
    재계산'의 재료로 쓰면 틀린 값이 퍼졌다(태그 표 → calculate_stock_daily). 실패 알림 문구('그 시점의 값이 화면에
    그대로 남아 있습니다')가 가정하는 것과 반대다(2026-10-01 점검 pipeline-telegram#0 · db#2).

    그래서 순서를 뒤집는다.
      1) 유일 키(on_conflict)로 upsert 한다. 행마다 이번 실행 시각을 stamp_col 에 찍는다.
      2) 전부 들어간 뒤에만 그 시각보다 옛 행 — 이번 결과에 없는 행 — 을 지운다.
    도중에 죽으면 표엔 지난 결과에 이번에 쓴 만큼이 덮여 있다. 지운 건 없다.
    where 를 주면 2) 를 그 범위(열 = 값)에서만 한다 — 기준일·창 하나만 갈아 끼우고 다른 날 행은 두는 표(미장 종목별 톤).

    upsert 는 같은 키를 같은 값으로 덮을 뿐이라 **다시 던져도 행이 늘지 않는다.** 그래서 끊긴 요청을
    execute_with_retry 로 다시 던진다 — 그 함수가 쓰기를 막는 까닭(insert 가 두 번 들어감)이 여기엔 없다.
    옛 행 지우기도 같은 조건을 한 번 더 던질 뿐이다.

    ⚠️ stamp_col 은 **직접 실어야 한다.** 열 기본값(now())은 INSERT 에만 붙어서, 이미 있던 키를 덮는 upsert 는 옛
       시각을 그대로 둔다. 그러면 2) 가 살아 있는 행까지 지운다.
    ⚠️ on_conflict 는 표의 유일 제약과 **열이 똑같아야** 한다(PostgREST 42P10). 행에는 표의 열을 빠짐없이 싣는다 —
       payload 에 없는 열은 upsert 가 옛 값을 그대로 둔다(insert 였다면 기본값이 됐다).
    ⚠️ rows 가 비면 아무것도 안 한다. 빈 결과로 갈아 끼우면 표가 통째로 빈다 — 앞 단계가 죽었을 때가 대부분이다.

    ## 큰 표는 바뀐 행만 쓴다(2026-10-09 · _replace_diff)

    위 방식은 매 실행 **모든 행**에 새 시각을 찍어 다시 쓴다. 7월부터 쌓인 기록이라 실행 한 번에 약 73만 행
    (태그 29만 · 화제어 19만 · 미국 태그 11만 …)인데, 메시지는 최근 7일만 다시 받으므로 표마다 최근 9일 행(9~11%)
    말고는 값이 그대로다. 행 수가 DIFF_MIN_ROWS 이상인 표는 지금 표를 읽어 **새 행 · 바뀐 행만 upsert 하고
    없어진 행만 지운다.** 계산은 여전히 전체를 다시 하므로 사전 · 규칙을 바꾸면 지난 기록에도 그대로 반영된다.
    - 다 쓴 뒤 표를 다시 읽어 계산 결과와 한 행도 다르지 않은지 확인한다. 다르면 그 자리에서 예전 방식으로 다시 쓴다.
    - 일요일 아침 실행(FULL_WEEKDAY)은 예전 방식으로 전부 다시 쓴다. 위 확인까지 빠져나간 어긋남도 길어야 일주일이다.
    - REPLACE_ROWS_MODE=full 이면 늘 예전 방식(끄는 스위치) · check 면 몇 행을 쓸지 세기만 하고 아무것도 안 쓴다.
    - 바뀌었나는 **값을 뭉개지 않고** 본다(JSON 왕복한 그대로 같은가). 틀려도 '다르다' 쪽으로만 틀린다 — 더 쓸 뿐
      옛 값이 남지는 않는다. 그래서 표마다 찍는 '바뀜' 수가 매번 전체에 가까우면 비교가 헛도는 것이다.
    """
    if not rows:
        print(f"[안내] {table} — 이번 결과가 비어 표를 그대로 둡니다")
        return
    mode = replace_mode()
    if mode != "full" and len(rows) >= DIFF_MIN_ROWS:
        try:
            if _replace_diff(db, table, rows, on_conflict, stamp_col, where, check_only=(mode == "check")):
                return
        except Exception as exc:  # noqa: BLE001 — 아래 예전 방식으로 갈아 끼운다
            print(f"[경고] {table} 바뀐 행만 쓰기가 실패해 예전 방식으로 전부 다시 씁니다 — {type(exc).__name__}: {exc}", flush=True)
    elif mode == "check":
        print(f"[확인 모드] {table} {len(rows):,}행 — 작은 표라 예전 방식 대상(쓰지 않음)", flush=True)
        return
    _replace_full(db, table, rows, on_conflict, stamp_col, where)


# 바뀐 행만 쓰는 표의 문턱. 이보다 작은 표(순위 · 종목별 톤 · 테마/센티먼트 일별 2천 행대)는 예전 방식 그대로 —
# 줄일 몫이 작고, 그런 표엔 id 열이 없는 것도 있다(telegram_issue_keyword · telegram_us_stock_tone).
DIFF_MIN_ROWS = 5000
# 이 요일 오전 실행은 전부 다시 쓴다(0=월 … 6=일). 주말 아침이 가장 한가하다. 토요일이 아니라 일요일인 것은
# 바뀐 행만 쓰기를 처음 넣은 날(2026-10-09 금) 다음 실행이 토 아침이라, 첫 실행부터 새 경로를 타게 하려고.
FULL_WEEKDAY = 6


def replace_mode(now: datetime | None = None) -> str:
    """'full'(예전 방식) · 'diff'(바뀐 행만) · 'check'(세기만). 환경 변수가 있으면 그걸 따른다."""
    forced = (os.environ.get("REPLACE_ROWS_MODE") or "").strip().lower()
    if forced in ("full", "diff", "check"):
        return forced
    now = (now or datetime.now(KST)).astimezone(KST)
    return "full" if now.weekday() == FULL_WEEKDAY and now.hour < 12 else "diff"


def _canon(v):
    """비교용 값. DB 가 돌려준 것과 같은 모양으로 — 보낼 때와 같은 JSON 왕복을 한 번 거친다. 값은 뭉개지 않는다."""
    return json.loads(json.dumps(v, ensure_ascii=False, default=str))


def _diff_columns(rows: list[dict], stamp_col: str) -> list[str]:
    return sorted({k for r in rows for k in r} - {stamp_col})


def _same_as_table(db, table: str, rows: list[dict], keys: list[str], cols: list[str], where: dict | None) -> tuple[bool, str]:
    """표(where 범위)가 rows 와 행 수 · 값이 똑같은가. 다르면 첫 차이를 사람이 읽는 말로."""
    after = _load_scope(db, table, cols, where)
    if len(after) != len(rows):
        return False, f"행 수 {len(after):,} ≠ 계산 {len(rows):,}"
    have = {tuple(_canon(a[k]) for k in keys): a for a in after}
    for r in rows:
        k = tuple(_canon(r[c]) for c in keys)
        a = have.get(k)
        if a is None:
            return False, f"키 {k} 가 표에 없음"
        bad = next((c for c in cols if _canon(r.get(c)) != a.get(c)), None)
        if bad:
            return False, f"키 {k} 의 {bad}: 표 {a.get(bad)!r} ≠ 계산 {_canon(r.get(bad))!r}"
    return True, ""


def _load_scope(db, table: str, cols: list[str], where: dict | None) -> list[dict]:
    narrow = None
    if where:
        def narrow(q):
            for col, value in where.items():
                q = q.eq(col, value)
            return q
    return load_keyset(db, table, ",".join(["id", *cols]), "id", narrow=narrow)


def _replace_diff(db, table: str, rows: list[dict], on_conflict: str, stamp_col: str, where: dict | None, *, check_only: bool) -> bool:
    """새 행 · 바뀐 행만 upsert, 없어진 행만 지우고, 다시 읽어 확인한다. 확인이 어긋나면 False(호출부가 예전 방식으로)."""
    t0 = time.time()
    keys = [k.strip() for k in on_conflict.split(",")]
    cols = _diff_columns(rows, stamp_col)
    existing = _load_scope(db, table, cols, where)
    by_key = {tuple(_canon(e[k]) for k in keys): e for e in existing}
    new_keys: set[tuple] = set()
    changed: list[dict] = []
    for r in rows:
        k = tuple(_canon(r[c]) for c in keys)
        new_keys.add(k)
        e = by_key.get(k)
        if e is None or any(_canon(r.get(c)) != e.get(c) for c in cols):
            changed.append(r)
    stale_ids = [e["id"] for k, e in by_key.items() if k not in new_keys]
    added = sum(1 for r in changed if tuple(_canon(r[c]) for c in keys) not in by_key)
    t_read = time.time() - t0
    summary = (
        f"{table} 계산 {len(rows):,}행 · 새 {added:,} · 바뀜 {len(changed) - added:,} · 지움 {len(stale_ids):,} · "
        f"그대로 {len(rows) - len(changed):,}"
    )
    if check_only:
        print(f"[확인 모드] {summary} (읽기 {t_read:.0f}초 · 쓰지 않음)", flush=True)
        return True

    t1 = time.time()
    stamp = datetime.now(timezone.utc).isoformat()
    for i in range(0, len(changed), 500):
        batch = [{**r, stamp_col: stamp} for r in changed[i : i + 500]]
        execute_with_retry(db.table(table).upsert(batch, on_conflict=on_conflict))
    for i in range(0, len(stale_ids), 200):
        execute_with_retry(db.table(table).delete().in_("id", stale_ids[i : i + 200]))
    t_write = time.time() - t1

    t2 = time.time()
    ok, why = _same_as_table(db, table, rows, keys, cols, where)
    t_check = time.time() - t2
    if not ok:
        print(f"[경고] {table} 바뀐 행만 쓴 뒤 표가 계산과 다릅니다({why}) — 예전 방식으로 전부 다시 씁니다.", flush=True)
        return False
    print(f"[갈아 끼우기] {summary} · 확인 같음 (읽기 {t_read:.0f}초 · 쓰기 {t_write:.0f}초 · 확인 {t_check:.0f}초)", flush=True)
    return True


def _replace_full(db, table: str, rows: list[dict], on_conflict: str, stamp_col: str, where: dict | None) -> None:
    """예전 방식 — 모든 행을 이번 시각으로 upsert 하고, 그보다 옛 행을 지운다(replace_rows 주석 1) · 2))."""
    t0 = time.time()
    stamp = datetime.now(timezone.utc).isoformat()
    # 한 요청이 크면 statement timeout 에 걸린다. 다른 쓰기와 같은 500행 단위.
    for i in range(0, len(rows), 500):
        batch = [{**r, stamp_col: stamp} for r in rows[i : i + 500]]
        execute_with_retry(db.table(table).upsert(batch, on_conflict=on_conflict))
    q = db.table(table).delete().lt(stamp_col, stamp)
    for col, value in (where or {}).items():
        q = q.eq(col, value)
    execute_with_retry(q)
    print(f"[갈아 끼우기] {table} {len(rows):,}행 전부 다시 씀 ({time.time() - t0:.0f}초)", flush=True)


class BrokenBodyError(httpx.TransportError):
    """조회가 2xx 로 끝났는데 본문이 비었거나 JSON 으로 안 읽힌다. 전송 예외로 쳐서 execute_with_retry 가 다시 던진다."""


def check_read_body(response: httpx.Response) -> None:
    """조회 응답의 본문이 온전한지 본다. 아니면 BrokenBodyError — get_client 가 모든 응답에 건다.

    2026-12-17 저녁 국장 · 미장 종목 일별 집계가 같은 실행에서 잇달아 죽었다(#862 · #863). 큰 표를 나눠 읽다가
    `page[-1][key]` 에서 `TypeError: string indices must be integers, not 'str'` 가 났다. 페이지가 행 목록이 아니라
    **글자**였다. postgrest 는 2xx 본문을 JSON 으로 못 읽으면 예외를 내지 않고 본문 글자를 그대로 data 에 담는다.

    죽은 것은 그나마 나은 쪽이다. 같은 자리에서 **오류 없이 행이 빠질 수도 있다**(로컬 재현).
      - 본문이 비면 postgrest 가 data 를 [] 로 준다. 페이지를 이어 읽는 쪽은 '표가 여기서 끝났다'로 읽는다.
      - gzip 이 앞부분에서 끊기면 풀린 글자가 하나도 없어 위와 같다. httpx 는 덜 온 gzip 을 오류로 치지 않는다.
      - 글자 수가 1,000 보다 적으면 '마지막 페이지'로 치고, 글자 하나하나가 행처럼 섞인다.
    PostgREST 는 맞는 행이 없어도 `[]` 두 글자를 보낸다. 그래서 빈 본문은 언제나 깨진 응답이다.

    ⚠️ **GET 만 본다.** 쓰기(return=minimal)와 HEAD(건수만 셀 때)는 본문이 비는 것이 정상이다.
    ⚠️ postgrest 가 준 data 로는 '맞는 행이 없음'과 '본문이 빔'이 똑같이 [] 라 못 가른다. 그래서 응답 원문을 본다.
    """
    if response.request.method != "GET" or not response.is_success:
        return
    try:
        body = response.read()
    except httpx.DecodingError as exc:  # 압축이 깨졌다. TransportError 가 아니라서 그대로 두면 다시 안 던진다.
        raise BrokenBodyError(f"{_response_summary(response)} · 압축을 못 풂({exc})", request=response.request) from exc
    try:
        json.loads(body)
    except ValueError as exc:  # JSONDecodeError · UnicodeDecodeError
        raise BrokenBodyError(
            f"{_response_summary(response)} · 본문 {len(body):,}바이트 · 앞 {body[:60]!r} · 뒤 {body[-60:]!r}",
            request=response.request,
        ) from exc


def _response_summary(response: httpx.Response) -> str:
    """깨진 응답을 로그에서 알아볼 만큼만. 주소에서는 표 이름만 쓴다."""
    h = response.headers
    return (
        f"{response.request.url.path.rsplit('/', 1)[-1]} {response.status_code} {h.get('content-type')} · "
        f"압축 {h.get('content-encoding')} · 범위 {h.get('content-range')} · cf-ray {h.get('cf-ray')}"
    )


def get_client() -> Client:
    client = create_client(SUPABASE_URL, SUPABASE_SECRET_KEY)
    # 표 조회가 쓰는 httpx 클라이언트에 건다. execute_with_retry 를 거치지 않는 조회도 깨진 본문을 조용히 넘기지 않는다.
    session = client.postgrest.session
    hooks = session.event_hooks
    session.event_hooks = {**hooks, "response": [*hooks["response"], check_read_body]}
    return client


def has_column(db, table: str, column: str) -> bool:
    """그 표에 그 열이 있나. **마이그레이션이 아직 안 돌았을 때 파이프라인이 죽지 않게** 쓴다.

    PostgREST 는 없는 열을 select 하면 요청 자체를 거절한다(42703). 열 하나가 더해지는
    변경은 코드가 먼저 배포되고 SQL 은 사람이 나중에 돌리는 순서가 잦아서, 그 사이 실행이
    "없는 열" 한 줄로 통째로 멎는다. 한 행만 골라 물어보고 안 되면 없는 것으로 친다 —
    호출부는 그 열 없이 예전처럼 돈다.
    """
    try:
        db.table(table).select(column).limit(1).execute()
        return True
    except Exception:  # noqa: BLE001
        return False


def load_all(db, table: str, columns: str, order_by: str = "id") -> list[dict]:
    """표 전체를 페이지를 이어 받아 읽는다.

    이 함수가 막는 함정은 **두 개**다. 하나만 알고 있으면 나머지에 당한다.

    1) 1,000행 상한. PostgREST는 한 번에 최대 1,000행만 주는데 **에러 없이 조용히
       자른다**. 행이 그 이상 쌓일 수 있는 표를 그냥 select 하면 뒷부분이 소리 없이
       사라진다. 실제로 코스닥 승인으로 stocks 가 944 → 2,765행이 되자 종목 사전에서
       1,765개가 잘려나갔다(KOSPI만일 땐 944행이라 우연히 안 걸리던 잠복 버그였다).

    2) 정렬 없는 페이징. `.range()` 로 페이지를 이어 받으려면 페이지 사이에 행 순서가
       고정돼 있어야 한다. ORDER BY 가 없거나 **정렬 키가 유일하지 않으면** 동일값
       구간의 순서가 요청마다 달라져, 페이지 경계에서 행이 빠지거나 겹친다. 그래서
       `order_by` 는 반드시 유일 키여야 한다(대부분 `id`, stocks 는 `code`).
       posted_at·analyzed_at·date 처럼 값이 겹치는 컬럼은 정렬해도 안 한 것과 같다.

    (2)가 (1)보다 지독한 이유: 잘린 건 총 건수를 세면 보이지만, 이건 **총 건수가
    맞아 보인다**. 실측으로 4,054행 표를 4,029행으로 읽었고, 그렇게 빠진 25행이
    '미분류'로 보여 이미 분류한 메시지를 LLM 에 다시 보냈다(=이중 과금).

    **행 수가 1,000을 넘길 수 있는 조회는 반드시 이걸 쓸 것.**
    """
    rows: list[dict] = []
    start = 0
    while True:
        page = execute_with_retry(
            db.table(table)
            .select(columns)
            .order(order_by)
            .range(start, start + PAGE_SIZE - 1)
        ).data
        if not page:
            break
        rows += page
        start += PAGE_SIZE
    return rows


def load_keyset(db, table: str, columns: str, key: str = "id", narrow=None) -> list[dict]:
    """**키셋 페이징**으로 읽는다. 큰 표는 load_all 대신 이걸 쓴다.

    load_all 과 결과는 같고 방식만 다르다. 저쪽은 `.range(start, start+999)` 로 넘기는데,
    OFFSET 은 건너뛴 행을 **매번 다시 훑는다** — 마지막 페이지가 표 전체를 스캔한다.
    그래서 표가 자라면 어느 순간 한 페이지가 `statement_timeout`(8초)을 넘긴다.

    실측(2026-08-11):
        telegram_message_us_stocks   38,319행    3.2초
        telegram_message_analysis   105,951행   10.9초
        telegram_messages           143,686행   24.8초   ← 간헐적으로 57014 로 죽었다

    키셋은 `key > 마지막값` 으로 좁혀 인덱스를 타므로 페이지마다 비용이 일정하다.

    `narrow` 는 페이지 질의에 조건을 더 거는 콜백이다(`lambda q: q.gte("posted_at", …)`).
    **창을 좁힌 조회일수록 이게 더 급하다.** 필터를 건 OFFSET 은 페이지마다 필터를 다시
    적용하고 건너뛴 행까지 훑어, 표 전체를 읽는 것보다 먼저 죽는다 — 2026-08-13 오전
    파이프라인이 그렇게 멈췄다. 같은 실행에서 **필터 없는** load_all 세 곳은 멀쩡했다.
    갈림선은 표 크기가 아니라 `필터 + OFFSET` 조합이다.

    ⭐ **재는 값은 총 소요가 아니라 '한 페이지 최악값'이다.** 천장은 statement 하나에
    걸리지, 전체 소요에 걸리지 않는다. 총 소요는 캐시 온도에 좌우돼 옛·새가 뒤집히기도
    한다(같은 조회를 번갈아 돌리니 59.8s/20.3s 였다가 28.5s/28.2s 였다).
    실측(2026-08-13, 창 14일 84페이지 × 2회, telegram_messages 156,180행):
        한 페이지 최악  OFFSET 6.91초  →  키셋 0.65초   ← 천장 8초
        한 페이지 p95   OFFSET 1.94초  →  키셋 0.36초
    같은 창에서 83,225행이 본문까지 동일함을 대조해 확인했다.

    ⚠️ **key 는 반드시 유일해야 한다**(load_all 의 order_by 와 같은 제약). 값이 겹치면
    경계에서 행이 빠지거나 겹친다 — posted_at·date 같은 컬럼은 정렬해도 안 한 것과 같다.

    ⚠️ **columns 에 key 를 반드시 넣을 것.** 다음 페이지의 시작점을 마지막 행에서 뽑기
    때문이다. load_all 호출부는 39곳 중 24곳이 키 컬럼을 안 뽑고 있어, 옮길 때 자주
    밟는다. 아래에서 첫 페이지를 보고 곧장 알려 준다(조용히 KeyError 로 죽지 않도록).

    ⚠️ 문자열 비교로 넘긴다. uuid·text 키는 그대로 되고, 정수 키도 PostgREST 가
    형변환해 준다. 다만 **정수 키를 문자열로 비교하면 순서가 사전순**이 되므로
    (10 < 9), 정수 키 표에는 쓰지 말 것 — 이 저장소의 큰 표는 전부 uuid 다.

    ⏸ load_all 자체를 이걸로 바꾸는 게 옳지만, 그 함수는 국장 파이프라인 스무 곳이
       쓰고 있어 아직 안 건드린다. **필요한 호출부만 명시적으로 옮긴다.**

    ## 나눠 읽기 (2026-11-20)

    페이지를 차례로 받으면 시간이 거의 **왕복 대기**다. 가벼운 페이지 한 장은 gzip 37KB 이고 서울에서 0.055초인데
    깃헙 러너에서는 0.29~0.79초였다(서부~동부). 한 실행이 큰 표를 스텝마다 처음부터 다시 읽어 페이지 요청이
    1만 번 안팎이고, 러너가 미국 동부에 걸린 날은 update 잡이 45분 더 걸렸다(10-22~11-20 59회 실측).

    그래서 **조건 없이 표 전체를 읽고 키가 uuid 일 때**는 키를 첫 글자로 16구간(UUID_RANGES)으로 잘라 여러
    갈래가 함께 읽는다(_load_keyset_split). 구간마다 하는 일은 위와 같은 키셋이고, 구간을 순서대로 이으면
    차례로 읽은 것과 행도 순서도 같다. 실측(서울, 운영 표 여덟 개 · 합 2,266,427행): 행과 순서 전부 동일,
    차례 299초 → 나눠 81초. telegram_messages(666,991행)는 190 → 62초, 나머지 일곱은 5~6배.
    가장 큰 표를 나눠 읽는 것이 두 벌 겹쳐도(16갈래) 곁에서 던진 다른 조회의 응답은 그대로였다(중앙 31~34ms).

    - 첫 페이지는 예전처럼 받는다. 그 장이 꽉 찼고 키가 uuid 꼴일 때만 나눠 읽는다. 한 장짜리 표, 키가 uuid 가
      아닌 표(`code` · 테스트의 가짜 표)는 그대로 차례로 읽는다.
    - ⚠️ `narrow` 가 있으면 나누지 않는다. 필터를 건 id 순 페이지는 기본키를 걸으며 거르느라 한 장이 수 초씩
      걸릴 수 있다(load_window_keyset 주석). 그런 조회를 여덟 갈래로 겹치면 DB 가 그만큼 한꺼번에 일한다.
      조건 없는 전체 읽기는 한 장이 0.05초라 갈래를 겹쳐도 가볍다.
    - 갈래 수는 KEYSET_WORKERS(기본 8). 1 이면 이 길을 안 탄다.
    """
    rows: list[dict] = []
    last: str | None = None
    while True:
        q = db.table(table).select(columns).order(key).limit(PAGE_SIZE)
        if narrow is not None:
            q = narrow(q)
        if last is not None:
            q = q.gt(key, last)
        page = execute_with_retry(q).data or []
        if not page:
            break
        if key not in page[0]:
            raise ValueError(
                f"키셋 페이징은 select 에 키 컬럼이 있어야 한다: key={key!r} columns={columns!r}"
            )
        if (
            last is None
            and narrow is None
            and len(page) == PAGE_SIZE
            and keyset_workers() > 1
            and _is_uuid(page[0][key])
            and _is_uuid(page[-1][key])
        ):
            # 받은 첫 장은 버리고 구간마다 처음부터 읽는다. 요청 한 번을 더 쓰는 대신 이을 자리를 따질 일이 없다.
            return _load_keyset_split(db, table, columns, key)
        rows += page
        last = page[-1][key]
        if len(page) < PAGE_SIZE:
            break
    return rows


def keyset_workers() -> int:
    """나눠 읽는 갈래 수. KEYSET_WORKERS 가 숫자가 아니면 기본값, 1~KEYSET_WORKERS_MAX 밖이면 그 안으로 당긴다."""
    raw = (os.environ.get("KEYSET_WORKERS") or "").strip()
    try:
        n = int(raw) if raw else KEYSET_WORKERS_DEFAULT
    except ValueError:
        n = KEYSET_WORKERS_DEFAULT
    return max(1, min(n, KEYSET_WORKERS_MAX))


def _is_uuid(value) -> bool:
    return isinstance(value, str) and UUID_RE.match(value) is not None


def _load_keyset_split(db, table: str, columns: str, key: str) -> list[dict]:
    """표 전체를 UUID_RANGES 구간으로 나눠 여러 갈래가 함께 읽는다. 결과는 차례로 읽은 것과 행 · 순서가 같다.

    구간은 `[아래, 위)` 이고 첫 구간은 아래가, 끝 구간은 위가 없다 — 어느 구간에도 안 드는 값이 없다. 구간 안에서는
    load_keyset 과 같은 키셋(`key > 마지막값`)이고, 구간을 0…f 순서로 이으면 전체가 키 순서다.

    갈래마다 클라이언트를 따로 만든다(진짜 클라이언트일 때). 연결 하나를 여러 스레드가 나눠 쓰지 않으니 한 갈래의
    연결이 끊겨도(execute_with_retry 주석의 GOAWAY) 다른 갈래는 그대로 간다. 테스트의 가짜 표는 그대로 넘겨 쓴다.
    한 갈래라도 예외를 내면 그대로 올린다 — 일부 구간만 든 결과를 돌려주지 않는다.
    """
    local = threading.local()

    def reader():
        if not isinstance(db, Client):
            return db
        if not hasattr(local, "client"):
            local.client = get_client()
        return local.client

    def read_range(bounds: tuple[str | None, str | None]) -> list[dict]:
        lo, hi = bounds
        client = reader()
        part: list[dict] = []
        last: str | None = None
        while True:
            q = client.table(table).select(columns).order(key).limit(PAGE_SIZE)
            if last is not None:
                q = q.gt(key, last)
            elif lo is not None:
                q = q.gte(key, lo)
            if hi is not None:
                q = q.lt(key, hi)
            page = execute_with_retry(q).data or []
            part += page
            if len(page) < PAGE_SIZE:
                return part
            last = page[-1][key]

    with ThreadPoolExecutor(max_workers=keyset_workers()) as pool:
        parts = list(pool.map(read_range, UUID_RANGES))
    return [row for part in parts for row in part]


def load_all_keyset(db, table: str, columns: str, key: str = "id") -> list[dict]:
    """표 **전체**를 키셋으로 읽는다 — load_keyset 의 창 없는 판(주의사항도 그쪽에)."""
    return load_keyset(db, table, columns, key)


def load_window_keyset(
    db, table: str, columns: str, since: str, ts: str = "posted_at", key: str = "id", narrow=None
) -> list[dict]:
    """시각 열로 창을 자른 조회를 **(시각, 유일키) 복합 키셋**으로 읽는다.

    load_keyset 과 결과는 같고 **정렬 축만 다르다.** 저쪽은 `order id` 인데, 창을 `posted_at >= X`
    로 자른 조회를 id 순으로 1,000건씩 끊으면 플래너 앞에 계획이 둘 놓인다 —
    posted_at 인덱스로 창 안 행만 모아 id 로 정렬하는 것과, **기본키 인덱스를 id 순으로
    걸으며 창에 드는 행을 1,000건 만날 때까지 거르는 것.** 뒤쪽은 창 밖 행까지 훑는다.
    uuid 는 시각과 무관하게 흩어져 있어 창이 표의 4% 면 한 페이지에 표의 1/13 을 힙에서
    무작위로 읽고, 표가 커질수록(2026-08 15만 → 09-15 31만 행) 그 비용이 자란다.

    어느 쪽을 고를지는 통계·연결 상태에 따라 뒤집힌다. 플랜 자체는 못 본다(PostgREST 의
    plan 미디어 타입이 꺼져 있다) — 아래 실측이 근거다(2026-09-15 20:46 KST, 같은 연결에서
    잇달아, 창 4일 12,842행):
        order id  + text is not null   페이지당 7.04~7.73초   ← 천장 8초 바로 아래
        order id  (text 조건 없음)     페이지당 0.25~1.30초
        5분 뒤 같은 두 조회             둘 다 0.1초대
    그날 저녁 파이프라인(19:31 KST)은 이 조회의 한 페이지가 8초를 넘겨 57014 로 죽었다 —
    같은 모양의 조회(generate_move_reasons)가 4분 전엔 살아남은 채로. 2026-08-13·08-14
    에도 같은 자리에서 죽었고 그때마다 다른 처방(키셋·본문 제외)을 했지만, 정렬 축이
    id 인 한 저 계획은 후보에 남아 있었다.

    정렬을 `(posted_at, id)` 로 잡으면 기본키 인덱스는 이 정렬을 못 주므로 **저 계획이
    후보에서 빠진다.** 남는 건 posted_at 인덱스를 창의 시작점부터 걷는 것뿐이라 페이지
    비용이 창 크기에만 묶인다. 실측(같은 날, 같은 창): 페이지 최악 0.18초 · 중앙 0.08초,
    행 집합은 load_keyset 과 동일(12,842행 · 중복 0).

    posted_at 은 유일하지 않아(같은 초에 여러 채널이 올린다) id 를 둘째 키로 쓴다.
    다음 페이지는 `ts >= 마지막ts AND (ts > 마지막ts OR key > 마지막key)` — 첫 조건이
    인덱스 시작점이고 괄호가 같은 초의 앞 행을 뺀다. 마지막값은 PostgREST 가 준 문자열을
    그대로 돌려보낸다(timestamptz 는 왕복이 무손실이다).

    ⚠️ **columns 에 ts 와 key 를 둘 다 넣을 것** — 다음 페이지의 시작점을 마지막 행에서 뽑는다.
    ⚠️ narrow 에 `.or_()` 를 쓰는 조회도 된다. PostgREST 는 `or=` 를 여러 개 받아 AND 로
       묶는다(아래 키셋 조건도 `or=` 하나를 쓴다).
    ⚠️ columns 에 임베드(`자식표(열,열)`)를 넣어도 된다 — 정렬·키셋 조건은 부모 표 열에만
       걸린다. generate_us_telegram_narratives.load_us_messages 가 언급 표를 이렇게 붙인다.
    ⚠️ 창이 아니라 표 전체를 읽는 자리엔 load_all_keyset 이 맞다 — 거기선 기본키 걷기가
       옳은 계획이라 이 문제가 없다.

    같은 축으로 먼저 옮긴 자리가 있다 — common/channel_breadth._window_message_keys
    (2026-09-09, `gte` 로 겹쳐 읽고 집합으로 중복을 흘리는 방식). 그쪽이 본 병은 창이 클 때
    (30일 16만 행) **첫 페이지가 창 전체를 정렬**해 2초를 쓰고 뒤로 갈수록 싸지는 것이었고,
    여기서 본 병은 창이 작아도(4일 1.3만 행) **페이지마다 7초로 일정**한 것이라 모양이
    다르다. id 정렬이 여는 느린 계획이 둘인 셈이고, 처방은 같다.
    """
    rows: list[dict] = []
    last_ts: str | None = None
    last_key: str | None = None
    while True:
        q = db.table(table).select(columns).order(ts).order(key).limit(PAGE_SIZE)
        if narrow is not None:
            q = narrow(q)
        if last_ts is None:
            q = q.gte(ts, since)
        else:
            q = q.gte(ts, last_ts).or_(f"{ts}.gt.{last_ts},{key}.gt.{last_key}")
        page = execute_with_retry(q).data or []
        if not page:
            break
        if ts not in page[0] or key not in page[0]:
            raise ValueError(
                f"복합 키셋은 select 에 두 키 컬럼이 있어야 한다: ts={ts!r} key={key!r} columns={columns!r}"
            )
        rows += page
        last_ts, last_key = page[-1][ts], page[-1][key]
        if len(page) < PAGE_SIZE:
            break
    return rows
