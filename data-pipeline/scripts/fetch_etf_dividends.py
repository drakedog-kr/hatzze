"""ETF 분배금을 `etf_dividend` 에 upsert — 미국은 stockanalysis, 국내는 예탁결제원 SEIBro 분배금지급현황. 둘 다 매일.

  미국 분배금  stockanalysis `/etf/{티커}/dividend/`(config/etf_dividends.py 의 목록). 못 받으면 설정의 `pays`
  국내 분배금  SEIBro ETF > 권리행사정보 > 분배금지급현황(BIP_CNTS06030V) — 전 운용사, 건마다 기준일·실지급일·주당분배금
  국내 시세    KRX Open API `etp/etf_bydd_trd` — 최신 가용 거래일 하루치(1,171종목)에서 코드로 찾는다
  미국 시세    핀허브 `quote`
  환율         ECB 참조환율(common/fx.py) · 안 오면 FRED
  ⚠️ 시세(국내·미국)·환율을 못 받은 날은 표에 있던 바로 전 값을 물려받는다(common/carry_quote.py) — None 으로 쓰면
     어제 값까지 지워진다. 국내는 그날 시세 목록으로 상장폐지를 못 거르므로 어제 표에 종가가 있던 ETF 만 싣는다.
  ⚠️ 국내 시세 날짜는 뒤로 가지 않는다 — KRX 를 못 받은 날에서 최신 거래일 찾기를 멈추고(krx_latest), 받은 거래일이
     표의 시세 날짜보다 앞서면 그날 시세를 안 쓴다(table_price_day_ahead). 둘 다 못 받은 날과 같은 길로 간다.

'1년에 얼마'는 미국·국내 다 같다 — **지난 365일 안에 지급된 건의 합.** 지급 달은 그 건들의 달이라 달력에 든다.
상장 1년이 안 된 ETF 만 남은 차례를 채워 1년치로 어림한다(`estimated`, 남은 차례는 payments 에 `est` 로) — 판정과 셈은
common/young_etf.py. 국내 판정에 1년 전 거래일의 KRX ETF 목록을 한 번 더 받는다(못 받은 날은 어제 표의 `estimated` 를 잇는다).

## 국내 과표 — 운용사 공시(지금은 TIGER 만)

국내 ETF 분배금은 전액이 과세되지 않는다. 운용사가 지급 건마다 '과표'(과세되는 1주당 금액)를 공시한다 — TIGER 200 커버드콜
88원 중 5원, 배당커버드콜액티브 413원 중 6원, 미국배당다우존스 30원 중 30원(2026-09-17 실측 118건: 국내 커버드콜 0~9%,
국내 주식형 0~100% 들쭉날쭉, 해외·채권형 대부분 100% 인데 예외 있음). SEIBro 는 과표기준가만 주고 과표는 안 준다
(기준가 차이로 계산하면 공시값과 안 맞았다 — 미국배당다우존스 8월 계산 0원, 공시 30원). 그래서 TIGER '전체 분배 내역'
(`distribution/overall/list.ajax`, 열다섯 달 47회)의 '과표기준' 열을 받아 SEIBro 지급 건에 (코드, 기준일)로 붙인다.
payments[].taxable · taxable_dps. 못 붙인 운용사는 taxable_dps 가 null — 화면이 전액 과세로 센다.
⚠️ TIGER 사이트는 GitHub 러너(미국 IP)에서 안 열린다 — 못 받은 지급 건은 저장된 과표를 이어 쓴다(stored_taxable).
다른 운용사 사이트(KODEX·RISE·ACE·PLUS·SOL)는 아직 안 찔러 봤다.

## 국내 분배금지급현황(SEIBro)

WebSquare 화면이라 서비스 호출 하나로 온다 — `callServletService.jsp` 에 XML 을 POST 하면 XML 로 답한다(로그인·세션
없음). 조회 기간은 **기준일** 기준이고 한 번에 30건이 상한이라(END_PAGE 를 올려도 30) START_PAGE 를 30씩 올려 쪽을
넘긴다. 한 달치 카운트(`…PlistCnt`)를 먼저 받아 그 수만큼 채웠는지 맞춘다. 2026-09-16 실측: 열여섯 달 4,161건 · 161회
요청 · 90초 · 쪽마다 겹침·빠짐 없음. 한 달 143~563건, 지난 1년 지급이 있는 ETF 975개(TIGER 215 · KODEX 195 · RISE 131 ·
ACE 104 · PLUS 76 · SOL 70 · KIWOOM 63 · HANARO 34 …).
- `RGT_RSN_DTAIL_NM` 이 '청산분배'인 건은 뺀다 — 상장폐지 때 순자산을 돌려주는 것이라(마이티 특수채 107,478원) 배당이 아니다.
- 단축코드는 ISIN 의 4~9번째 글자다(KR7069500007 → 069500, KR70094M0005 → 0094M0). KRX 시세의 ISU_CD 와 같은 값.
- 기준일에 이미 실리므로(지급일 전) 다음 지급 건도 온다 — trailing() 이 nxt 로 돌려준다.
- 2026-09-16 에 TIGER 사이트 '전체 분배 내역'과 네 달(2025-12·2026-04·07·08)을 맞대어 지급일·금액이 전부 같았다. 다른 건
  상장폐지된 ETF 한 건뿐(TIGER 사이트는 지운다, SEIBro 는 남긴다 — 시세 목록에 없어 어차피 빠진다).
⚠️ 2026-09-13~16 은 미래에셋 TIGER 사이트만 받았다(운용사 열 곳 페이지가 JS·502 라 못 넣는다고 적었던 것은 SEIBro 를 안 찔러
   본 탓이다). 공개 화면의 공시 사실(분배금·지급일)을 옮기는 것이고 출처(한국예탁결제원)는 투자 유의사항 '데이터 출처'에 적혀 있다.

## 세이브로를 못 받은 날

미국 ETF 를 저장한 뒤 **실패로 끝낸다**(fail_without_kr). 국내 행은 표에 있던 그대로 남는다 — 분배금도 종가도 안 움직인다.
한 번 실패로는 알림이 안 열린다. 표의 국내 값이 이틀을 넘게 낡았을 때 열린다(common/step_health.py).
⚠️ 예전엔 '건너뜁니다' 한 줄만 찍고 성공으로 끝냈다. 2026-12-15 저녁부터 세이브로가 러너에 자료를 안 줬는데 다섯 번이 모두
   성공으로 적혔다. 12-16 · 12-17 에 지급된 102건이 지난 1년 합에 안 들어가 98종목의 1년 분배금이 낡았고, 처음 지급한
   아홉 종목이 표에 없었다. 이틀 뒤 다른 이슈를 보다가 알았다.
이틀인 까닭: 2026-09-16 ~ 12-17 에 결과가 남은 164번 중 못 받은 것은 아홉 번이다. 네 번은 다음 실행이나 그다음 실행에서
받았고(받은 날 사이가 가장 벌어진 것이 이틀), 나머지 다섯이 위 건이다. 기준일에서 지급일까지는 중앙 4일 · 길어야 7일이라,
기준일이 몰리는 15일 · 말일이 그 사이에 끼면 지급일이 지나도록 달력에 안 뜨는 건이 생긴다.

실행:
    cd data-pipeline && source .venv/bin/activate
    python scripts/fetch_etf_dividends.py --dry-run [--dump rows.json]
    python scripts/fetch_etf_dividends.py
"""

