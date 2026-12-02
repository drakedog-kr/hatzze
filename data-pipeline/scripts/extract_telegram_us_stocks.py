"""텔레그램 메시지 본문에서 **미국 종목**을 추출해 telegram_message_us_stocks 에 저장한다.

국내 짝은 `extract_telegram_stocks.py`. 수집은 공유한다 — 같은 채널 317개, 같은 메시지다.
갈리는 건 사전뿐이라 **매칭 기계는 그쪽 것을 그대로 import 해서 쓴다.**

## 직접 짜지 말 것 (실제로 당했다)

경계 검사를 새로 짜면서 **왼쪽 경계를 빠뜨렸더니** "소**비자**"가 Visa 언급 1,191건으로,
"**애플**리케이션"이 애플로 잡혔다. `boundary_ok` 가 앞 글자(한글/영숫자/한자)를 보는
이유가 정확히 그것이다. URL 마스킹·긴이름 우선·대소문자 규칙도 같은 이유로 재사용한다.

## 국내와 다르게 하는 것 넷

1. **사전이 DB 가 아니라 config 에서 온다.** 국내는 KRX API 가 종목명을 주지만
   미국은 한글 표기를 주는 원천이 없다. `config/us_stock_extraction.py` 가 원본이고,
   이 스크립트가 실행 첫머리에 `us_stocks` 표로 밀어 넣는다(프론트가 읽어야 해서).

2. **모든 표기를 '오탐 위험군'으로 본다.** 국내는 AMBIGUOUS_NAMES 만 뒤 경계를 보지만,
   외래어 표기는 어느 것이든 더 긴 낱말의 앞부분이 될 수 있어 전부 양쪽을 검사한다.
   (메타↔메타버스, 애플↔애플리케이션, 코닝↔코닝사 …)

3. **뒤 문맥으로 가르는 자리가 있다**(NEGATIVE_CONTEXT). 이름은 멀쩡한데 같은 문자열이
   제품명·기술명으로도 쓰이는 것들이다: RTX+숫자=GPU · ARM+아키텍처 · 구글+플레이 · 레딧+관심도=게시판.
   국내의 '동음이의'(결 ③)와 같은 부류라 이름을 죽이지 않고 자리를 본다.

4. **리서치를 내는 은행은 '주식으로 다뤄진' 자리만 종목 언급으로 센다**(RESEARCH_HOUSES ·
   treated_as_stock). 골드만삭스·JP모건·모건스탠리·뱅크오브아메리카·씨티그룹은 거의 늘 전망을
   **말하는 쪽**으로 나온다. 국내의 publisher_context 와 같은 문제인데, 치우침이 훨씬 커서 빼는
   쪽이 아니라 인정하는 쪽으로 가른다. 말하는 자리만 있는 글은 행을 지우지 않고
   `method="house"` 로 남긴다 — 그 글도 '미장 글'이긴 해서다(근거는 config 주석).

국내에만 있는 나머지 규칙(compound_key·modifier_context·우선주)은 안 쓴다.
전부 한국 상장사 이름의 생김새에서 나온 규칙이라 미국 종목엔 걸릴 자리가 없다.
한 글자 이름 규칙(notation_context · 국내 `원`)도 안 쓴다. 이쪽 한 글자 표기는 `델` 하나이고 홀로 서는 낱말이 아니라서
위 2번의 양쪽 경계로 갈린다(근거는 config/stock_extraction.py 결 ⑨ 의 '미장 짝').

실행:
    cd data-pipeline && source .venv/bin/activate
    python scripts/extract_telegram_us_stocks.py --dry-run   # 측정만, DB 안 씀
    python scripts/extract_telegram_us_stocks.py             # 저장
"""

from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from common.quoted_move import own_move_after  # noqa: E402
from common.supabase_client import execute_with_retry, get_client  # noqa: E402
from config.us_stock_extraction import (  # noqa: E402
    HOUSE_METHOD,
    NAME_EXCLUDE,
    COMPANY_ONLY,
    NEGATIVE_BEFORE,
    NEGATIVE_CONTEXT,
    RESEARCH_HOUSES,
    US_NAMES,
    primary_names,
    sanity_check,
)

