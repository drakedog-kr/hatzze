"""'N개 채널' — 창 안에서 그 종목을 언급한 **서로 다른 채널 수**('관심의 폭').

**lib/telegram-data.ts 의 recentChannelCount 를 옮긴 것이다.** Python 과 TS 라 import 로
공유할 수 없어 손으로 맞춘 사본이고, 저쪽을 고치면 여기도 고쳐야 한다(common/surging.py
와 같은 사정).

왜 telegram_stock_daily.channel_count 를 쓰지 않나
--------------------------------------------------
그 열은 '그날 그 종목을 다룬 채널 수'다. 날이 달라지면 채널 명단도 달라지므로,
여러 날을 묶은 값은 합집합이지 일별 개수의 최대치도 합계도 아니다. 예전에는 화면
급부상 카드·저녁 방송·주간 방송 셋이 **하루 최대치**(max)를 '개 채널'로 적었는데,
그러면 창을 늘려도 값이 커지지 않아 **창이 길수록 채널이 적은** 겉보기에 불가능한
조합이 나온다. 2026-07-31 SK하이닉스 실측:

    3일 창  1,882회 언급 · max 174 · distinct 201
    7일 창  2,822회 언급 · max 174 · distinct 218

max 는 두 창에서 같은 174(7/29 하루치)인데 언급만 늘어, 사이트(3일)가 주간 방송(7일)
보다 큰 채널 수를 말했다. 합집합은 일별 개수만으로 복원할 수 없어 원자료를 봐야 한다.

비용
----
telegram_message_stocks 를 telegram_messages 에 !inner 로 조인해(복합 FK, migration_013)
창 안의 행만 받는다. 종목 하나가 1~3 페이지다(3일 창 실측: 급부상 5종목이 각 1페이지
0.06~0.17초, SK하이닉스 같은 대형주가 2페이지). 표시할 몇 건에만 부르므로 전체 비용도
그만큼이다.

⚠️ 페이징 필수. 인기 종목은 7일치가 1,000행을 훌쩍 넘고(SK하이닉스 2,822행),
PostgREST 는 넘친 만큼을 **에러 없이** 잘라서 채널 수가 조용히 적게 나온다.
정렬 키는 두 함수 다 **좁히는 필터와 같은 축**이다 — 종목으로 좁히는 `_mentions_by_code` 는
`(stock_code, id)`, 날짜로 좁히는 `_window_message_keys` 는 `posted_at`. 까닭은 각 함수 docstring 에 적었다.

⚠️⚠️ **OFFSET 이 아니라 키셋으로 넘긴다.** 조인과 날짜 필터가 걸린 질의에 OFFSET 을 쓰면
페이지마다 그 필터를 다시 적용하고 건너뛴 행까지 훑는다. 2026-08-13·08-14 실행에서
`000660`(언급이 가장 많은 종목) 한 건이 `57014`(statement timeout)로 죽어 "관심의 폭"이
59종목만 저장됐다 — 그 종목만 화면이 렌더마다 직접 세는 느린 경로로 떨어졌다.
[[project-pipeline-krx-ecos-staleness]] 의 그 조합이고, 처방도 같다.
"""

from __future__ import annotations

from config.stock_extraction import is_house

from .supabase_client import execute_with_retry

PAGE = 1000
# `.in_()` 에 넣을 종목 수 상한 — 넘으면 서버에서 안 좁히고 전부 받아 고른다.
IN_LIST_MAX = 200


def _keys_at_instant(db, instant: str) -> set[tuple[str, int]]:
    """같은 시각(posted_at) 행만 id 키셋으로 마저 읽는다. 아래 타이 처리 전용."""
    keys: set[tuple[str, int]] = set()
    last_id: str | None = None
    while True:
        q = (
            db.table("telegram_messages")
            .select("id,channel_handle,message_id")
            .eq("posted_at", instant)
            .order("id")
            .limit(PAGE)
        )
        if last_id is not None:
            q = q.gt("id", last_id)
        page = execute_with_retry(q).data or []
        if not page:
            break
        keys.update((r["channel_handle"], r["message_id"]) for r in page)
        last_id = page[-1]["id"]
        if len(page) < PAGE:
            break
    return keys