from __future__ import annotations

import html
import http.client
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from common.carry_quote import carry_close, fx_or_last, load_last_quotes  # noqa: E402
from common.config import FINNHUB_API_KEY  # noqa: E402
from common.fx import usdkrw  # noqa: E402
from common.krx_client import krx_get  # noqa: E402
from common.seibro import describe, is_service_reply, snippet  # noqa: E402
from common.step_health import STALE_AFTER_DAYS, mark_overdue  # noqa: E402
from common.stockanalysis import PageChanged, dividend_page, trailing  # noqa: E402
from common.supabase_client import execute_with_retry, get_client, load_all  # noqa: E402
from common.timeutil import today_kst  # noqa: E402
from common.young_etf import CADENCE, MIN_LISTED_YEAR_AGO, PER_YEAR, YEAR_DAYS, estimate, listed_within_year, per_year_from_gaps  # noqa: E402
from config.etf_dividends import US_ETFS  # noqa: E402

TABLE = "etf_dividend"
KRX_URL = "http://data-dbg.krx.co.kr/svc/apis/etp/etf_bydd_trd"
TIGER_LIST = "https://investments.miraeasset.com/tigeretf/ko/distribution/overall/list.ajax"
TIGER_SRC = "https://investments.miraeasset.com/tigeretf/ko/distribution/overall/list.do"
TIGER_UA = {"User-Agent": "hatzze/1.0 (+https://hatzze.fun; contact: support@hatzze.fun)", "Referer": TIGER_SRC, "X-Requested-With": "XMLHttpRequest"}
TIGER_PAGE = 20
TIGER_PAUSE_SEC = 0.7
SEIBRO_URL = "https://seibro.or.kr/websquare/engine/proworks/callServletService.jsp"
SEIBRO_SRC = "https://seibro.or.kr/websquare/control.jsp?w2xPath=/IPORTAL/user/etf/BIP_CNTS06030V.xml&menuNo=179"
SEIBRO_HEADERS = {
    "User-Agent": "hatzze/1.0 (+https://hatzze.fun; contact: support@hatzze.fun)",
    "Referer": SEIBRO_SRC,
    "Content-Type": "application/xml; charset=UTF-8",
}
SEIBRO_TASK = "ksd.safe.bip.cnts.etf.process.EtfExerInfoPTask"
# 한 번에 주는 상한(END_PAGE 를 올려도 30). 쪽 사이 간격은 stockanalysis 와 같다.
SEIBRO_PAGE = 30
SEIBRO_PAUSE_SEC = 0.3
# 몇 달치를 받나. '지난 365일에 지급된 건'을 기준일 달로 거르므로 13달이면 되지만, 기준일과 지급일이
# 달을 넘기는 건(12/29 기준 → 1/3 지급)이 있어 두 달 여유를 둔다.
SEIBRO_MONTHS = 15
# 지난달까지의 한 달치가 이보다 적으면 서비스가 바뀐 것이다(실측 최소 143건 · 2025-08). 그때는 국내를 통째로 건너뛴다.
# 이달은 뺀다 — 기준일이 지나야 실리므로 월초엔 몇 건이 정상이다.
SEIBRO_MIN_ROWS_PER_MONTH = 50
# 배당이 아닌 구분. 청산분배는 상장폐지 때 순자산을 돌려주는 것.
SEIBRO_SKIP_KINDS = {"청산분배"}
QUOTE = "https://finnhub.io/api/v1/quote?symbol={t}&token={k}"
ET = ZoneInfo("America/New_York")
MAX_LOOKBACK_DAYS = 10
# 이 수보다 적게 모였으면 표에서 남는 행을 안 지운다(원천이 반쯤 죽은 날 표를 비우지 않게). 국내 실측 975(2026-09-16).
MIN_ROWS_TO_PRUNE = 600