# 매칭 기계는 국내 스크립트 것을 그대로 쓴다(위 docstring 참고). 표 갈아 끼우기(replace_rows)도 같다.
from extract_telegram_stocks import (  # noqa: E402
    MASK_CHAR,
    URL_RE,
    boundary_ok,
    build_pattern,
    replace_rows,
)

NEG_RE = {name: re.compile(pat) for name, pat in NEGATIVE_CONTEXT.items()}
NEG_BEFORE_RE = {name: re.compile(pat) for name, pat in NEGATIVE_BEFORE.items()}
COMPANY_RE = {name: (re.compile(after), re.compile(nearby)) for name, (after, nearby) in COMPANY_ONLY.items()}


def company_context(text: str, end: int, key: str) -> bool:
    """COMPANY_ONLY 표기 한 자리가 회사로 다뤄졌나 — 바로 뒤 '(티커)' · 제 등락 표기 · 같은 글의 회사 문맥 낱말."""
    after, nearby = COMPANY_RE[key]
    return bool(after.match(text, end) or own_move_after(text, end) or nearby.search(text))


def treated_as_stock(text: str, end: int, ticker: str) -> bool:
    """은행(RESEARCH_HOUSES) 이름 한 자리가 그 회사를 **주식·회사로** 다룬 자리인가.

    셋 중 하나면 인정한다(config.RESEARCH_HOUSES 주석의 실측):
      이름 바로 뒤에 제 등락 표기  `JP모건(-1.71%)` · `골드만삭스 9% 급등`
      이름 뒤에 `주가`             `뱅크오브아메리카 주가 급락 과도` · `골드만삭스의 주가는`
      뉴스 목록 머리 `(티커) —`    `• 골드만삭스 (GS) — ETF 운용사 NEOS 를 인수하기로 합의`
    나머지 자리(`골드만삭스는 … 전망`, `JP모건) 한미반도체;`, `주관사는 모건스탠리`)는 은행이
    말하는 쪽이거나 거래의 역할이라 그 은행 주식 언급이 아니다.
    """
    if own_move_after(text, end):
        return True
    head = text[end : end + 24]
    return bool(
        re.match(r"\s*\(\s*" + re.escape(ticker) + r"\s*\)\s*[—–-]", head)
        or re.match(r"\s*(?:\([^()\n]{0,12}\)\s*)?(?:의\s*)?주가(?!지수)", head)
    )


def build_dictionary() -> dict[str, str]:
    """매칭 표기 → 티커. NAME_EXCLUDE 는 애초에 넣지 않는다."""
    return {name: tk for name, tk in US_NAMES.items() if name not in NAME_EXCLUDE}


def extract(
    text: str, pattern, match_to_ticker: dict[str, str], caseless: dict[str, str],
    house: dict[str, str] | None = None,
) -> dict[str, str]:
    """티커 → 본문에 적혀 있던 표기. 한 메시지에서 같은 종목은 한 번만 센다.

    house 를 주면 **말하는 자리로만** 나온 은행(RESEARCH_HOUSES)을 거기 적는다(티커 → 첫 표기).
    같은 글에 그 은행이 주식으로 다뤄진 자리도 있으면 돌려주는 쪽에만 있다. 저장(main)은 이걸
    method="house" 행으로 남기고, 회사 이름을 티커로 잇는 쪽(extract_telegram_events)은 이것도
    이름으로 받는다. 안 주면 예전처럼 종목 언급만 돌려준다.
    """
    # URL 을 같은 길이로 마스킹한다. 길이를 유지해야 경계 판정이 안 흔들린다.
    text = URL_RE.sub(lambda m: MASK_CHAR * len(m.group(0)), text)

    found: dict[str, str] = {}
    for m in pattern.finditer(text):
        matched = m.group(0)
        # 대소문자를 무시해 잡힌 표기는 사전 키로 되돌린다(build_pattern 의 역인덱스).
        key = matched if matched in match_to_ticker else caseless.get(matched.lower())
        if key is None:
            continue
        # 대소문자를 푼 표기가 통째로 소문자면 산문일 가능성이 높다(국내 쪽과 같은 방어).
        if matched != key and matched.islower():
            continue
        # 외래어 표기는 전부 오탐 위험군으로 본다 → is_ambiguous=True 로 양쪽 경계 검사.
        if not boundary_ok(text, m.start(), m.end(), True):
            continue
        # 제품명·기술명으로도 쓰이는 자리는 뒤 문맥으로 가른다.
        neg = NEG_RE.get(key)
        if neg and neg.match(text, m.end()):
            continue
        before = NEG_BEFORE_RE.get(key)
        if before and before.search(text, max(0, m.start() - 24), m.start()):
            continue
        if key in COMPANY_RE and not company_context(text, m.end(), key):
            continue
        ticker = match_to_ticker[key]
        # 리서치를 내는 은행은 주식으로 다뤄진 자리만 센다. 한 글에 발행처 자리와 주가 자리가
        # 같이 나오는 일이 흔해(`… 골드만삭스는 전망 … 골드만삭스(-3.96%)`) 자리마다 따로 본다.
        if ticker in RESEARCH_HOUSES and not treated_as_stock(text, m.end(), ticker):
            if house is not None:
                house.setdefault(ticker, matched)
            continue
        found.setdefault(ticker, matched)
    if house is not None:
        for ticker in found:
            house.pop(ticker, None)
    return found