def _window_message_keys(db, first_date: str, last_date: str) -> set[tuple[str, int]]:
    """창 안 메시지의 (채널, 메시지ID) 집합. 좁은 축 + 키셋이라 조인이 없다.

    ⚠️⚠️ **정렬키는 `posted_at` 이다. `id` 로 되돌리지 말 것.**
    예전엔 `id`(uuid) 로 넘겼다. 키셋이라 안전하다고 봤지만, 날짜 범위로 거른 질의를
    `id` 로 정렬하면 인덱스 하나가 둘을 다 못 맡는다. 서버는 창에 드는 행을 **전부**
    모아 정렬한 뒤 앞 1,000행만 돌려주므로, 한 페이지 비용이 창 크기에 비례하고
    **첫 페이지가 가장 비싸다.**

    2026-09-09 저녁 발송이 그 첫 페이지에서 `57014`(statement timeout)로 죽어 마감
    리포트가 통째로 안 나갔다. 창은 12,648행으로 크지도 않았다 — 더 큰 창에서는
    멀쩡히 돌던 질의라 "행이 늘어 넘었다"가 아니라 원래 8초 코앞이었던 것이다.

    `posted_at` 으로 넘기면 `telegram_messages_posted_at_idx`(migration_009) 하나가
    범위와 정렬을 같이 맡아 페이지마다 인덱스 구간만 읽는다. 비용이 창 크기와
    무관해진다. 실측(2026-09-09, 같은 집합이 나오는지 대조하며):

        창       행수      id 정렬 첫 페이지 / 총        posted_at 첫 페이지 / 총
        3일    12,648     0.08초 / 0.8초              0.04초 / 0.5초
        10일   43,000     0.05초 / 4.5초              0.04초 / 1.8초
        30일  161,135     2.00초 / 32.5초             0.04초 / 6.1초

    ⚠️ `posted_at` 은 유일하지 않다. 그래서 `gt` 가 아니라 `gte` 로 겹쳐 읽고 집합으로
    중복을 흘린다(경계 시각의 행을 놓치지 않으려면 이래야 한다). 한 시각이 한 페이지를
    통째로 채우면 커서가 안 움직이는데, 그때만 그 시각을 id 키셋으로 마저 읽고 다음
    시각으로 건너뛴다. 실측(2026-09-09, 30일 161,135행): 한 시각에 가장 많이 몰린 게
    15건이라 이 갈래는 사실상 안 타지만, 조용히 잘리는 것보다는 낫다.
    """
    end_exclusive = _next_day(last_date)
    end_iso = f"{end_exclusive}T00:00:00+09:00"
    keys: set[tuple[str, int]] = set()
    cursor = f"{first_date}T00:00:00+09:00"
    while True:
        # 연결이 끊기면 같은 페이지를 다시 받는다 — 30일 창이면 한 연결에 백 번 넘게 왕복한다
        # (execute_with_retry 주석 · 2026-10-08 extract_telegram_stocks 가 같은 끊김으로 죽었다).
        page = (
            execute_with_retry(
                db.table("telegram_messages")
                .select("posted_at,channel_handle,message_id")
                .gte("posted_at", cursor)
                .lt("posted_at", end_iso)
                .order("posted_at")
                .limit(PAGE)
            ).data
            or []
        )
        if not page:
            break
        keys.update((r["channel_handle"], r["message_id"]) for r in page)
        if len(page) < PAGE:
            break
        nxt = page[-1]["posted_at"]
        if nxt != cursor:
            cursor = nxt
            continue
        # 한 시각이 페이지를 통째로 채웠다(위 주석). 그 시각을 마저 읽고 다음으로 넘긴다.
        keys |= _keys_at_instant(db, cursor)
        after = (
            execute_with_retry(
                db.table("telegram_messages")
                .select("posted_at")
                .gt("posted_at", cursor)
                .lt("posted_at", end_iso)
                .order("posted_at")
                .limit(1)
            ).data
            or []
        )
        if not after:
            break
        cursor = after[0]["posted_at"]
    return keys