def krx_latest(start: date | None = None) -> tuple[str, dict[str, dict]] | None:
    """start(기본 오늘) 이전 가장 가까운 거래일의 ETF 전 종목. (거래일, 코드→행). 못 정하면 None.

    ⚠️ **못 받은 날에서 멈춘다.** 재시도가 다 실패했거나 200 이 아닌 날은 거래일이었는지 알 수 없다. 휴장일처럼 건너뛰고
       더 앞 날짜로 가면 며칠 전 거래일이 '최신'이 된다 — 2026-12-11 아침 KRX 가 12-10 · 12-09 · 12-08 에 타임아웃을 내고
       12-07 만 줘서, 국내 968행의 종가가 12-09 치에서 12-07 치로 되돌아갔다. 못 받은 날 하나에 4분쯤 걸려(krx_get 재시도)
       열흘을 다 걸으면 스텝 제한 30분도 넘는다. None 을 주면 호출부가 표에 있던 값을 잇는다(main · kr_young).
    """
    day = start or today_kst()
    for _ in range(MAX_LOOKBACK_DAYS):
        bas_dd = day.strftime("%Y%m%d")
        res = krx_get(KRX_URL, bas_dd)
        if res is None or res.status_code != 200:
            why = "응답 없음" if res is None else f"HTTP {res.status_code}"
            print(f"[ETF] KRX {bas_dd} 를 못 받았습니다({why}) — 휴장일인지 알 수 없어 더 앞 날짜로 가지 않습니다")
            return None
        items = res.json().get("OutBlock_1") or []
        # 휴장일에도 행이 온다 — 거래대금 합으로 가른다(fetch_seohak_etf.py).
        if items and sum(float(x.get("ACC_TRDVAL") or 0) for x in items) > 0:
            return f"{bas_dd[:4]}-{bas_dd[4:6]}-{bas_dd[6:]}", {x["ISU_CD"]: x for x in items}
        day -= timedelta(days=1)
    return None


def table_price_day_ahead(latest: tuple[str, dict[str, dict]] | None, last: dict[str, dict]) -> str | None:
    """표의 국내 시세 날짜가 KRX 가 방금 준 거래일보다 늦으면 그 날짜. 아니면 None.

    KRX 는 받아 둔 거래일을 비워 줄 때가 있다(fetch_etf_flows.py 머리말 · 2026-10-12). 그런 날 krx_latest 는 하루 앞
    거래일을 최신으로 주는데, 그대로 쓰면 표의 종가가 하루 뒤로 간다. 종목 마스터의 되돌림 검사와 같은 뜻이다
    (fetch_krx_stocks.py 의 regressed). `last` 에는 미국 ETF 도 있어서 KRX 목록에 있는 코드의 날짜만 본다.
    """
    if not latest:
        return None
    days = [str(q["price_date"]) for code in latest[1] if (q := last.get(code)) and q.get("price_date")]
    newest = max(days, default=None)
    return newest if newest and newest > latest[0] else None


def quote(ticker: str, key: str) -> tuple[float, str] | None:
    for attempt in (1, 2):
        try:
            with urllib.request.urlopen(QUOTE.format(t=ticker, k=key), timeout=15) as r:
                d = json.load(r)
            break
        except (OSError, http.client.HTTPException, json.JSONDecodeError):
            if attempt == 1:
                time.sleep(2)
                continue
            return None
    if not d.get("c") or not d.get("t"):
        return None
    return float(d["c"]), datetime.fromtimestamp(int(d["t"]), timezone.utc).astimezone(ET).strftime("%Y-%m-%d")