# SEC 가 공개하는 티커↔정식 영문명 목록. 키·토큰이 필요 없고 하루 한 번도 안 바뀐다.
# ⚠️ User-Agent 에 연락처가 없으면 403 이다(SEC 접근 정책).
SEC_TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
SEC_UA = "hatzze market research hatzze@proton.me"

# SEC 목록은 클래스까지 적는다(BRK-A/BRK-B). 우리 사전은 클래스 없는 티커를 쓰므로
# 그대로는 안 잡힌다 — 야후도 같은 사정이라 lib/yahoo-history.ts 에 이미 별칭이 있다.
# ⚠️ 이 칸이 비면 **매일 SEC 를 한 번씩 헛되이 부른다**(채울 게 남았다고 보므로).
SEC_TICKER_ALIAS = {"BRK": "BRK-B"}


def fetch_sec_names(tickers: set[str]) -> dict[str, str]:
    """티커 → 정식 영문명. 실패하면 빈 사전 — **이 스크립트의 본업을 막지 않는다.**

    실측으로 우리 사전 178종목이 전부 잡힌다(BRK 는 SEC_TICKER_ALIAS 를 거친다).
    """
    try:
        req = Request(SEC_TICKERS_URL, headers={"User-Agent": SEC_UA})
        with urlopen(req, timeout=30) as resp:
            raw = json.load(resp)
    except Exception as exc:  # 네트워크·형식 무엇이든
        print(f"[경고] SEC 영문명을 못 받았습니다({exc}). 이번 실행은 건너뜁니다.")
        return {}
    # SEC 표기 → 우리 티커. 별칭을 뒤집어 둬야 BRK-B 를 받아 BRK 자리에 넣는다.
    want = {SEC_TICKER_ALIAS.get(t, t): t for t in tickers}
    out: dict[str, str] = {}
    for row in raw.values():
        tk = str(row.get("ticker", "")).upper()
        ours = want.get(tk)
        if ours and ours not in out:
            out[ours] = str(row.get("title", "")).strip()
    return out