def _mentions_by_code(db, codes: set[str]) -> dict[str, list[tuple[str, int]]]:
    """{종목코드: [(채널, 메시지ID), …]}. 키셋으로 훑는다.

    ⚠️ 종목 수가 적으면 `.in_()` 으로 서버에서 좁힌다. 목록이 길어지면 URL 이 커져
    **요청 자체가 안 나가므로**(PR #336 에서 밟았다) 상한을 두고, 넘으면 전부 받아서
    메모리에서 고른다. 실호출은 60종목(관심의 폭)·3~5종목(급부상·방송)이라 늘 좁은 쪽이다.

    ⚠️ **좁혀 읽을 때는 `(stock_code, id)` 복합 키셋으로 넘긴다(2026-12-20).** 예전엔 `order id` 였다.
    종목으로 좁힌 조회를 id 순으로 1,000건씩 끊으면 기본키 인덱스를 id 순으로 걸으며 그 종목 행을 1,000건 만날
    때까지 거르는 계획이 후보에 남는다(common/supabase_client.load_window_keyset 주석의 그 병 — 저쪽은 시각 필터,
    이쪽은 종목 필터다). 정렬을 필터와 같은 축으로 잡으면 기본키 인덱스가 이 정렬을 못 줘 그 계획이 빠진다.
    계획 자체는 못 본다(PostgREST 의 plan 미디어 타입이 꺼져 있다). 아래 실측이 근거다.

        2026-12-20 08:10 KST  일요일 아침 실행이 표 542,037행을 통째로 다시 쓴 직후, 급부상 유령 감시의 이 조회가
                              57014(statement timeout)로 죽었다(이슈 #872 의 '로그를 못 읽었습니다' 댓글)
        2026-12-20 18:5x KST  로컬에서 같은 조회가 57014 로 한 번 죽고 몇 초 뒤엔 통과했다
        같은 날 저녁, 같은 연결에서 두 조회를 번갈아 쟀다(행 집합은 세 벌 다 같다)
                                            order id                       order stock_code,id
          급부상 카드 10종목  11,748행       쪽 최악 5.42초 · 중앙 0.06초    쪽 최악 0.16초 · 중앙 0.05초   (23회씩)
          언급 상위 60종목   131,453행      쪽 최악 2.06초 · 전체 16~19초   쪽 최악 0.17초 · 전체 9.4초    (3회씩)

    다음 쪽은 `stock_code >= 마지막코드 AND (stock_code > 마지막코드 OR id > 마지막id)` 다. 첫 조건이 인덱스
    시작점이고 괄호가 같은 종목의 앞 행을 뺀다. 종목코드와 uuid 는 쉼표 · 괄호가 없어 `or=` 에 그대로 들어간다.
    받은 행은 종목별 목록에 담고 부르는 쪽이 집합으로 세므로, 행이 오는 순서가 바뀌어도 결과는 같다.

    ⚠️ 표 전체를 읽는 쪽(종목이 IN_LIST_MAX 를 넘을 때)은 `order id` 그대로다 — 거기선 기본키 걷기가 옳은 계획이다.
    """
    narrow = len(codes) <= IN_LIST_MAX
    out: dict[str, list[tuple[str, int]]] = {}
    last_code: str | None = None
    last_id: str | None = None
    while True:
        q = db.table("telegram_message_stocks").select("id,channel_handle,message_id,stock_code,method").limit(PAGE)
        if narrow:
            q = q.in_("stock_code", sorted(codes)).order("stock_code").order("id")
            if last_id is not None:
                q = q.gte("stock_code", last_code).or_(f"stock_code.gt.{last_code},id.gt.{last_id}")
        else:
            q = q.order("id")
            if last_id is not None:
                q = q.gt("id", last_id)
        page = execute_with_retry(q).data or []
        if not page:
            break
        for r in page:
            # 증권사 화자 행(config.HOUSE_METHOD 주석)은 그 증권사를 다룬 채널로 안 센다.
            if r["stock_code"] in codes and not is_house(r):
                out.setdefault(r["stock_code"], []).append(
                    (r["channel_handle"], r["message_id"])
                )
        last_code, last_id = page[-1]["stock_code"], page[-1]["id"]
        if len(page) < PAGE:
            break
    return out


def channel_breadth_map(db, codes: list[str], first_date: str, last_date: str) -> dict[str, int]:
    """`first_date`~`last_date`(양끝 포함, KST) 에 각 종목을 언급한 서로 다른 채널 수.

    ⚠️⚠️ **조인을 버렸다(2026-08-15).** 예전엔 종목마다 telegram_message_stocks 를
    telegram_messages 에 `!inner()` 로 조인하고 날짜로 걸렀는데, **언급이 가장 많은
    종목(000660)에서 첫 페이지부터 `57014`(statement timeout)로 죽었다.** 페이징을
    OFFSET 에서 키셋으로 바꿔도 그대로였다 — 깊이가 아니라 조인 자체가 비쌌다.
    복합 FK(migration_013)에 인덱스가 붙어 있지 않아, 종목 하나를 거를 때마다 메시지
    표를 훑는 모양이 된다.

    지금은 조인 없이 **두 번만 읽고 메모리에서 맞춘다**:
      ① 창 안 메시지 키 집합(좁은 축·키셋)   ② 종목별 언급 목록(표 전체·키셋)
    종목 수와 무관하게 왕복이 일정해서, 60종목을 세도 60번 조인하던 옛 방식보다 싸다.
    실측(2026-08-15, 60종목·창 3일): 조인 방식은 000660 에서 죽고, 이 방식은 완주한다.

    ⚠️ 결과 규칙은 그대로다 — 창 안에서 **서로 다른 채널**을 센다(일별 channel_count 의
    합도 최대치도 아니다. 위 모듈 docstring 의 SK하이닉스 실측 참고).
    """
    wanted = set(codes)
    if not wanted:
        return {}
    in_window = _window_message_keys(db, first_date, last_date)
    mentions = _mentions_by_code(db, wanted)
    return {
        c: len({h for h, mid in mentions.get(c, []) if (h, mid) in in_window})
        for c in codes
    }


def channel_breadth(db, code: str, first_date: str, last_date: str) -> int:
    """한 종목만. 여러 종목이면 channel_breadth_map 을 쓸 것(읽기를 한 번만 한다)."""
    return channel_breadth_map(db, [code], first_date, last_date).get(code, 0)


def _next_day(iso: str) -> str:
    from datetime import date, timedelta

    return (date.fromisoformat(iso) + timedelta(days=1)).isoformat()