def seibro_call(action: str, start: int, frm: date, to: date) -> str | None:
    """분배금지급현황 서비스 한 번. 못 받으면 None 이고 이유를 로그에 적는다. 날짜는 기준일 범위(양끝 포함)."""
    body = (
        f'<reqParam action="{action}" task="{SEIBRO_TASK}">'
        f'<START_PAGE value="{start}"/><END_PAGE value="{start + SEIBRO_PAGE - 1}"/>'
        '<etf_sort_cd value=""/><etf_big_sort_cd value=""/><isin value=""/><mngco_custno value=""/><RGT_RSN_DTAIL_SORT_CD value=""/>'
        f'<fromRGT_STD_DT value="{frm:%Y%m%d}"/><toRGT_STD_DT value="{to:%Y%m%d}"/>'
        '<MENU_NO value="179"/><W2XPATH value="/IPORTAL/user/etf/BIP_CNTS06030V.xml"/></reqParam>'
    )
    for attempt in (1, 2, 3):
        try:
            with urllib.request.urlopen(urllib.request.Request(SEIBRO_URL, data=body.encode("utf-8"), headers=SEIBRO_HEADERS), timeout=40) as r:
                raw = r.read()
                text = raw.decode("utf-8", "ignore")
                if is_service_reply(text):
                    return text
                print(f"  ⚠️ SEIBro {frm:%Y-%m} 서비스 답이 아닌 것을 받았습니다 — {describe(r, raw)}")
                return None
        except (OSError, http.client.HTTPException) as exc:
            if attempt == 3:
                print(f"  ⚠️ SEIBro {frm:%Y-%m} 세 번 다 끊겼습니다 — {type(exc).__name__}: {str(exc)[:120]}")
                return None
            time.sleep(3)
    return None


def _ymd(v: str) -> str:
    return f"{v[:4]}-{v[4:6]}-{v[6:]}"


def seibro_month(year: int, month: int) -> list[dict] | None:
    """한 달치 지급 건(기준일 기준). [{code, name, record, pay, amount, kind, issuer}]. 못 받았거나 카운트만큼 못 채우면 None.

    응답은 <result> 마다 <ISIN value=""/> 꼴의 속성 한 줄씩이다. 열: ISIN · KOR_SECN_NM(종목명) · RGT_STD_DT(지급기준일) ·
    TH1_PAY_TERM_BEGIN_DT(실지급일) · ESTM_STDPRC(주당분배금, 원) · RGT_RSN_DTAIL_NM(배당구분) · REP_SECN_NM(운용사) ·
    ETF_SORT_NM(유형) · TAXSTD(과표기준가) · BUNBE(시가 대비 분배율).
    """
    frm = date(year, month, 1)
    to = date(year + (month == 12), month % 12 + 1, 1) - timedelta(days=1)
    count = seibro_call("exerInfoDtramtPayStatPlistCnt", 1, frm, to)
    if count is None:
        return None
    m = re.search(r'LIST_CNT value="(\d+)"', count)
    if m is None:
        print(f"  ⚠️ SEIBro {year}-{month:02d} 답에 건수 칸이 없습니다 — 앞부분 {snippet(count)!r}")
        return None
    total = int(m.group(1))
    out: list[dict] = []
    seen: set[tuple[str, str, str]] = set()
    start = 1
    while len(out) < total:
        page = seibro_call("exerInfoDtramtPayStatPlist", start, frm, to)
        if page is None:
            return None
        time.sleep(SEIBRO_PAUSE_SEC)
        results = re.findall(r"<result>(.*?)</result>", page, flags=re.S)
        if not results:
            break
        for r in results:
            d = {k: html.unescape(v) for k, v in re.findall(r'<([A-Z_0-9]+) value="([^"]*)"', r)}
            isin, rec, pay, amt = d.get("ISIN", ""), d.get("RGT_STD_DT", ""), d.get("TH1_PAY_TERM_BEGIN_DT", ""), d.get("ESTM_STDPRC", "")
            key = (isin, rec, d.get("RGT_RSN_DTAIL_NM", ""))
            if key in seen:
                continue
            seen.add(key)
            if len(isin) != 12 or len(rec) != 8 or len(pay) != 8 or not amt:
                continue
            try:
                date.fromisoformat(_ymd(rec)), date.fromisoformat(_ymd(pay))
                amount = float(amt)
            except ValueError:
                continue
            out.append({
                "code": isin[3:9], "name": d.get("KOR_SECN_NM", "").strip(), "record": _ymd(rec), "pay": _ymd(pay),
                "amount": amount, "kind": d.get("RGT_RSN_DTAIL_NM", ""), "issuer": d.get("REP_SECN_NM", ""),
            })
        start += SEIBRO_PAGE
        if start > total + SEIBRO_PAGE:
            break
    if len(seen) != total:
        print(f"  ⚠️ SEIBro {year}-{month:02d}: 카운트 {total}건인데 {len(seen)}건 — 쪽 넘김이 어긋났습니다")
        return None
    return out


def seibro_history(today: date) -> list[dict] | None:
    """최근 SEIBRO_MONTHS 달의 지급 건 전부(청산분배 제외). 한 달이라도 못 받거나 비정상으로 적으면 None — 반쪽 합은 틀린 값이다."""
    out: list[dict] = []
    y, m = today.year, today.month
    for i in range(SEIBRO_MONTHS):
        rows = seibro_month(y, m)
        if rows is None or (i > 0 and len(rows) < SEIBRO_MIN_ROWS_PER_MONTH):
            print(f"  ⚠️ SEIBro {y}-{m:02d}: {'못 받음' if rows is None else f'{len(rows)}건뿐'} — 국내 ETF 를 싣지 않습니다")
            return None
        out.extend(r for r in rows if r["kind"] not in SEIBRO_SKIP_KINDS)
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    return out