def sync_master(db, dry_run: bool) -> None:
    """config 의 사전을 us_stocks 표로 밀어 넣는다.

    프론트가 파이썬 사전을 못 읽어서 필요하다. 파이썬·TS 로 같은 목록을 두 벌 두면
    반드시 어긋나므로 표를 하나 두고 양쪽이 그걸 본다.

    ## 영문명(name_en)은 **비어 있는 것만** 받아 오되, 저장은 늘 병합해서 한다

    MDD 검색이 이 값을 쓴다 — "tesla" 를 쳐도 테슬라가 나와야 한다(원래 이름이 영어인데
    한글 표기만 들고 있었다). 회사 이름은 거의 안 바뀌므로 매일 SEC 를 부를 이유가 없다.
    빈 칸이 하나라도 있을 때만 한 번 받는다 — 사전에 종목을 더하면 그날 저절로 메워지고,
    평소에는 왕복이 0 이다.

    ⚠️⚠️ **upsert 는 안 실은 열을 null 로 덮는다.** 처음엔 "준 열만 갱신한다"고 여기고
    새로 받은 것만 실었는데, 그러면 나머지 177종목의 이름이 그 자리에서 지워진다
    (실측: 채운 다음 실행에서 다시 177개를 채우고 있었다). 이 저장소가 details 열에서
    이미 배운 것과 같다 — **통째로 대입하지 말고 병합할 것.**
    그래서 저장 직전에 기존 값을 읽어 합친다. SEC 가 죽은 날에도 이름이 안 사라진다.
    (정확히는 **다른 행에 실린** 열이 덮인다 — postgrest-py 가 행 키의 합집합을 열 목록으로 보낸다.
    어느 행에도 안 실은 열은 그대로 둔다. 기존 값을 못 읽은 날은 그 길로 간다.)
    """
    names = primary_names()
    rows = [{"ticker": tk, "name_ko": name} for tk, name in names.items()]

    try:
        stored = execute_with_retry(db.table("us_stocks").select("ticker,name_en")).data or []
    except Exception as exc:
        print(f"[경고] us_stocks 를 못 읽었습니다({exc}). 영문명은 이번에 건드리지 않습니다.")
        stored = None

    # 못 읽은 날은 기존 값을 몰라 병합할 수 없다 — name_en 을 **어느 행에도** 싣지 않는다. 그래야
    # upsert 가 그 열을 안 건드린다(postgrest-py 는 행 키의 합집합을 열 목록으로 보낸다). 예전엔 이날
    # 전 종목을 빈 칸으로 보고 SEC 를 불렀고, SEC 까지 실패하면 null 을 실어 저장된 이름을 다 지웠다.
    # SEC 도 안 부른다. 빈 칸은 다음 실행이 메운다.
    if stored is not None:
        stored_en = {r["ticker"]: r["name_en"] for r in stored if r.get("name_en")}
        need = {tk for tk in names if tk not in stored_en}
        fetched = fetch_sec_names(need) if need else {}
        if need:
            missing = need - set(fetched)
            print(f"[SEC] 영문명 {len(fetched)}/{len(need)}종목 받음"
                  f"{'' if not missing else ' · 못 찾은 것: ' + ', '.join(sorted(missing))}")

        # 받은 것 + 이미 있던 것. 둘 다 없으면 null 을 그대로 실어 열을 비워 둔다.
        for r in rows:
            r["name_en"] = fetched.get(r["ticker"]) or stored_en.get(r["ticker"])

    if dry_run:
        print(f"[dry-run] us_stocks {len(rows)}종목 (upsert 안 함)")
        return
    for i in range(0, len(rows), 500):
        db.table("us_stocks").upsert(rows[i : i + 500], on_conflict="ticker").execute()
    print(f"[Supabase] us_stocks {len(rows)}종목 upsert 완료")


def load_messages(db) -> list[dict]:
    """본문이 있는 메시지 전량. 정렬 키는 유일해야 한다(id).

    국내 쪽과 같은 이유다 — 정렬이 없거나 유일하지 않으면 페이지 경계에서 행이
    조용히 빠지고, 빠진 메시지는 추출 자체가 안 된다.

    ## OFFSET 이 아니라 **키셋**으로 넘긴다 (2026-08-11)

    **이 함수가 실제로 죽었다.** 첫 정기 실행(run 31447589332)에서
    `canceling statement due to statement timeout (57014)` 로 터졌고, 그 바람에
    미장 데이터가 하루 통째로 비었다(08-11 미국 언급 0건).

    `.range(start, start+999)` 는 뒤 페이지로 갈수록 앞의 행을 전부 걸러 낸 뒤
    건너뛴다. `text IS NOT NULL` 필터 때문에 인덱스만으로 건너뛸 수도 없다.
    표가 139,849행이 되자 뒤 페이지가 8초를 넘겼다.

    ⭐ 같은 실행에서 **필터 없는** `load_all` 은 같은 139,849행을 무사히 읽었다
    (calculate_us_stock_daily 는 살았다). 필터의 유무가 갈랐다.

    키셋은 `id > 마지막id` 라 매 페이지가 인덱스 탐색 한 번이다(O(log n)).
    """
    msgs: list[dict] = []
    last_id = ""
    while True:
        q = (
            db.table("telegram_messages")
            .select("id,channel_handle,message_id,text")
            .not_.is_("text", "null")
            .order("id")
            .limit(1000)
        )
        if last_id:
            q = q.gt("id", last_id)
        # 연결이 끊기면 같은 페이지를 다시 받는다. 국내 짝이 2026-10-08 저녁 이 루프에서
        # `ConnectionTerminated` 로 죽었다(extract_telegram_stocks.load_messages 주석).
        page = execute_with_retry(q).data
        if not page:
            break
        msgs += page
        last_id = page[-1]["id"]
        if len(page) < 1000:
            break
    return msgs