def tiger_taxable(today: date, months: int = SEIBRO_MONTHS) -> dict[tuple[str, str], float]:
    """TIGER 지급 건의 과표 — (코드, 기준일) → 과세되는 1주당 금액. 못 받은 달은 건너뛴다(그 달 건은 과표 없음 = 전액 과세)."""
    out: dict[tuple[str, str], float] = {}
    y, m = today.year, today.month
    for _ in range(months):
        idx = 1
        while True:
            q = urllib.parse.urlencode({"pageIndex": idx, "firstIndex": (idx - 1) * TIGER_PAGE, "listCnt": TIGER_PAGE, "selectYear": y, "selectMonth": m})
            page = None
            err = None
            for attempt in (1, 2, 3):
                try:
                    with urllib.request.urlopen(urllib.request.Request(f"{TIGER_LIST}?{q}", headers=TIGER_UA), timeout=40) as r:
                        page = r.read().decode("utf-8", "ignore")
                    break
                except (OSError, http.client.HTTPException) as exc:
                    err = exc
                    if attempt == 3:
                        break
                    time.sleep(3)
            time.sleep(TIGER_PAUSE_SEC)
            if page is None:
                # 이유를 남긴다 — 러너에서 막힌 것이 403(차단)인지 시간 초과인지에 따라 다음 처방(국내 리전 중계 등)이 갈린다.
                why = f"{type(err).__name__}: {str(err)[:80]}" if err else "?"
                print(f"  ⚠️ TIGER 과표 {y}-{m:02d} 못 받음({why}) — 그 달은 이전에 받은 과표를 쓰고, 없으면 전액 과세로 둡니다")
                break
            rows = re.findall(r"<tr[^>]*>(.*?)</tr>", page, flags=re.S)
            tot = re.search(r'data-tot-cnt="(\d+)"', page)
            for tr in rows:
                cells = [html.unescape(re.sub(r"<[^>]+>", "", c)).strip() for c in re.findall(r"<td[^>]*>(.*?)</td>", tr, flags=re.S)]
                code = re.search(r'<p class="code">\((.*?)\)</p>', tr, flags=re.S)
                if not code or len(cells) < 7:
                    continue
                try:
                    date.fromisoformat(cells[2])
                    out[(code.group(1).strip(), cells[2])] = float(cells[5].replace(",", "") or 0)
                except ValueError:
                    continue
            if not rows or tot is None or idx * TIGER_PAGE >= int(tot.group(1)):
                break
            idx += 1
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    return out


def stored_taxable(db) -> dict[tuple[str, str], float]:
    """이미 저장된 국내 ETF 지급 건의 과표 — (코드, 기준일) → 과세되는 1주당 금액. 못 읽으면 빈 dict.

    ⚠️ **TIGER 사이트는 GitHub 러너(미국 IP)에서 한 번도 안 열렸다.** 과표를 넣은 09-17 첫 CI 실행부터 09-26 까지
    매번 "TIGER 과표 0건"이었고(국내 IP 에선 200 · 827건), 이 스크립트가 그때마다 과표 칸을 빈 값으로 덮어써 로컬에서
    채운 값까지 지웠다. 그 사이 TIGER 212개가 전액 과세로 세어져 일부만 과세되는 73개의 세후가 중앙 13.8%·최대 18.2%
    낮게 나갔다(과세 0% 인 것 31개).
    한 지급 건의 과표는 공시된 뒤 바뀌지 않으므로 **이번에 못 받은 건은 저장된 값을 쓴다.** 새로 생긴 지급 건은
    다음에 국내 IP 에서 받을 때까지 과표 없이(전액 과세로) 남는다 — 모자라게 세는 쪽이지 없는 비과세를 만들지는 않는다.
    """
    try:
        rows = load_all(db, TABLE, "code,market,payments", order_by="code")
    except Exception as exc:  # noqa: BLE001
        print(f"[ETF] 저장된 과표를 못 읽었습니다 — 이번에 받은 것만 씁니다: {exc}")
        return {}
    out: dict[tuple[str, str], float] = {}
    for r in rows:
        if r.get("market") != "KR":
            continue
        for p in r.get("payments") or []:
            if p.get("taxable") is not None and p.get("record"):
                out[(r["code"], p["record"])] = float(p["taxable"])
    return out


def stored_estimated(db) -> set[str]:
    """어제 표에서 1년치로 어림했던 국내 ETF 코드. 1년 전 KRX 목록을 못 받은 날 그 판정을 잇는다. 못 읽으면 빈 set."""
    try:
        rows = execute_with_retry(db.table(TABLE).select("code").eq("market", "KR").eq("estimated", True)).data
    except Exception as exc:  # noqa: BLE001
        print(f"[ETF] 어제 어림한 국내 ETF 를 못 읽었습니다 — 오늘은 국내를 어림하지 않습니다: {exc}")
        return set()
    return {r["code"] for r in rows}


def kr_young(today: date, db) -> tuple[set[str] | None, set[str]]:
    """(1년 전 거래일에 상장돼 있던 국내 ETF 코드, 어제 어림한 코드). 앞의 것이 None 이면 목록을 못 받은 날이다.

    상장일은 KRX ETF 시세에 없다. 그래서 1년 전 거래일의 전 종목 목록을 받아, 지금 있는데 그때 없던 코드를 1년 안에 상장한
    ETF 로 본다(common/young_etf.py 머리말). 목록이 반쯤 온 날(MIN_LISTED_YEAR_AGO 미만)도 못 받은 날로 친다.
    """
    old = krx_latest(today - timedelta(days=YEAR_DAYS))
    listed = set(old[1]) if old and len(old[1]) >= MIN_LISTED_YEAR_AGO else None
    if listed is None:
        print("[ETF] 1년 전 KRX ETF 목록을 못 받았습니다 — 어제 어림한 국내 ETF 만 어림합니다")
        return None, stored_estimated(db)
    print(f"[ETF] 1년 전 KRX ETF 목록 {old[0]} · {len(listed)}종목")
    return listed, set()


def kr_last_received(db) -> date | None:
    """표에 있는 국내 행을 마지막으로 실은 날(computed_for). 국내 행이 없으면 None."""
    rows = execute_with_retry(db.table(TABLE).select("computed_for").eq("market", "KR").order("computed_for", desc=True).limit(1)).data
    return date.fromisoformat(str(rows[0]["computed_for"])[:10]) if rows else None


def fail_without_kr(db, today: date, why: str) -> None:
    """국내를 한 종목도 못 실은 실행을 실패로 끝낸다(머리말 '세이브로를 못 받은 날'). 미국을 저장한 뒤에 부른다.

    유예는 알림을 여는 쪽이 준다(common/step_health.judge — 마지막 성공이 이틀 넘게 전일 때만). 여기서는 표가 이미 그만큼
    낡았을 때만 표시를 남긴다. 마지막 성공 기록이 실제로 받은 날보다 늦을 수 있어서다(국내를 건너뛴 실행도 성공으로
    적히던 때의 기록).
    """
    last = kr_last_received(db)
    if last is None:
        raise RuntimeError(f"국내 ETF 분배금을 하나도 못 실었고({why}) 표에도 국내 행이 없다")
    days = (today - last).days
    if days > STALE_AFTER_DAYS:
        mark_overdue()
    raise RuntimeError(f"국내 ETF 분배금을 하나도 못 실었다({why}). 표의 국내 값은 {last} 에 받은 것이다({days}일 전)")


def cadence_of(n: int) -> str | None:
    """지난 1년 지급 건수 → 주기. 열한 번도 월(빠진 달 하나는 상장 첫해거나 지급일이 밀린 것)."""
    if n >= 11:
        return "월"
    if n in (3, 4):
        return "분기"
    if n == 2:
        return "반기"
    if n == 1:
        return "연"
    return None