def main() -> None:
    dry_run = "--dry-run" in sys.argv[1:]

    problems = sanity_check()
    if problems:
        print("[오류] 사전이 자기 규칙을 어겼습니다:")
        for p in problems:
            print(f"  · {p}")
        sys.exit(1)

    db = get_client()
    match_to_ticker = build_dictionary()
    pattern, caseless = build_pattern(list(match_to_ticker))
    display = primary_names()
    print(f"사전: 표기 {len(match_to_ticker)}종 · 티커 {len(set(match_to_ticker.values()))}개 "
          f"· 뒤문맥 규칙 {len(NEG_RE)}개")

    sync_master(db, dry_run)

    messages = load_messages(db)
    rows: list[dict] = []
    mention: Counter = Counter()
    house_rows = 0
    hit_msgs = 0
    samples: list[tuple[str, str]] = []

    for msg in messages:
        house: dict[str, str] = {}
        found = extract(msg["text"], pattern, match_to_ticker, caseless, house)
        # 은행이 말하는 자리로만 나온 글도 행은 남긴다(method="house"). 종목별로 세는 곳이 거른다.
        for ticker, match_text in house.items():
            house_rows += 1
            rows.append({
                "channel_handle": msg["channel_handle"],
                "message_id": msg["message_id"],
                "ticker": ticker,
                "match_text": match_text,
                "method": HOUSE_METHOD,
            })
        if not found:
            continue
        hit_msgs += 1
        for ticker, match_text in found.items():
            mention[ticker] += 1
            rows.append({
                "channel_handle": msg["channel_handle"],
                "message_id": msg["message_id"],
                "ticker": ticker,
                "match_text": match_text,
                "method": "dict",
            })
        if len(samples) < 12:
            names = ", ".join(f"{display.get(t, t)}({mt})" for t, mt in found.items())
            samples.append((names, msg["text"].replace("\n", " ")[:60]))

    print(f"\n메시지 {len(messages):,}건 중 {hit_msgs:,}건에서 미국 종목 발견 "
          f"({hit_msgs/max(1,len(messages))*100:.1f}%) · 총 언급 {len(rows) - house_rows:,}건"
          f" · 은행 화자 행(method={HOUSE_METHOD}) {house_rows:,}건")
    print(f"등장한 티커 {len(mention)} / {len(set(match_to_ticker.values()))}개\n")
    print("=== 최다 언급 TOP 15 ===")
    for ticker, cnt in mention.most_common(15):
        print(f"  {cnt:>5}회  {display.get(ticker, ticker)} ({ticker})")
    print("\n=== 샘플 (매칭 눈으로 확인) ===")
    for names, snippet in samples:
        print(f"  [{names}]  | {snippet}")

    if dry_run:
        print("\n--dry-run: DB에 저장하지 않았습니다.")
        return

    # 예외 없이 0건으로 끝나는 고장을 막는다(사전이 깨지거나 조회가 빈 경우).
    # 아래 갈아 끼우기는 이번에 없는 행을 지우므로, 이 가드가 없으면 **표를 비우고 아무것도 안 넣는다.**
    # 문턱을 비율이 아니라 0 으로 둔 이유는 fetch_telegram 과 같다 — 12만 건에서
    # 미국 언급이 0이면 그건 시장 상황이 아니라 고장이다.
    if not rows:
        print("[오류] 미국 종목 언급이 0건입니다. 기존 데이터를 지우지 않고 멈춥니다.")
        sys.exit(1)

    # 재실행 = 전량 갈아 끼우기. 사전을 고치면 과거분까지 소급 반영된다(국내와 같다).
    # 도중에 죽어도 표가 반쯤 비지 않게 국내 쪽 replace_rows 로 한다(그 docstring 참고).
    replace_rows(db, "telegram_message_us_stocks", rows, "channel_handle,message_id,ticker")
    print(f"\n[Supabase] telegram_message_us_stocks {len(rows):,}건 저장 완료")


if __name__ == "__main__":
    main()