def main() -> None:
    dry_run = "--dry-run" in sys.argv[1:]
    today = today_kst()
    rows: list[dict] = []

    latest = krx_latest()
    if latest is None:
        print("[ETF] KRX 시세를 못 받았습니다 — 국내 ETF 는 표에 있던 바로 전 종가를 물려받고, 그 종가가 없던 것은 뺍니다")
    kr_hist = seibro_history(today)
    # 이번에 받은 과표가 먼저고, 못 받은 지급 건은 저장된 값으로 채운다(stored_taxable 주석). 읽기만 하므로 --dry-run 에서도 부른다.
    db = get_client()
    last = load_last_quotes(db, TABLE, "code")
    ahead = table_price_day_ahead(latest, last)
    if ahead:
        print(f"[ETF] KRX 최신 거래일 {latest[0]} 이 표의 시세 날짜 {ahead} 보다 앞섭니다 — 그날 시세는 쓰지 않고 표에 있던 종가를 둡니다")
        latest = None
    fresh = tiger_taxable(today) if kr_hist is not None else {}
    kept = stored_taxable(db) if kr_hist is not None else {}
    taxable = {**kept, **fresh}
    print(f"[ETF] TIGER 과표 이번에 받은 것 {len(fresh)}건 · 저장된 값으로 채운 것 {len(taxable) - len(fresh)}건")
    kr_count = 0
    if kr_hist is not None:
        by_code: dict[str, list[dict]] = {}
        for r in kr_hist:
            by_code.setdefault(r["code"], []).append(r)
        listed_year_ago, kept_estimated = kr_young(today, db)
        no_price = 0
        for code, recs in by_code.items():
            paid, nxt = trailing(recs, today)
            if not paid:
                continue  # 지난 1년 지급이 없으면 지금은 분배가 없는 상품이다
            px = latest[1].get(code) if latest else None
            # 시세 목록에 없으면 상장폐지·코드 변경 — 화면에 못 세운다. KRX 를 못 받은 날은 목록 대신 어제 표에 종가가
            # 있던 코드만 세운다(아래 carry_close 가 물려줄 수 있는 것). 10-10 에 KRX 403 이 나자 이 거름이 꺼져 평소
            # 빠지던 상장폐지·만기 ETF 26개가 종가 없이 실려 검색에 떴다. 어제 표마저 못 읽은 날은 국내가 0개라
            # 정리 문턱(MIN_ROWS_TO_PRUNE)에 걸려 어제 행이 그대로 남는다.
            listed = px is not None if latest else bool((last.get(code) or {}).get("close"))
            if not listed:
                no_price += 1
                continue
            close = float(px["TDD_CLSPRC"]) if px and px.get("TDD_CLSPRC") else None
            paid_sum = sum(p["amount"] for p in paid)
            # 상장 1년 미만이면 남은 차례를 채워 1년치로(common/young_etf.py). 1년 전 목록을 못 받은 날은 어제 판정을 잇는다.
            young = code not in listed_year_ago if listed_year_ago is not None else code in kept_estimated
            per_year = per_year_from_gaps([p["pay"] for p in paid]) if young else None
            est = estimate([(p["pay"], p["amount"]) for p in paid], per_year, today) if young else None
            ttm = round(est[0] if est else paid_sum, 2)
            kr_count += 1
            # 과표는 지급 건마다. 하나라도 있으면 없는 건은 분배금 전액으로 쳐서 합을 낸다(그 달 페이지를 못 받은 것).
            # 어림한 ETF 는 받은 건의 과세 비율을 1년치에 그대로 옮긴다.
            tx = [taxable.get((code, p["record"])) for p in paid]
            has_tx = any(t is not None for t in tx)
            paid_tx = sum(min(p["amount"], t) if t is not None else p["amount"] for p, t in zip(paid, tx))
            rows.append({
                "code": code, "market": "KR", "currency": "KRW",
                "name_ko": max(recs, key=lambda p: p["record"])["name"], "name_en": None,  # 이름이 바뀐 ETF 는 최근 건의 이름
                # 지급 건수로 세는 주기는 신규에서 틀린다(석 달 된 월분배가 '분기') — 어림한 것은 지급 간격으로 센 주기.
                "cadence": CADENCE[per_year] if est and per_year else cadence_of(len(paid)), "ttm_dps": ttm, "estimated": bool(est),
                "payments": [{"record": p["record"], "pay": p["pay"], "amount": p["amount"], **({"taxable": t} if t is not None else {})} for p, t in zip(paid, tx)]
                + [{"pay": d, "amount": a, "est": True} for d, a in (est[1] if est else [])],
                "taxable_dps": round(paid_tx * ttm / paid_sum if est and paid_sum else paid_tx, 2) if has_tx else None,
                "pay_months": sorted({int(p["pay"][5:7]) for p in paid}),
                "next_pay_date": nxt["pay"] if nxt else None, "next_pay_amount": nxt["amount"] if nxt else None,
                "as_of": today.isoformat(), "source": SEIBRO_SRC,
                "close": close, "price_date": latest[0] if latest and close else None,
                "ttm_yield_pct": round(ttm / close * 100, 3) if close and ttm else None,
                "computed_for": today.isoformat(),
            })
        issuers = sorted({r["issuer"] for r in kr_hist})
        with_tx = [r for r in rows if r["market"] == "KR" and r["taxable_dps"] is not None]
        partial = [r for r in with_tx if r["taxable_dps"] < r["ttm_dps"] * 0.99]
        print(f"[ETF] SEIBro 분배 내역 {len(kr_hist)}건 · {len(by_code)}종목 중 지난 1년 지급 있음 {kr_count} · 운용사 {len(issuers)}곳" + (f" · {'시세' if latest else '어제 종가'} 없어 뺀 것 {no_price}" if no_price else ""))
        print(f"[ETF] 과표 붙은 국내 ETF {len(with_tx)} · 그중 일부만 과세 {len(partial)}")
        for r in sorted(partial, key=lambda r: r["taxable_dps"] / r["ttm_dps"])[:6]:
            print(f"  {r['name_ko']:34s} 분배금 {r['ttm_dps']:>8,.0f} 과표 {r['taxable_dps']:>8,.0f} ({r['taxable_dps'] / r['ttm_dps'] * 100:.0f}%)")
        young_rows = [r for r in rows if r["market"] == "KR" and r["estimated"]]
        print(f"[ETF] 상장 1년 미만이라 1년치로 어림한 국내 ETF {len(young_rows)}")
        for r in young_rows[:6]:
            got = sum(p["amount"] for p in r["payments"] if not p.get("est"))
            print(f"  {r['name_ko']:34s} {r['cadence']} {sum(1 for p in r['payments'] if not p.get('est'))}건 {got:>8,.0f} → 1년 {r['ttm_dps']:>8,.0f}")

    fx, fx_carried = fx_or_last(usdkrw(), last)
    if fx_carried:
        print(f"[환율] 오늘 환율을 못 받아 표에 있던 {fx[1]} 값 {fx[0]:,.2f}원을 씁니다")
    key = FINNHUB_API_KEY or ""
    sa_fail = 0
    # 페이지를 못 받은 ETF(타임아웃·429·5xx·구조 변경). 아래 정리 단계가 이들의 저장된 행은 둔다.
    sa_missed: set[str] = set()
    for e in US_ETFS:
        # 지급 건은 stockanalysis 가 먼저다. 못 받으면 설정의 `pays`(있을 때)로.
        pays: list[tuple[str, float]] = []
        as_of = today.isoformat()
        inception = None
        try:
            hist, stats = dividend_page(e["code"], "etf")
            inception = stats.get("inception")
        except PageChanged:
            hist = None
            sa_fail += 1
        if hist is None:
            sa_missed.add(e["code"])
        nxt = None
        if hist:
            paid, nxt = trailing(hist, today)
            pays = [(p["pay"], float(p["amount"])) for p in paid]
        if not pays:
            pays = [(d, float(a)) for d, a in e.get("pays", [])]
        if not pays:
            print(f"  ⚠️ {e['code']}: 지급 건을 못 받았고 설정에도 없어 건너뜁니다")
            continue
        # 상장 1년 미만이면 남은 차례를 채워 1년치로 — 주기는 설정의 cadence(common/young_etf.py).
        est = estimate(pays, PER_YEAR.get(e["cadence"]), today) if listed_within_year(inception, today) else None
        ttm = round(est[0] if est else sum(a for _, a in pays), 4)
        q = quote(e["code"], key) if key else None
        rows.append({
            "code": e["code"], "market": "US", "currency": "USD",
            "name_ko": e["name_ko"], "name_en": e.get("name_en"),
            "cadence": e["cadence"], "ttm_dps": ttm, "estimated": bool(est),
            "payments": [{"pay": d, "amount": a} for d, a in pays] + [{"pay": d, "amount": a, "est": True} for d, a in (est[1] if est else [])],
            "taxable_dps": None,
            "pay_months": sorted({int(d[5:7]) for d, _ in pays}),
            "next_pay_date": nxt["pay"] if nxt else None, "next_pay_amount": float(nxt["amount"]) if nxt else None,
            "as_of": as_of, "source": e["source"],
            "close": q[0] if q else None, "price_date": q[1] if q else None,
            "ttm_yield_pct": round(ttm / q[0] * 100, 3) if q and q[0] > 0 and ttm else None,
            "computed_for": today.isoformat(),
        })
    carried = [r["code"] for r in rows if carry_close(r, last.get(r["code"]))]
    if carried:
        print(f"[ETF] 시세를 못 받아 어제 종가를 물려받은 ETF {len(carried)} {carried[:8]}{' …' if len(carried) > 8 else ''}")
    for r in rows:
        r["usdkrw"] = fx[0] if fx else None
        r["usdkrw_date"] = fx[1] if fx else None

    print(f"[ETF] {len(rows)}종목 (국내 {kr_count} · 미국 {len(rows) - kr_count}, stockanalysis 못 받음 {len(sa_missed)} · 그중 파싱 실패 {sa_fail}) · 시세 국내 {latest[0] if latest else '없음'}"
          + (f" · 환율 {fx[0]:,.2f}({fx[1]})" if fx else " · 환율 없음"))
    for r in [x for x in rows if x["currency"] == "USD"] + [x for x in rows if x["currency"] == "KRW"][:8]:
        unit = "$" if r["currency"] == "USD" else "원"
        print(f"  {r['name_ko']:28s} 1년 {r['ttm_dps']:>9,.4f}{unit} · {r['cadence'] or '?'} {r['pay_months']} · 시세 {r['close']} · 수익률 {r['ttm_yield_pct']}%{' · 어림' if r['estimated'] else ''}")
    if "--dump" in sys.argv[1:]:
        # 화면 쪽 검증용 — 이 행들을 그대로 lib/dividend.ts 의 EtfRow 로 읽어 바스켓을 미리 볼 수 있다.
        out = Path(sys.argv[sys.argv.index("--dump") + 1])
        out.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
        print(f"[ETF] {out} 에 {len(rows)}행 적었습니다")
    if dry_run:
        print("[ETF] --dry-run: DB 에 쓰지 않았습니다")
        return
    for i in range(0, len(rows), 200):
        execute_with_retry(db.table(TABLE).upsert(rows[i : i + 200], on_conflict="code"))
    print(f"[Supabase] {TABLE} upsert 완료: {len(rows)}행")
    # 이번에 안 나온 행은 지운다 — 지난 1년 지급이 끊긴 국내 ETF, 목록에서 뺀 미국 ETF. 원천 한쪽이 죽은 날은
    # (국내 0 · 미국만) 지우면 안 되므로 시장별로, 그 시장이 이번에 채워졌을 때만.
    for market, got in (("KR", kr_count), ("US", len(rows) - kr_count)):
        if got < (MIN_ROWS_TO_PRUNE if market == "KR" else 10):
            continue
        keep = {r["code"] for r in rows if r["market"] == market}
        if market == "US":
            # ⚠️ 페이지를 못 받아 건너뛴 ETF 는 '이번에 안 나온 행'이 아니다 — 지우면 다음 실행까지 화면에서 사라진다.
            #    어제 행을 둔다. 404(없는 티커)도 None 이라 여기 들지만 목록에서 빼면 다음 실행에 지워진다.
            keep |= sa_missed
        stale = [r["code"] for r in execute_with_retry(db.table(TABLE).select("code").eq("market", market)).data if r["code"] not in keep]
        if stale:
            execute_with_retry(db.table(TABLE).delete().in_("code", stale))
            print(f"[Supabase] {market} 에서 이번에 안 나온 {len(stale)}행 삭제: {stale[:8]}{' …' if len(stale) > 8 else ''}")
    if not kr_count:
        fail_without_kr(db, today, "세이브로를 못 받음" if kr_hist is None else "세이브로는 받았지만 시세가 붙은 종목이 없음")


if __name__ == "__main__":
    main()
