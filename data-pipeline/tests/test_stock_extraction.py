"""scripts/extract_telegram_stocks.py 의 경계 규칙 — 유령 종목을 막는 자리.

config/stock_extraction.py 의 AMBIGUOUS_NAMES 에 든 이름은 뒤에 붙은 한글이 조사가 아니면
종목이 아니다. 실제로 났던 오탐(유니크←유니크레딧, 하이브←하이브로자임, 아스트←아스트로노바)을
그대로 사례로 둔다.
"""
import pytest

from config.stock_extraction import AMBIGUOUS_NAMES
from extract_telegram_stocks import boundary_ok, build_pattern, extract


def _ok(text: str, name: str, ambiguous: bool = True) -> bool:
    start = text.index(name)
    return boundary_ok(text, start, start + len(name), ambiguous)


@pytest.mark.parametrize("name", ["유니크", "하이브", "아스트", "한화", "미래산업"])
def test_known_phantoms_are_in_the_ambiguous_set(name):
    assert name in AMBIGUOUS_NAMES


@pytest.mark.parametrize(
    "text",
    [
        "유럽 은행주 유니크레딧(+0.57%)이 올랐다",
        "유니크레디트와 인테사가",
        "알테오젠의 하이브로자임 플랫폼",
        "아스트로노바가 신제품을",
    ],
)
def test_longer_word_prefix_is_rejected(text):
    name = next(n for n in ("유니크", "하이브", "아스트") if n in text)
    assert _ok(text, name) is False


@pytest.mark.parametrize(
    "text",
    [
        "유니크 - 자동차부품",
        "유니크(011320) 상한가",
        "유니크의 지분",
        "유니크, 3분기",
        "하이브는 오늘",
        "한화(000880)의 자회사",
    ],
)
def test_real_mentions_survive(text):
    name = next(n for n in ("유니크", "하이브", "한화") if n in text)
    assert _ok(text, name) is True


def test_code_annotation_inside_a_word_does_not_fool_the_boundary():
    # 원천이 낱말 한복판에 종목코드 주석을 박은 경우(결 ⑦) — 주석을 건너뛰고 뒤를 본다.
    assert _ok("아스트(067390)로노바", "아스트") is False


def test_front_boundary_rejects_mid_word_even_for_plain_names():
    assert _ok("삼성전자우", "삼성전자", ambiguous=False) is True  # 뒤는 안 본다(오탐 위험군 아님)
    assert _ok("신삼성전자", "삼성전자", ambiguous=False) is False  # 앞이 한글이면 남의 낱말


# ── 2026-09-19 주간 유령 점검 첫 회에서 막은 자리 ─────────────────────────────


@pytest.mark.parametrize(
    "text,name",
    [
        ("대산 LNG 발전소에 HRSG 공급", "HRS"),  # 배열회수보일러
        ("미래대응기금 OCIO 위탁", "OCI"),
        ("UNIST·DGIST 지원자", "DGI"),
    ],
)
def test_latin_name_followed_by_latin_is_rejected_even_when_not_ambiguous(text, name):
    assert _ok(text, name, ambiguous=False) is False


def test_hangul_name_followed_by_latin_is_still_accepted():
    assert _ok("SK하이닉스ADR 강세", "SK하이닉스", ambiguous=False) is True


def test_hyphen_pairs_survive():
    # 붙임표 뒤를 거부하는 규칙은 접었다 — 짝 표기가 같은 자리를 쓴다.
    assert _ok("한화-EDGE 통합대공망", "한화") is True
    assert _ok("아스트-거래재개", "아스트") is True


def test_short_acronym_must_match_dictionary_case():
    # 3글자 이하 라틴 약자는 표기가 사전과 다르면 다른 뜻(`SbS` 패키징, `New`). 긴 이름은 그대로.
    match_to_code = {"SBS": "034120", "NEW": "160550", "NAVER": "035420"}
    method = {k: "dict" for k in match_to_code}
    pattern, caseless = build_pattern(list(match_to_code))
    text = "엑시노스 SbS 구조 (New!!) Naver 제휴, SBS(034120)"  # `SBS Biz` 는 2026-09-26 부터 매체 귀속이다
    found = extract(text, pattern, match_to_code, method, {"NEW"}, caseless)
    assert set(found) == {"035420", "034120"}


def test_common_stock_whose_name_ends_in_u_stays_in_the_dictionary(monkeypatch):
    # 우선주는 이름(…우·…2우B)과 코드(끝자리가 0 이 아님)가 둘 다 그렇다. 이름만 보면 보통주 성우가 빠졌다.
    import extract_telegram_stocks as ets

    stocks = [
        {"code": "005930", "name": "삼성전자"}, {"code": "005935", "name": "삼성전자우"},
        {"code": "005387", "name": "현대차2우B"}, {"code": "00088K", "name": "한화3우B"},
        {"code": "458650", "name": "성우"}, {"code": "015750", "name": "성우하이텍"},
    ]
    monkeypatch.setattr(ets, "load_all", lambda *_a, **_k: stocks)
    match_to_code, method, ambiguous = ets.load_dictionary(None)
    assert not {"삼성전자우", "현대차2우B", "한화3우B"} & set(match_to_code)
    assert match_to_code["성우"] == "458650" and "성우" in ambiguous
    pattern, caseless = build_pattern(list(match_to_code))
    for text in ("성우(458650) 상한가", "(코스닥)성우 - 반기보고서"):
        assert set(extract(text, pattern, match_to_code, method, ambiguous, caseless)) == {"458650"}


# ── 2026-09-24: 띄어 쓴 외국 지명·선박명 뒤의 케이프(064820) ──────────────────────


def _cape(text: str) -> set[str]:
    match_to_code = {"케이프": "064820"}
    pattern, caseless = build_pattern(list(match_to_code))
    return set(extract(text, pattern, match_to_code, {"케이프": "dict"}, {"케이프"}, caseless))


@pytest.mark.parametrize(
    "text",
    [
        "발사 장소: 플로리다주 케이프 커내버럴 우주군 기지 40번 발사대",
        "그들은 자신들만의 '케이프 커내버럴'을 건설하고 있다",
        "아랍에미리트 소유 화물선 MV 케이프 다오가 이날 오전 호르무즈 해협을",
        "퍼보 에너지의 케이프 스테이션 1단계 연내 가동",
        "아일랜드 빌리지, 로어 케이프 피어 수자원공사 등이다.",
    ],
)
def test_cape_before_spaced_foreign_place_is_not_the_stock(text):
    assert _cape(text) == set()


@pytest.mark.parametrize(
    "text",
    [
        "· 한화오션·현대힘스·케이프 등 조선·기자재주 강세",
        "케이프(064820) 상한가",
        "케이프 +5%",
        "(코스닥)케이프 - 반기보고서 (2026.06)",
        "#삼성중공업 #한화오션 #케이프 #동성화인텍",
        "[실적속보]케이프, 올해 2Q 매출액 16억",
    ],
)
def test_cape_stock_mentions_survive(text):
    assert _cape(text) == {"064820"}


# ── 2026-09-25: 오로라(039830) ← 오로라 이노베이션(AUR)·영문 병기·붙여 쓴 남의 이름 ──────────


def _aurora(text: str) -> set[str]:
    match_to_code = {"오로라": "039830"}
    pattern, caseless = build_pattern(list(match_to_code))
    ambiguous = {"오로라"} & AMBIGUOUS_NAMES  # 실제 목록을 따른다 — 빠지면 붙여 쓴 꼴이 샌다
    return set(extract(text, pattern, match_to_code, {"오로라": "dict"}, ambiguous, caseless))


@pytest.mark.parametrize(
    "text",
    [
        "제목 : 오로라 이노베이션, '2030 비전' 발표…무인 트럭 3만 대 운영 목표 *이데일리FX*",
        "• 오로라 이노베이션 (AUR) — 2030년까지 무인 트럭 3만 대 이상과 수십억 달러 규모 매출을 목표로 제시.",
        "제목 : [AI시그널] 오로라, 과매수 주의 속 상승세 지속 가능 *이데일리FX*",
        "올드 세컨드 뱅코프는 미국 일리노이주 오로라(Aurora)에 본사를 두고 있다.",
        "반면 자율주행 기업 오로라(Aurora) 지분 가치는 12억 5200만 달러에서 17억 6300만 달러로 증가했다.",
        "쿨링(방열) 부품 업계인 AVC(奇鋐), 오로라스(雙鴻), 젠텍(健策)을 비롯해",
        "전문가들의 평가는 엇갈린다. 오로라매크로스트래티지스는 “이번 지진이",
        "개발하는 기업이다.   오로라(039830)이노베이션 AUR 자율주행 무인트럭 하드웨어",
    ],
)
def test_aurora_innovation_and_other_auroras_are_not_the_stock(text):
    assert _aurora(text) == set()


@pytest.mark.parametrize(
    "text",
    [
        "오로라 (2,249억) +19.4%\n- 글로벌 시장에서 캐릭터 완구 수요 증가에 따른 매출 성장 기대감",
        "13. 오로라 (11.76%) : 레저용품관련주, 시총2100억대, 완구사업",
        "[+13.5%] 오로라/ 2,362억",
        "[실적속보]오로라, 올해 2Q 매출액 912억(+18%) 영업이익 122억(+39%) (연결)",
        "기업명: 오로라(시가총액: 2,481억) A039830\n보고서명: 반기보고서 (2026.06)",
        "(코스닥)오로라 - 기업설명회(IR)개최",
        "오로라의 2분기 영업이익은 122억원으로 컨센서스 147.9억원을 하회했으나",
        "실적관련주\n매드업, 오로라 등 (2)",
        "❤️ [알고리즘 관심주] 오로라 (2026년8월5일)",
        "✅  Amazon에서 판매중인 Palm Pals 인형 (2026년8월5일)\n\n\n#오로라\n#팜팔스",
    ],
)
def test_aurora_stock_mentions_survive(text):
    assert _aurora(text) == {"039830"}


# ── 2026-11-07: 오로라(039830) ← 오클로 원자로 · 소재지 · 자율주행 트럭 · 가려진 캐너비스 기사의 남은 자리(이슈 #806) ──
# 사례는 전 기간 코퍼스의 실제 문장이다. 근거와 수치는 config/stock_extraction.py 의 HOMONYM_CUES["오로라"] 주석.


@pytest.mark.parametrize(
    "text",
    [
        "오클로(+22.66%)는 3분기 적자 확대 등에도 큰 폭으로 상승. 특히 현금 및 유가증권 31.3억 달러 확보한 가운데 "
        "첫 상업용 원자로인 오로라-ID의 건설 진척과 2028~2029년 가동 목표를 재확인한 점이 긍정적으로 작용.",
        "올드 세컨드 뱅코프는 일리노이주 오로라에 본사를 둔 금융 지주회사로, 자회사 올드 세컨드 내셔널 뱅크를 통해",
        "2041년 자율주행 트럭 점유율은 오로라 29%, 테슬라 18%, 코디악 11%로 봤습니다.",
        "• 미국 정부는 자율주행 트럭에 적용되는 비상용 반사 삼각대 설치 의무를 일부 면제하기로 결정. "
        "오로라를 비롯한 자율주행 운송기업에 적용.",
        "캐나다의 대마초 생산 기업 오로라 캐너비스(AURORA CANNABIS INC, NASDAQ:ACB, 이하 오로라)에 대한 인수 조건을 "
        "상향 조정했다. 큐라리프는 오로라 보통주 1주당 인수 대가를 기존보다 인상한 현금 1.00달러와",
    ],
)
def test_aurora_reactor_town_trucks_cannabis_are_not_the_stock(text):
    assert _aurora(text) == set()


def test_aurora_survives_self_driving_robot_in_movers_list():
    # `자율주행` 하나로 걸면 죽는 특징주 정리(07-29). `자율주행 트럭` 은 이 글에 없다.
    text = (
        "4. 티엑스알로보틱스 (24.62%) : 로봇관련주, 시총2100억대, 물류자동화&자율주행로봇&소방로봇사업\n"
        "13. 오로라 (11.76%) : 레저용품관련주, 시총2100억대, 완구사업"
    )
    assert _aurora(text) == {"039830"}


# ── 2026-11-14: 서한(011370) ← '편지'라는 뜻의 서한(이슈 #812) ──────────────────────────────
# 사례는 전 기간 코퍼스의 실제 문장이다. 근거와 수치는 config/stock_extraction.py 의 HOMONYM_CUES["서한"] 주석.


def _seohan(text: str) -> set[str]:
    match_to_code = {"서한": "011370"}
    pattern, caseless = build_pattern(list(match_to_code))
    ambiguous = {"서한"} & AMBIGUOUS_NAMES
    return set(extract(text, pattern, match_to_code, {"서한": "dict"}, ambiguous, caseless))


@pytest.mark.parametrize(
    "text",
    [
        '💻코어위브(CRWV), 텍사스 민주당 주지사 당선인에 "데이터센터 협력" 서한\n\nhttps://www.bloomberg.com/news/articles/2026-11-07/coreweave',
        "공시에 따르면 TMC USA는 지난 3일 NOAA로부터 서한을 받았다. 서한에서 NOAA는 오는 12월 중순까지 해당 통합 신청서의 인증에 대한 최종 결정을",
        "샘 올트먼 사태를 그대로 복사한 듯한 연서명 서한이 전격 유출되었습니다.\n\n1. 전설적 핵심 두뇌들의 총집결\n서한의 서명자 명단에는 수석 과학자 빌 달리",
        "엔비디아 ‘젠슨 황 복귀’ 서한은 가짜…오픈AI 직원 서한 짜깁기\n-서한에서 집단 사직·스페이스X 이직 주장",
        "LTCM: 서한 발송(1998.09.01) 후 공매도했던 미국 국채가 한 달 내내 급등",
        "엔비디아 최고 경영진이 서명자로 올라 있었다.\n\n서한은 젠슨 황의 해임에 충격을 표하며, 경영진이 스페이스X로 이직하겠다는",
        "창출 및 미국 내 DRAM 40% 생산 목표\n서한 서명 의원 지역구: 인디애나·뉴욕·아이다호 등 SK하이닉스·마이크론 투자 지역과 일치",
        "이글 캐피털의 2026년 3분기 투자자 서한(메르카도리브레 사례)이 던진 질문입니다.\n"
        "물류비와 대손충당금 비중은 아직 오르고 있습니다. 서한의 컨센서스와 코호트 흑자 주장은 확인하지 못했습니다.",
    ],
)
def test_letter_seohan_is_not_the_stock(text):
    assert _seohan(text) == set()


@pytest.mark.parametrize(
    "text",
    [
        "(코스닥)서한 - 단일판매ㆍ공급계약체결\nhttp://dart.fss.or.kr/api/link.jsp?rcpNo=2026",
        "2026.10.21 14:37:23\n기업명: 서한(시가총액: 776억) A011370\n보고서명: 단일판매ㆍ공급계약체결",
        "[실적속보]서한, 올해 2Q 매출액 1476억(-26%) 영업이익 222억(-34%) (연결)",
        "✅ 서한(+16.49%)\n\n❗️ 52주 최대 거래량  돌파",
        "40. 서한 거래정지(주식병합)\n41. 덕신이피씨 거래정지(주식병합)",
        "[주요주주 지분공시]김병준 사내이사, 서한의 지분율 0.57% 확대",
        # 회사 기사는 `서한은 · 서한이` 를 쓴다 — 그래서 이 둘은 단서로 걸지 않았다.
        "제목 : 서한, 추석 앞두고 협력사 공사대금 359억원 조기 지급 *이데일리FX*\n[대구=이데일리 홍석천 기자] 지역 건설업체 "
        "서한이 추석을 앞두고 협력업체의 자금 부담을 덜기 위해 공사·자재 대금 359억5465만원을 조기에 지급한다. 서한은 125개 협력업체에",
        "(aidc) 서한\n(호실적) 캠시스",
    ],
)
def test_seohan_stock_mentions_survive(text):
    assert _seohan(text) == {"011370"}


# ── 2026-11-14: 코텍(052330) ← 코텍스(Cortex · Kotex)의 앞 두 글자(결 ①) · 이슈 #812 를 고친 뒤 카드 1위 ──────


def _kotek(text: str) -> set[str]:
    match_to_code = {"코텍": "052330"}
    pattern, caseless = build_pattern(list(match_to_code))
    ambiguous = {"코텍"} & AMBIGUOUS_NAMES
    return set(extract(text, pattern, match_to_code, {"코텍": "dict"}, ambiguous, caseless))


@pytest.mark.parametrize(
    "text",
    [
        "바일(+30.63%)은 예상을 상회한 실적과 함께 AI 기반 광고 최적화 플랫폼 코텍스의 성능 개선과 광고주 지출 증가가 실적을 견인",
        "스노우플레이크(+1.50%)는 코텍스 AI 게이트웨이 공개에 힘입어 상승했으나 장중 고점 대비 상승폭 축소.",
        "칩 연구 시설을 착공하고, 코텍스2(Cortex 2) 슈퍼컴퓨터 클러스터를 위한 첨단 반도체와 전력망 인프라에",
        "킴벌리클라크는 하기스, 크리넥스, 스콧, 코텍스 등의 브랜드를 보유한 생활용품 기업으로",
        "이외에도 휴먼 아카이브, 코텍스AI 등 해외 업체들도 인도로 속속 진출하고 있다.",
    ],
)
def test_cortex_kotex_are_not_kotek(text):
    assert _kotek(text) == set()


@pytest.mark.parametrize(
    "text",
    [
        "(코스닥)코텍 - 연결재무제표기준영업(잠정)실적(공정공시)",
        "코텍(052330)\n잠정실적(연결)\n\n[영업이익] 74 억원",
        "[잠정실적]코텍, 올해 3Q 매출액 884억(-16%) 영업이익 73.5억(-11%) (연결)",
        "카지노모니터 (전국)\n관련종목 : 코텍 / 토비스",
        "엘앤씨바이오/ 98억/ 102억(-3.9%)\n코텍/ 74억/ (5분기 최저)",
        "< 기업 공시 관련 코멘트 (코텍) > (10.11.)",
        "* ㈜코텍\n2026-07-17/장내매수(+)/보통주/ 4,000주/-",
    ],
)
def test_kotek_stock_mentions_survive(text):
    assert _kotek(text) == {"052330"}


# ── 2026-11-14: 로젠(033290) ← 미국 로펌 Wachtell, Lipton, Rosen & Katz · 인명 · 증권사 로젠블랫 ──────
# 사례는 전 기간 코퍼스의 실제 문장이다. 근거와 수치는 config/stock_extraction.py 의 HOMONYM_CUES["로젠"] 주석.


def _rosen(text: str) -> set[str]:
    match_to_code = {"로젠": "033290"}
    pattern, caseless = build_pattern(list(match_to_code))
    ambiguous = {"로젠"} & AMBIGUOUS_NAMES
    return set(extract(text, pattern, match_to_code, {"로젠": "dict"}, ambiguous, caseless))


@pytest.mark.parametrize(
    "text",
    [
        "앨리스 황과의 불륜 관계를 인정한 이후 엔비디아 이사회는 로펌 왁텔 립튼 로젠 앤 카츠가 주도하는 조사에 착수.",
        "이사회는 로펌 왁텔, 립턴, 로젠 앤 카츠(Wachtell, Lipton, Rosen & Katz)의 준 H",
        "재무 자문은 PJT 파트너스가, 법률 자문은 왁텔, 립톤, 로젠 앤 캣츠가 맡았다.",
        "앤디 로젠(Andy Rosen) 카플란 최고경영자(CEO)는 “중국 춘라이는",
        "[美특징주]샌디스크, AI 인프라 핵심 부품 도약 '기대'…로젠블랫, 목표가 2400달러 *이데일리FX*",
        "팔란티어, 미 연방항공청의 새 AI 안전 시스템 도입 '수혜'-로젠 블랫 *이데일리FX*",
        "마이클 로젠 앤젤레스인베스트먼트 최고투자책임자(CIO)는 AI 기업들의 차입 확대",
        "제목 : AIB 데이터센터, 에얄 로젠 최고운영책임자 사임 *이데일리FX*",
        "로디움그룹의 공동창립자 대니얼 로젠은 “이렇게 큰 규모의 경제를 가진 나라에서",
    ],
)
def test_rosen_law_firm_and_people_are_not_the_stock(text):
    assert _rosen(text) == set()


@pytest.mark.parametrize(
    "text",
    [
        "(코스닥)로젠 - 주주총회소집공고\nhttp://dart.fss.or.kr/api/link.jsp?rcpNo=2026",
        "2026.11.13 14:05:23\n기업명: 로젠(시가총액: 884억) A033290\n보고서명: 분기보고서 (2026.09)",
        "[실적속보]로젠, 매출액, 영업이익 모두 3년 최저 실적 기록 (연결)",
        "▶ 로젠, 라이브커머스 써밋컴퍼니 인수…물류 넘어 커머스까지",
        "    - CJ대한통운·한진: 14~15일\n    - 롯데·로젠: 14~17일(예정)\n    - 우체국: 14~18일",
    ],
)
def test_rosen_stock_mentions_survive(text):
    assert _rosen(text) == {"033290"}


# ── 2026-11-16: DB(012030) ← DB증권 리서치 표기 · 데이터베이스 · 도이체방크 · 확정급여형 연금(이슈 #816) ──────
# 사례는 전 기간 DB 태그 196건의 실제 문장이다. 근거와 수치는 config/stock_extraction.py 의 HOUSE_GROUP_NAMES ·
# HOMONYM_CUES["DB"] 주석.

DB_DICT = {"DB": "012030", "DB하이텍": "000990", "HL홀딩스": "060980"}


def _db(text: str) -> set[str]:
    match_to_code = dict(DB_DICT)
    pattern, caseless = build_pattern(list(match_to_code))
    ambiguous = set(match_to_code) & AMBIGUOUS_NAMES
    return set(extract(text, pattern, match_to_code, {k: "dict" for k in match_to_code}, ambiguous, caseless))


@pytest.mark.parametrize(
    "text",
    [
        # DB증권 리서치 표기 — HOUSE_GROUP_NAMES 의 자리 규칙
        "문홍철의 Concise (DB 26.11.16)\n\n헤지펀드의 기술주+미국채 페어 트레이딩의 손절은 대부분 마무리된 것으로",
        "9. 화장품: 호황은 여전. 달라진 건 밸류에이션뿐 (DB 허제나)\n10. 인터로조: D2C 전환의 원년",
        "<DB 안회수>3Q26 LG에너지솔루션 실적발표 컨퍼런스콜 \n\n연결매출  9.6조원(+28%qoq)",
        "Stage Analysis 마스터하기 - DB 강현기\n\n📝 핵심적 본문 요약\nDB증권 강현기 팀장은",
        "2027 주식 연간 전망 - DB 강현기, 생각 기록\n\n📝 핵심적 본문 요약",
        # 애널리스트 채널 꼬리말 — NOT_MENTION_PHRASES
        "2Q26 Review: 흑자 지속, ESS 증설 가능성\n\nhttps://buly.kr/GvpZkdb\n\n⭐️ DB 이차전지/철강 안회수\n⭐️ https://t.me/steelhoesoo",
        # 다른 뜻 — HOMONYM_CUES
        "- 파일 기반 라우팅으로 페이지와 공통 레이아웃을 정의\n- DB 조회가 필요한 페이지는 서버에서 렌더링…",
        "- 25년 이상 축적된 유해 콘텐츠 데이터베이스(DB)와 대규모 트래픽 처리 기술 경쟁력을 바탕으로",
        "10. UnitedHealth (UNH) 0.41%\n11. Deutsche Bank (DB) 0.13%\n\n비중 순위:",
        "하지만 확정급여(DB)형 연금이 줄고 주식 투자가 확대되면서 장기채 수요가 약해지고 있다.",
        "“같은 월급인데 퇴직금 2배 차이?”…DB·DC형 선택법\nhttps://www.sedaily.com/article/20102745",
        "- Gemini 사용이 컴퓨트, 스토리지, DB, 보안 등 포트폴리오 전반 성장 견인",
        # 원문은 `아니라` 뒤가 줄바꿈 없는 공백(\xa0)이라 앞 낱말 검사(modifier_context 의 [ \t])를 지나갔다
        "기업의 Private Data 기반 AI Agent 도입을 지원. OCI 인프라뿐 아니라\xa0DB·Application까지 AI Monetization 확대 전략",
    ],
)
def test_db_research_and_database_are_not_the_stock(text):
    assert "012030" not in _db(text)


@pytest.mark.parametrize(
    "text, codes",
    [
        ("HL홀딩스 / 0.3조원(-1.6%) / 1.2조원(+0.2%)\nDB / 0.5조원(+5.9%) / 0.8조원(-0.7%)\nHS효성 / 0.2조원(-0.2%)",
         {"060980", "012030"}),
        ("[잠정실적]DB, 올해 3Q 매출액 2101억(+32%) 영업이익 137억(+5.1%) (연결)", {"012030"}),
        ("(유가)DB하이텍 - 주식등의대량보유상황보고서(일반)\n보고자:DB\nhttp://dart.fss.or.kr", {"000990", "012030"}),
        ("22. DB (13.65%) : DB그룹주, 시총4600억대, 지주사업, IT서비스와 정보보안 솔루션", {"012030"}),
        ("✅ DB(+9.57%)\n\n- DB하이텍의 파운드리 단가가 최대 30% 인상되며 중국 주문 증가로", {"012030", "000990"}),
        ("[ +6.4%/ 41억] DB\n[ +6.0%/ 51억] 제우스", {"012030"}),
        # 그룹 이름 뒤 세 글자가 더 긴 종목명이면 애널리스트 자리가 아니다
        ("8인치 파운드리(DB 하이텍) 단가 인상", {"000990"}),
    ],
)
def test_db_stock_mentions_survive(text, codes):
    assert _db(text) == codes


# ── 2026-11-20: 에스엠(041510) ← 특징주 봇이 에스엠 시세 줄에 에스엠벡셀(010580) 소식을 붙인 글 ──────────────
# 사례는 11-18 원문 그대로다. 근거와 수치는 config/stock_extraction.py 의 HOMONYM_CUES["에스엠"] 주석.

SM_DICT = {"에스엠": "041510", "에스엠벡셀": "010580", "하이브": "352820", "JYP Ent.": "035900"}


def _sm(text: str) -> set[str]:
    match_to_code = dict(SM_DICT)
    pattern, caseless = build_pattern(list(match_to_code))
    ambiguous = set(match_to_code) & AMBIGUOUS_NAMES
    return set(extract(text, pattern, match_to_code, {k: "dict" for k in match_to_code}, ambiguous, caseless))


@pytest.mark.parametrize(
    "text",
    [
        "✅️ 에스엠 : +14.7% 상승 중\n\n현재주가 : 88,200원\n시가총액 : 2.0조\n\n"
        "- 에스엠벡셀의 군용 통신장비용 배터리 공급계약 체결 소식\n- 차세대 전고체 배터리 핵심 기술 확보에 따른 성장 기대감",
        "에스엠 (2.0조) +14.3%\n- 에스엠벡셀, 군용 통신장비용 배터리 공급계약 체결 소식\n- 차세대 전고체 배터리 핵심 기술 확보에 따른 성장 기대감",
        "📈 에스엠 (+40)\n애널리스트 뷰 상향 (긍정 강화) 포착, 에스엠벡셀의 군용 통신장비용 배터리 공급 계약 체결 및 "
        "차세대 전고체 배터리 기대감, 엔터·레저산업 내년 반등 전망 및 외국인 관광객 증가",
    ],
)
def test_vexcel_news_under_sm_line_is_not_sm(text):
    assert _sm(text) == {"010580"}


@pytest.mark.parametrize(
    "text, codes",
    [
        ("<Top pick: 하이브(352820), 관심종목: 에스엠(041510)>", {"352820", "041510"}),
        ("[리포트 브리핑]에스엠, '모든 세대가 ICONIC, 더 크게 뛰는 HEART' 목표가 110,000원 - 교보증권", {"041510"}),
        ("엔터 업종도 강세. 한중 문화 컨텐츠 교류 논의에 따른 수혜 기대감 유효. 하이브(+7.7%), 에스엠(+15.6%), JYP Ent.(+8.8%) 등 상승",
         {"352820", "041510", "035900"}),
        ("- 에스엠 | +15.21% | 249.4억 원", {"041510"}),
    ],
)
def test_sm_stock_mentions_survive(text, codes):
    assert _sm(text) == codes


# ── 2026-12-02: 두 글자 이름 점검 — 영광 · 스맥 · 삼영 · 율촌 · 엑셈 · 워트(위험 이름) / 핑거 · 오텍 · 대웅 · 다날(구절 · 단서) / 별칭 셋 ──
# 사례는 전 기간 코퍼스(2026-07-12~12-02)의 실제 문장이다. 근거와 수치는 config/stock_extraction.py 의 같은 날짜 주석들
# (ALIASES · AMBIGUOUS_NAMES · HOMONYM_CUES · NOT_MENTION_PHRASES).

TWO_CHAR_DICT = {
    "영광": "359410", "영광와이케이엠씨": "345290", "스맥": "099440", "코스맥스": "192820", "코스맥스엔비티": "222040",
    "삼영": "003720", "삼영엠텍": "054540", "율촌": "146060", "율촌화학": "008730", "엑셈": "205100", "워트": "396470",
    "핑거": "163730", "핑거스토리": "417180", "오텍": "067170", "대웅": "003090", "대웅제약": "069620", "다날": "064260",
    "효성": "004800", "효성ITX": "094280", "효성티앤씨": "298020", "HS효성첨단소재": "298050", "HS효성": "487570",
}
YG, YKMC = "359410", "345290"


def _two(text: str) -> set[str]:
    from config.stock_extraction import ALIASES

    match_to_code = dict(TWO_CHAR_DICT)
    method = {k: "dict" for k in match_to_code}
    for alias, official in ALIASES.items():
        if official in TWO_CHAR_DICT and alias not in match_to_code:
            match_to_code[alias] = TWO_CHAR_DICT[official]
            method[alias] = "alias"
    pattern, caseless = build_pattern(list(match_to_code))
    ambiguous = set(match_to_code) & AMBIGUOUS_NAMES
    return set(extract(text, pattern, match_to_code, method, ambiguous, caseless))


def test_two_char_names_sit_in_the_list_that_fits_each():
    # 뒤 경계로 빠지는 자리가 전부 다른 뜻인 여섯만 위험 이름이다.
    assert {"영광", "스맥", "삼영", "율촌", "엑셈", "워트"} <= AMBIGUOUS_NAMES
    # 넷은 올리면 그 회사 언급 · 그룹 지칭이 같이 죽는다(`주식회사 핑거입니다` · `오텍그룹` · `대웅그룹` · `다날투자파트너스`).
    assert not {"핑거", "오텍", "대웅", "다날"} & AMBIGUOUS_NAMES


def test_cues_are_not_hidden_by_masked_phrases():
    # 가림 구절은 단서보다 먼저 지워진다. 단서가 가림 구절을 품으면 영영 안 걸린다(핑거모션을 두 목록에 같이 넣으면 생기는 일).
    from config.stock_extraction import HOMONYM_CUES, NOT_MENTION_PHRASES

    for name in ("영광", "율촌", "핑거"):
        for cue in HOMONYM_CUES[name]:
            assert not any(phrase in cue for phrase in NOT_MENTION_PHRASES), (name, cue)


@pytest.mark.parametrize(
    "text",
    [
        # 뒤 경계 — 조사가 아닌 말이 붙었다
        "모로코의 국왕, 존경받는 무함마드 6세 폐하께 감사드립니다. 정말 큰 영광입니다! \n\n언젠가",
        "여러분의 회장으로 일한 것은 일생의 영광이었고, 저는 여러분의 신뢰를 한 번도 당연하게 여기지 않았",
        "[머스크, 젠슨 황 영입 질문에 “영광일 것”…공개 지지 표명]",
        "저는 이러한 요청에 기꺼이 응하여 CEO로 복귀하는 것을 영광으로 생각할 것입니다.",
        "영광스럽게도 평소 즐겨보는 블로그 '주식하는 하루키'님의 유튜브에 첫 게스트로 출연하게",
        "한빛본부 원전 수처리설비 운전 및 정비공사 \n공급지역 : 전남광주통합특별시 영광군 \n계약금액 : 276억",
        "싱가포르·영광낙월·신안비금 해상풍력 매출 인식.",
        # 단서 — 조사나 따옴표 · 띄어 쓴 지명이라 뒤 경계를 통과하는 꼴
        "카터 이사는 “엑셀 에너지 이사회에 합류하게 되어 영광”이라며 “엑셀 에너지가 급변하는 에너지 시장에서 지속적인 성장과 혁신을 이룰수",
        "희망을 가져다주는 특별한 목적을 가진 회사인 사렙타에 합류하게 되어 영광이다”라며 “승인된 제품들을 뒷받침하는",
        "[코웨이 (021240) / 유통]\n제목: 과거의 영광을 넘어 새로운 전성기로\n작성자: 조상훈 (신한투자증권)",
        "“두 나라가 함께 미래를 만들어가는 데 참여하게 된 것은 큰 영광”이라고 했다.",
        'Elon Musk가 "젠슨을 고용하는 것은 영광"이라고 반응했습니다.',
        "(참고: 캐나다 정부의 최대 16억 캐나다달러 투자를 '큰 영광'이라고 밝힌 발언이 보도됐으나",
        "가마쿠라 슬램덩크 건널목에 와 있습니다!  여러분의 영광의 시대는 바로 지금입니다 포기하지마세요!",
        "주주환원 100% 듣고 갑자기 가문의 영광 됨",
        "■ (사회) 전남 영광 염전에서 손발을 빨랫줄로 묶는 학대를 당하며 임금 3억 원을 받지 못한 노동자 3명이 구조됐습니다",
        "대한전선, 영광 낙월해상풍력에 새 해저케이블 포설선 투입",
        "→ 영광·낙월·신안·비금도 태양광 해저케이블 매출 본격 반영",
        "해외·내부 PJT 매출 확대. 영광-낙월·신안비금 태양광 등 해저케이블 매출 본격 실현",
        "- 유틸리티: 한국남부발전, 영광 야월해상풍력 104MW PF 금융약정 체결",
        "영광 한빛 원전 6기와 대규모 재생에너지 발전량에도 불구하고 수요처 부족으로 수도권으로 전기",
        "그리고 LNG발전소 건립, 영광 원전과 호남 반도체 팹을 연결하는 송전선 건설 등이",
        "✅ 포항 AI 전용 DC·영광 BESS 지역활성화 투자 프로젝트로 선정",
        "씨엔플러스 수주공시 - 영광 10MW 실증지 해체 및 K-Wind 설치용역 47.4억원 (매출액대비  8.84 %)",
        # 오타로 적힌 다른 상장사 — 어느 쪽에도 안 붙인다
        "수목 청약 진행하는 영광과이케이엠씨\n\n✔️ 기관 경쟁률 높음 (1163.35대 1)",
    ],
)
def test_glory_and_yeonggwang_county_are_not_the_stock(text):
    assert _two(text) == set()


@pytest.mark.parametrize(
    "text, codes",
    [
        ("(코스닥)영광 - 주식등의대량보유상황보고서(약식)\n보고자:비케이인베스트먼트", {YG}),
        ("2026.11.06 11:30:14\n기업명: 영광(시가총액: 940억) A359410\n보고서명: 주식등의대량보유상황보고서(일반)", {YG}),
        ("[실적속보]영광, 올해 3Q 매출액 317억(+38%) 영업이익 27.7억(+1.7%) (개별)", {YG}),
        ("✅ 순매도 : 영광, 삼기에너지솔루션즈, DB하이텍, 미코, SK스퀘어, 브릴스, 포스코퓨처엠", {YG}),
        ("1) 한국거래소 저PBR 기업 최초 공표\n2) 영광 신규상장\n3) 포스코노조 무기한 파업 예고", {YG}),
        (" · 공모청약 : 영광, 래블업, 이에스티, 인텔리빅스", {YG}),
        ("[특징주] 영광, 코스닥 상장 첫날 26% 상승 마감(종합)", {YG}),
        ("[5% 지분] 비케이인베스트먼트 → 영광 0.88% (-5.86%p)", {YG}),
        ("#영광 기술적반등 시전 중", {YG}),
        ("영광 굴비 106% 까지 상승 나옴", {YG}),
        # 같은 글에 `한빛레이저` 가 실린다 — 그래서 `한빛` 은 단서로 못 쓴다.
        ("· 피아이이(+8.23%) TGV 검사장비 검증 부각\n· 영광(+6.53%) 엔진룸모듈·선박 패키지 부각\n· 한빛레이저(+15.16%) 2차전지·유리 기판 강세", {YG}),
        # 앞에 띄어 쓴 낱말이 오는 진짜 — 그래서 HEAD_NOUN_NAMES 에 못 넣는다.
        ("[모멘텀특징주] 오전장 영광(93.8%), 샘표(29.9%) 등 강세", {YG}),
        ("조선기자재 기업 영광(+90.6%) 상장", {YG}),
        # 뒤에 띄어 쓴 낱말이 오는 진짜 — 그래서 PREFIX_NAMES 에 못 넣는다. 회사 기사는 `영광이` · `영광은` 을 쓴다.
        ("7️⃣ 영광 공모청약\n- 조선해양 및 플랜트 기자재의 설계·제작을 주요 사업으로 영위하는 영광이 22, 23일 이틀간 공모청약을 진행함.", {YG}),
        ("코스닥 상장을 앞둔 영광이 공모가를 1만7000원으로 확정했다. 영광은 공모가를 희망 공모가 밴드 상단인 1만7000원으로 정했다고 21일 밝혔다.", {YG}),
        # 이름이 겹치는 다른 상장사는 제 코드로 간다.
        ("이에스티, 영광와이케이엠씨, 영광 등 11월 상장 주요 종목들의 실적 추정치와 밸류에이션 비교", {YKMC, YG}),
        ("✅ 영광YKMC, '글로벌 甲' ASML 차세대 High-NA EUV 핵심부품 개발·공급 \"첨단 노광장비 시장 공략 가속\"", {YKMC}),
        ("📈 영광YKMC (+25)\nASML 차세대 High-NA EUV 핵심부품 개발·공급", {YKMC}),
    ],
)
def test_yeonggwang_stock_mentions_survive(text, codes):
    assert _two(text) == codes


@pytest.mark.parametrize(
    "text",
    [
        # 스맥 ← 스맥오버 리튬 · 첫 글자가 빠진 코스맥스바이오
        "LG에너지솔루션이 스맥오버 리튬과 탄산리튬 장기 공급계약 체결",
        "\"리튬 병목 끊는다\"… 엑손 등 오일 메이저, 美 '스맥오버' 지하 대수층 집결(글로벌이코노믹)",
        "생산 효율이 높은 12열 설비추가\n\n스맥스바이오는 액상스틱 충전기를 1대에서 3대로 늘려 해당 제형의 생산능력을",
        # 삼영 ← 다른 회사 이름의 앞부분
        "(유가)전방 - 주식등의대량보유상황보고서(일반)\n보고자:삼영엔지니어링",
        "프리미어, 1000억에 삼영검사엔지니어링 인수 계약 체결 [시그널]",
        "SK오션플랜트·삼영쳄텍 중심 풍력이 상한가를 기록하며",
        # 율촌 ← 율촌산업단지 · 법무법인 율촌 · 롯데케미칼 율촌 컴파운딩 공장
        "전남 율촌산단 컴파운딩 공장에 3,000억원을 추가 투자해",
        "2027년 율촌산업단지에 하공정을 준공할 계획이다.",
        "4일 한화에어로스페이스는 전남광주 순천시 율촌산단에서 우주발사체 제조센터 순천사업장 준공식을",
        "배선영 전 여주대 총장, 서태종 법무법인 율촌 고문, 안동현 서울대 경제학부 교수,",
        "정보성 법무법인 율촌 변호사는 25일 오후 서울 송파구 소재",
        "롯데케미칼 “율촌 컴파운딩 공장 연내 준공·가동 추진…고부가 비중 지속 확대”",
        # 엑셈 ← 엔비디아 Exemplar Cloud
        "시스템을 테스트한 뒤, ‘엔비디아 엑셈플러 클라우드(Exemplar Cloud)’ 지위를 결정했다.",
        # 워트 ← 워트호그 · 워트하임 · 워트마크
        "공격으로 A-10 썬더볼트 II(일명 워트호그) 전투기 한 대가 날개 하나를 잃었고,",
        "뱁티스트 헬스 허버트 워트하임 암 연구소(Baptist Health",
        "기계를 하나 삿는디 첫 처녀작... 워트마크도 지울줄 모른다만 차차 잘될겨",
        # 핑거 ← 핑거모션(kwtok 이 키워드 줄에 코드를 박는다) · 핑거허트(끝이 잘린 글) · 일반 낱말
        "제목 : 핑거모션, 2분기 매출 97% 급감…신용손상차손에 순손실 493만 달러 *이데일리FX*\n"
        "통신 관련 서비스를 제공하는 기업이다.   핑거(163730)모션 FNGR 실적발표 2분기실적 북미AI데이터센터",
        "• 핑거모션 (FNGR) — BlueFlare Energy와 북미 AI·HPC 데이터센터 개발 계획을 추진 중.",
        "엑시나, 인텔·마벨·퀄컴 출신 스티브 핑거허트 CBO 영입… MX1 상용화 추진",
        "14일 엑시나는 반도체 업계 경력 약 25년의 스티브 핑거허트 최고사업책임자(CBO)를 선임했다고 밝혔다.\n"
        "주 목표 고객사는 클라우드 서비스 사업자다.핑거허\n\n via 디일렉",
        "새 버전의 동작이 어느 지점에서 달라졌는지 찾고, 핑거프린트(fingerprint)로 서로 다른 버그를 구분했습니다",
        "보도자료를 통해 자사의 ‘인텔리전트 핑거프린팅 마약 스크리닝 시스템(Intelligent",
        "흠...\n핑거질 하는 사람은 스탠리 드러큰밀러 같습니다.",
        "현장에는 핑거푸드와 간단한 케이터링이 준비되어 있으며",
        "레이징 케인즈 치킨 핑거스(Raising Cane‘s Chicken Fingers) 등 여러",
        "- Lilly는 $50m 현금에 징크-핑거 플랫폼, 캡시드 전달 기술 등을 확보",
        # 오텍 ← ORTEX
        "금융정보 분석업체 오텍스(ORTEX)가 집계한 엔비디아 공매도 투자자들의 이날 평가손실은",
        "로이터 통신은 오텍스 테크놀로지스 데이터를 인용해 지난 6월",
        # 대웅 ← 대웅전 · 대웅보전 · 한 채널의 해시태그
        "대웅전에서 국장차트보고 절",
        "정성이 부족합니다. 대웅전에 11명밖에 없어여.",
        "전통안료와 기법으로 재현한 「부안 내소사 대웅보전」 단청 소재 작품 24점 전시",
        "#대웅전략\n\n: 미국증시는 금리,유가 상승에 대체로 부진한 흐름.",
        # 다날 ← 띄어쓰기가 빠진 '다 날리고'
        "그사이에 많이벌고, 그걸그대로 다날리고 파산해서 빚도 생겨보고",
        "지금 더 무리해서 재산이 다날라가는 상황 vs 잃었어도 가진거라도 지키기",
    ],
)
def test_longer_words_and_other_meanings_are_not_two_char_stocks(text):
    assert _two(text) == set()


@pytest.mark.parametrize(
    "text, codes",
    [
        ("SNT홀딩스, 스맥 회계장부 열람·등사 가처분 재차 인가", {"099440"}),
        ("SNT그룹, '스맥' 경영권  기필코 확보할 터", {"099440"}),
        ("[주요주주 지분공시]최영섭, 스맥의 지분율 0.18% 확대", {"099440"}),
        ("삼전닉스가 설비투자 늘리며\nDN솔루션즈·스맥·위아공작기계 등 수혜", {"099440"}),
        ("코스맥스엔비티는 배면스틱 생산라인에 기존 5열 설비보다", {"222040"}),
        ("(유가)삼영 - 주요사항보고서(유형자산양수결정)", {"003720"}),
        ("캐패시터 필름 (전국)\n관련종목: 삼영 등", {"003720"}),
        ("아비코전자(-4.3%), 코칩(-3.5%), 삼영(-3.4%)", {"003720"}),
        ("[리포트 브리핑]삼영, '박막 커패시터 필름 모멘텀 숙성 중' 목표가 4,100원 - DS투자증권", {"003720"}),
        ("(코스닥)율촌 - 기업설명회(IR)개최", {"146060"}),
        ("[실적속보]율촌, 올해 2Q 영업이익 급증 23.2억원... 전년동기比 167%↑ (연결)", {"146060"}),
        ("자동차용 정밀강관 업체 율촌이 과거 생산성 문제로 중단했던 심리스 튜브(무계목강관) 제조에 재도전한다.", {"146060"}),
        ("▶️ 율촌, 포스코와 MOU 체결…폴란드 거점 유럽 자동차 시장 공략", {"146060"}),
        ("IT 성능관리 설루션 기업 엑셈의 고평석 대표는 26일 오전 국회", {"205100"}),
        ("위드텍/ 주식소각결정/  상세보기 \n엑셈/ 주식소각결정/  상세보기", {"205100"}),
        ("✅ [단독] 삼성·SK 신규 팹에 주문 몰렸다…‘워트’ 공장 90% 가동", {"396470"}),
        ("워트는 삼성전자와 SK하이닉스의 1차 협력사로 THC를 공급하고 있다.", {"396470"}),
        ("워트 수주공시 - 초정밀항온항습제어장치(THC) 8.6억원 (매출액대비  5.65 %", {"396470"}),
        # 위험 이름에 올렸다면 죽었을 자리 — 그래서 넷은 구절과 단서로 막았다.
        ("재무안정 신기술투자조합 제1호이며, 동 조합의 최대출자자는 주식회사 핑거입니다.", {"163730"}),
        ("금일 발간 보고서는 오텍입니다.", {"067170"}),
        ("오텍그룹, 노이리움에 냉난방·냉동 설비 공급", {"067170"}),
        ("오텍 그룹 계열사 오텍캐리어는 지난 8일 경북 구미시에 조성되는", {"067170"}),
        ("대웅그룹의 AI 의료 빅데이터 기업 다나아데이터가 검진 기반 통합 AI 건강", {"003090"}),
        ("대웅제약이 대웅테라퓨틱스, 대웅바이오와 손잡고", {"069620", "003090"}),
        ("[전자신문] 다날투자파트너스, 논증 AI 스타트업 '딥스킬'에 투자", {"064260"}),
        # 같은 이름의 여느 언급
        ("어펄마, 성호전자 계열 핑거에 세아FSI 매각 [시그널]", {"163730"}),
        ("(코스닥)핑거 - [기재정정]금전대여결정", {"163730"}),
        ("[+16.2%] 다날\n[+15.1%] 핑거\n[+10.8%] 카카오페이", {"064260", "163730"}),
        ("(코스닥)핑거스토리 - 주식등의대량보유상황보고서(약식)", {"417180"}),  # `핑거스` 를 가렸다면 죽는다
        ("[ET특징주]오텍, 구미 AIDC에 1000억원 냉동기 공급 소식에 상승세", {"067170"}),
        ("나. 피고 주식회사 대웅은 피고 주식회사 대웅제약과 공동하여", {"003090", "069620"}),
        ("[뉴시스] 대웅 '나보타', 쿠웨이트 진출…중동 7개국 출시", {"003090"}),
        ("카카오페이·헥토파이낸셜·다날이 급등하며 핀테크 섹터가", {"064260"}),
        ("다날 상한가\n\n뒤에 미투온 HNH KCP 등 따라옴", {"064260"}),
    ],
)
def test_two_char_stock_mentions_survive(text, codes):
    assert _two(text) == codes


@pytest.mark.parametrize(
    "text, codes",
    [
        # 공시 봇이 띄어 쓴 효성ITX — 지주사 효성으로 가던 자리
        ("(유가)효성 ITX - 분기보고서 (2026.09)", {"094280"}),
        ("기업명: 효성 ITX(시가총액: 1,333억) A094280\n보고서명: 분기보고서 (2026.09)", {"094280"}),
        ("발행자 : 효성 ITX\n종목 : 효성ITX(094280)", {"094280"}),
        ("효성그룹 │ 효성 ITX, SKT와 2,527억 1천만 원 공급계약→매출 확대", {"004800", "094280"}),
        # HS효성첨단소재의 옛 이름
        ("- 효성티앤씨, KCC, 금호석유, 효성첨단소재, 코오롱인더, 국도화학, 이수화학 등 다운스트림 주목", {"298020", "298050"}),
        ("탄소섬유 (전국)\n관련종목 : 효성첨단소재", {"298050"}),
        (" - [HS효성첨단소재/ 776억원(+126%QoQ)]:", {"298050"}),
        # 별칭을 안 넣은 표기는 그대로 효성이다(기사 한 편뿐이라 뺐다).
        ("효성TNC, 브라질에 미주 대륙 첫 위생용 스판덱스 생산 거점 구축", {"004800"}),
    ],
)
def test_hyosung_affiliates_written_differently_find_their_own_code(text, codes):
    assert _two(text) == codes


# ── 2026-09-25: 나노(187790) ← 띄어 쓴 합성어의 앞자리(결 ⑧) ──────────────────────────────
# 급부상 카드 3~4위에 오른 사흘 창(09-10~14)의 유령이 `나노 바나나`·`‘나노 장벽’`·`‘나노 숫자’`였다.


def _nano(text: str, extra: dict[str, str] | None = None) -> set[str]:
    match_to_code = {"나노": "187790", **(extra or {})}
    pattern, caseless = build_pattern(list(match_to_code))
    ambiguous = set(match_to_code) & AMBIGUOUS_NAMES
    return set(extract(text, pattern, match_to_code, {k: "dict" for k in match_to_code}, ambiguous, caseless))


@pytest.mark.parametrize(
    "text",
    [
        "✅ Google Pics 간략 정리\n- 나노 바나나 기반의 생성 모델의 편집 도구로의 전환",
        "65조 쏟아 팹 골조 세운 TSMC, 1.4나노 ‘나노 장벽’ 앞엔 멈춰 섰다",
        "📉 TSMC (-20)\n1.4나노 '나노 장벽'에 직면, 생산 멈춤 우려",
        "선단공정 경쟁의 축이 ‘나노 숫자’에서 ‘설계 최적화 능력’으로 이동 중",
        "현대차그룹, 경찰버스에 온도 낮춰주는 ‘나노 쿨링 필름’ 시범 적용",
        "뉴스케일파워(+15.26%), 나노 뉴클리어 에너지(+9.20%), 오클로(+4.94%) 등 美 원자력발전 관련주가",
        "제목 : 나노 디멘션, 본사 임대 조기 해지 합의…2500만 달러 순절감 예상 *이데일리FX*",
        # kwtok 태거가 박은 종목코드 주석(결 ⑦)은 건너뛰고 본다.
        "경영 사무소를 둔 기업이다.   나노(187790) 디멘션 NNDM 나다브 키드론",
    ],
)
def test_nano_as_front_of_a_spaced_compound_is_not_the_stock(text):
    assert _nano(text) == set()


@pytest.mark.parametrize(
    "text",
    [
        "✅ 나노, 신공장 기반 발전설비 시장 확대 수요 대응",
        "• 한솔제지\n• 양지사\n• 인터지스\n• 나노\n• 미래에셋증권우",
        "나노(187790) | +29.97% | 3,730원\n→ KOSDAQ 장중 상한가입니다.",
        "6. 나노 (29.97%) : 화학관련주, 시총1100억대, SCR탈질촉매사업",
        "✅️ 나노 : +30.0% 상승 중",
        "(코스닥)나노 - 반기보고서 (2026.06)",
        "· 지난 4월 16일 리포트 발간했던 SCR 촉매 기업 '나노' 입니다.",
        "[나노/소재/대기오염방지]\n제목: SCR 탈질촉매 기술 통합을 통한 대기환경 전문기업으로",
    ],
)
def test_nano_stock_mentions_survive(text):
    assert _nano(text) == {"187790"}


def test_nano_promotion_to_a_longer_name_comes_first():
    # 뒷말을 붙여 더 긴 종목명이 되면 그 종목이다. 승격 뒤에 거르므로 나노신소재는 산다.
    assert _nano("나노 신소재 강세", {"나노신소재": "121600"}) == {"121600"}


# ── 2026-09-25: 디바이스(187870) ← 무라타 사업부 이름 · GS(078930) ← 골드만삭스 출처 표기 ──────
# 이슈 #572. 같은 골드만 리포트 요약 한 편(`무라타 컨퍼런스콜 후기 … (GS)`)이 여섯 채널에 복붙돼
# 급부상 카드의 디바이스(2위)와 GS(3위)를 함께 띄웠다.


def _device(text: str) -> set[str]:
    match_to_code = {"디바이스": "187870"}
    pattern, caseless = build_pattern(list(match_to_code))
    ambiguous = {"디바이스"} & AMBIGUOUS_NAMES
    return set(extract(text, pattern, match_to_code, {"디바이스": "dict"}, ambiguous, caseless))


@pytest.mark.parametrize(
    "text",
    [
        "• BBU/AI 전원 사업은 계획대로 순항 중\n\n• 디바이스/모듈 부문의 28년 실적 개선 가시성이 높아지고 있다는 인상",
        "손실 30억 엔이 계상되었고, 디바이스 모듈은 실적이 악화되어 연간 손익분기점 달성을 목표로 하고 있습니다.",
    ],
)
def test_murata_device_module_segment_is_not_the_stock(text):
    assert _device(text) == set()


@pytest.mark.parametrize(
    "text",
    [
        "미래산업/ 단일판매ㆍ공급계약/  상세보기 \n디바이스/ 단일판매ㆍ공급계약/  상세보기 ",
        "(코스닥)디바이스 - 단일판매ㆍ공급계약체결",
        "기업명: 디바이스(시가총액: 1,238억) A187870\n보고서명: 단일판매ㆍ공급계약체결",
        "[실적속보]디바이스, 올해 2Q 매출액 233억(+153%) 영업이익 77.5억(+251%)",
        "디바이스 수주공시 - 반도체 세정장비 86.7억원 (매출액대비  10.31 %)",
        "첫 번째, 디바이스는 반도체 및 OLED 세정 장비 전문기업입니다.",
        "• 디바이스 8.05 → 6.26 (8/4)",
    ],
)
def test_device_stock_mentions_survive(text):
    assert _device(text) == {"187870"}


def _gs(text: str) -> set[str]:
    match_to_code = {"GS": "078930", "GS건설": "006360"}
    pattern, caseless = build_pattern(list(match_to_code))
    ambiguous = {"GS"} & AMBIGUOUS_NAMES
    return set(extract(text, pattern, match_to_code, {k: "dict" for k in match_to_code}, ambiguous, caseless))


@pytest.mark.parametrize(
    "text",
    [
        "무라타 컨퍼런스콜 후기 : MLCC 단기·장기 강세 및 경쟁력 재확인, Buy 유지 (GS)\n\n1. MLCC 수주 상황",
        "2026년 이후 5대 하이퍼스케일러 Capex 전망치 상향 추이 (GS)\n\n1. Capex 상향 규모",
        "· Eric Sheridan(GS) : 인프라 투자 회수 시점에 대한 질문",
        "① 가계 주식자산 = GDP 대비 급팽창 (GS)\n연말 대비 약 +15%p 뛴 것으로 GS가 추정함",
    ],
)
def test_goldman_attribution_is_not_gs(text):
    assert _gs(text) == set()


@pytest.mark.parametrize(
    "text",
    [
        "(유가)GS - 현금ㆍ현물배당결정",
        "LS / 10.2조원(+1.2%) / 20.6조원(+1.1%)\nGS / 10.3조원(-2.4%) / 4.4조원(+0.2%)",
        "GS(078930) 강세",
    ],
)
def test_gs_stock_mentions_survive(text):
    assert _gs(text) == {"078930"}


def test_gs_affiliate_survives_goldman_attribution():
    # 단서는 '승격 뒤에' 본다 — `GS 건설`은 GS건설이지 지주사 GS 가 아니라 단서와 무관하다.
    assert _gs("GS 건설 수주 전망 (GS)") == {"006360"}


# ── 2026-09-25 저녁: `(GS)` 뒤에도 남은 골드만 표기 ─────────────────────────────────────
# GS 태그 전량 863건 중 `(GS)` 가 78건을 막고 남은 785건을 다 읽어 골드만 85건을 찾았다. 여러 채널에
# 복붙된 묶음 자리를 그대로 둔다(근거는 config.US_TICKER_COLLISION 주석).


@pytest.mark.parametrize(
    "text",
    [
        "순이익 528억 (est. 303억)\n※단위 : 위안\n※est는 GS의 추정치(26.08.24)",
        "GS 8월 APAC Conviction buy list에 삼성전자 신규편입",
        "자사주 매입/소각 발표에 대한 글로벌 5대 IB(JPM, 노무라, Citi, BofA, GS)의 보고서.",
        "Sandisk 인베스터 데이 주요 포인트 (GS, 미즈호, 에버코어 종합)\n\n1. 장기 재무 목표",
        "HBM Sell side 컨센서스 (vs. GSe)\n\n1. 2026년 전망\n• GS의 HBM 출하량 성장률 전망치는",
        "GS DRAM 센티먼트 지표: 강세/약세 논쟁 지속\n• 3분기 15~20% 성장이라는 컨센서스가 GS 전망치와 부합",
        "삼성전자, 메모리 리더십과 주주환원 기대 (GS, JPM)\n\n1. 실적 부합 및 견조한 메모리 업황",
        "AI 시대(2023년 1월 이후) 통틀어 가장 낮은 수준. <차트 출처: GS, Bloomberg>",
        "한국 주주환원\n\n골드만\n\nGS는 한국 이익 성장을 올해 +350%, 2027년 +35%로 재차 상향",
        "골드만 투자의견: Buy (Conviction List) 유지\nS-Oil은 GS 아시아 커버리지 내 정유 플레이 중 하나.",
    ],
)
def test_goldman_residual_forms_are_not_gs(text):
    assert _gs(text) == set()


@pytest.mark.parametrize(
    "text",
    [
        # IB 이름을 혼자 단서로 쓰면 죽는 진짜 언급 — 국내 다이제스트에 IB 전망이 같이 실린다.
        "뱅크오브아메리카(BofA)는 하이퍼스케일러 자본지출 전망을 올렸다.\n"
        "1단계 8.4GW는 SK, GS, 네이버가 참여할 예정(SK 5GW, GS 2.4GW, 네이버 1GW)",
        "• Interactive Brokers(IBKR) +5.52% — 금융주 신고가\n• 현대해상, GS +6.28%",
        # `GS 컨퍼런스` 를 단서로 못 쓰는 까닭 — 지주사 실적 발표.
        "GS 컨퍼런스콜 주요 내용: 동해 AIDC 1.2GW",
    ],
)
def test_gs_mentions_beside_ib_names_survive(text):
    assert _gs(text) == {"078930"}


# ── 2026-09-26 주간 점검 2회차(09-20~26) ─────────────────────────────────────────────
# 사례는 그 주 코퍼스의 실제 문장이다. 근거와 전량 재현 수치는 config/stock_extraction.py 주석.

WEEK2_DICT = {
    "캐리": "313760", "DB": "012030", "제우스": "079370", "KD": "044180", "이지스": "261520",
    "선진": "136490", "오스템": "031510", "에이전트AI": "060900", "한화": "000880",
    "STX": "011810", "제이오": "418550", "삼성생명": "032830", "HDC": "012630",
    "IPARK현대산업개발": "294870", "한국콜마": "161890", "콜마홀딩스": "024720",
    "KG모빌리티": "003620", "케이카": "381970", "뉴트리": "270870", "덱스터": "206560",
    "SBS": "034120", "아시아경제": "127710", "한국경제TV": "039340", "KNN": "058400",
    "에프앤가이드": "064850", "삼성증권": "016360",
}


def _week2(text: str) -> set[str]:
    from config.stock_extraction import ALIASES

    match_to_code = dict(WEEK2_DICT)
    method = {k: "dict" for k in match_to_code}
    for alias, official in ALIASES.items():
        if official in WEEK2_DICT and alias not in match_to_code:
            match_to_code[alias] = WEEK2_DICT[official]
            method[alias] = "alias"
    pattern, caseless = build_pattern(list(match_to_code))
    ambiguous = set(match_to_code) & AMBIGUOUS_NAMES
    return set(extract(text, pattern, match_to_code, method, ambiguous, caseless))


@pytest.mark.parametrize(
    "text",
    [
        "[FI Weekly] 캐리 관점에서 본 미 국채  ▶ 미 국채, 캐리만 보면 OK",
        "미국 4.782% 한국 4.350%  차 0.432%p  일본 2.918%  캐리 청산 3.00%",
        "-유통시장: 캐리 수요 견조. 운용사 적극 순매수 유입 -회사채 금리",
        "기존 컨트롤러 겸 최고회계책임자인 리처드 C. 캐리(Richard C. Cary, 63세)의 은퇴",
        "AI 에이전트는 외부 툴 호출, DB 접근, 재추론 등 복잡한 연산 과정을 거치며",
        "▶️ 국내 게임 매출 순위(구글)  1위 제우스(컴투스, 유지) 2위 이클립스(스마일게이트, 유지)",
        "“멈출 수가 없다” 컴투스 신작 ‘제우스’ 얼마나 재밌길래…목표주가도 40% 뛰었다",
        "계획 물량의 80% 이상이 중국에서 부품을 수출해서 현지 조립하는 KD 방식으로",
        "연내 출시 예정인 [프로젝트 이지스]가 아직 베일 속에 있기에",
        ">>TSMC, 선진 패키징 검증센터 설립…AI 칩 빠른 세대교체 대응",
        "돌아온 임플란트 1위 오스템, 상반기 영업이익 두 배 '껑충'",
        "미국 증시는 혼조세로 마감했네요.  에이전트AI 시장 성장 기대감에 따른 마이크론(+5.0%)",
        "에이전트AI 흥행에 메타 뿐만 아니라 CPU관련주인 인텔/AMD도 급등",
        "약 22억 달러(한화 약 3조 원) 투자 계획 발표",
        "▶️한수위: 헝리중공업, 옛 STX대련의 역습",
        "제이오션중공업, 탱커 6척 수주 https://www.hankyung.com/",
        "이엔셀, 삼성생명공익재단과 줄기세포 배양기술 美 특허 등록",
        "인트레피드 포타시($IPI)는 4.5%, 뉴트리엔($NTR)은 4%",
        "유니트리는 신형 덱스터러스 핸드 Dex5-S 출시",
        "[SBS Biz] 고려아연, '프로젝트 크루서블' 美 환경평가 최종 통과",
        "파키스탄, 사우디 군사개입 시사 출처 : SBS | 네이버 https://naver.me/50BDJ1iY",
        "원료망·제련 기술로 뚫는다(아시아경제) https://han.gl/DpURE",
        "[한국경제TV] 대한항공, 세계 10대 항공사 선정…14개 부문 수상",
        "① 에프앤가이드 집계 기준 삼성전자의 3분기 컨센서스는 매출 204조원",
        "제목: 반도체 업종 중심으로 상승 작성자: 서정훈, 삼성증권 [입법 불확실성]",
    ],
)
def test_week2_phantoms_are_not_stocks(text):
    assert _week2(text) == set()


@pytest.mark.parametrize(
    "text, code",
    [
        ("(코스닥)캐리 - 반기보고서 (2026.06)", "313760"),
        ("[실적속보]캐리, 올해 2Q 매출액 2300만(-99%) 영업이익 -5.3억(적자지속)", "313760"),
        ("(코스닥)에이전트AI - 단일판매ㆍ공급계약체결", "060900"),
        ("18. 에이전트AI 추가상장(유상증자) 19. 코퍼스코리아", "060900"),
        ("제우스 (3,970억) +14.8% - AI 시대에 필수적인 보안 기술로 양자암호 수요 확대 전망", "079370"),
        ("한화, 美 아칸소 탄약공장 사업 구체화…방산 공급망 확대 속도", "000880"),
        ("(유가)STX - 최대주주변경 보고자:STX", "011810"),
        ("(코스닥)아시아경제 - 최대주주변경을수반하는주식양수도계약체결", "127710"),
        ("[경제] 코리아써키트, LG전자, 삼성증권, SBS, 아모텍, 티엘비", "034120"),
        ("덱스터 수주공시 - 드라마 <L(가제)> VFX 계약 85억원", "206560"),
        ("[DOC_POOL] [HDC현대산업개발] 제목: 자체도 좋고 도급도 좋고", "294870"),
        ("한국콜마홀딩스(콜마홀딩스)와 KDB인베스트먼트 컨소시엄", "024720"),
        ("케이카 상호변경(KG모빌리티플랫폼)", "381970"),
        # 매체 이름은 발행처 자리 ⑤(뒤에 띄어 쓴 낱말)를 안 탄다 — 뒤에 그 회사 소식이 온다.
        ("사들의 구조조정으로 턴어라운드 기반을 마련함. · CJ ENM과 SBS 등 주요 방송사", "034120"),
        ("SBS 기상캐스터 AI 캐릭터 도입", "034120"),
        ("YTN을 비롯해 iMBC, CJ ENM, 아시아경제 등 일부 미디어주", "127710"),
        ("20. 소룩스 상호변경(아리바이오홀딩스) 21. KNN 변경상장", "058400"),
        ("ETF 시장 확대로 최대 실적 기대…에프앤가이드 10%↑[특징주]", "064850"),
        ("[에프앤가이드(064850,KQ) / 유진투자증권 코스닥벤처팀 박종선]", "064850"),
    ],
)
def test_week2_real_mentions_survive(text, code):
    assert code in _week2(text)


# ── 증권사가 말하는 쪽으로 나온 자리 — method="house" ─────────────────────────────────
# 2026-09-28 급부상 카드의 유진투자증권 3건과, 증권사 이름 자리 전량을 읽으며 모은 실제 문장이다.
# 근거와 실측은 config/stock_extraction.py 의 HOUSE_METHOD 주석.

BROKER_DICT = {
    "유진투자증권": "001200", "미래에셋증권": "006800", "삼성증권": "016360", "키움증권": "039490",
    "NH투자증권": "005940", "현대차증권": "001500", "LS증권": "078020", "대신증권": "003540",
    "교보증권": "030610", "한양증권": "001750", "SK증권": "001510", "DB증권": "016610",
    "삼성전자": "005930", "산일전기": "062040", "한국금융지주": "071050",
}


def _broker(text: str) -> tuple[set[str], dict[str, str]]:
    """(종목 언급, 화자로만 나온 증권사 {코드: 표기})."""
    match_to_code = dict(BROKER_DICT)
    pattern, caseless = build_pattern(list(match_to_code))
    house: dict[str, str] = {}
    found = extract(text, pattern, match_to_code, {k: "dict" for k in match_to_code}, set(), caseless, house=house)
    return set(found), house


@pytest.mark.parametrize(
    "text, code",
    [
        # 2026-09-28 카드의 세 건
        ("2️⃣ 빅웨이브로보틱스 신규 상장\n- 주관사 : 유진투자증권,미래에셋증권\n- 시장구분 : 코스닥", "001200"),
        ("2️⃣ 빅웨이브로보틱스 신규 상장\n- 주관사 : 유진투자증권,미래에셋증권\n- 시장구분 : 코스닥", "006800"),
        ("🔹 증권가가 추산한 잠재 사업 규모\n유진투자증권은 UAE에서 창출될 수 있는 잠재 사업을 약 25.5조~26조원으로 추산.", "001200"),
        ("유진투자증권은 30조원 규모의 현금배당을 보통주와 우선주 각각 주당 4604원으로 환산했다. 이를 적용하면", "001200"),
        # ① 역할 머리표
        (" - 목표주가 : 78,000원(🔺14.71%)\n - 기관 : 현대차증권[하희지]\n\n📌 미스토홀딩스(081660)", "001500"),
        ("원문: 유진투자증권 「병목의 핑퐁 게임」 (2026-08-18)", "001200"),
        # ② 주어 + 분석 동사 · 목표가 조정 나열 · 나열된 주어 · 출처
        ("LS증권은 산일전기 목표주가를 25만원 → 29만원으로 16% 상향했습니다.", "078020"),
        ("하나증권은 기존 76만원에서 65만원으로, DB증권은 90만원에서 70만원으로 내렸다.", "016610"),
        ("4일 금융투자업계에 따르면 교보증권과 유진투자증권, 삼성증권은 LG이노텍이 MSCI 한국 지수에 새로 들어갈 것으로 예상했다.", "030610"),
        ("NH투자증권은 2028년 영업이익률 20% 수준을 전망\n\n✅자체 AIDC 개발", "005940"),
        # 목적격 을·를 뒤 '전망'은 그대로 화자다 — ㄹ 관형형 낱말(`적을`·`다를`)과 끝 음절이 같아도
        ("NH투자증권은 사상 최대 실적을 전망", "005940"),
        ("DB증권은 반도체 업황 강세를 전망", "016610"),
        ("3.대신증권에 따르면 2004~2025년 명절 연휴 직후 5거래일 코스피는 평균 1.34% 상승했고", "003540"),
        # ③ 속격 + 리서치 · ④ 괄호 귀속
        ("[투자] 07/21 달러, 중동 불안에 상승\n\n이 문서는 키움증권의 FICC 일일 분석 리포트로, 증권 종목 리포트가 아닙니다.", "039490"),
        ("- 두산밥캣: 대규모 관세 환입이 이끈 어닝 서프라이즈 (키움증권, BUY, 목표주가 9.6만원)", "039490"),
        ("완공 계획 중인 상황\n\n(2026.08.24 NH투자증권)", "005940"),
    ],
)
def test_brokerage_as_speaker_goes_to_house(text, code):
    found, house = _broker(text)
    assert code not in found
    assert code in house


@pytest.mark.parametrize(
    "text, code",
    [
        # 증권주 강세(2026-09-12~14 같은 날의 꼴) — 그 회사 주가 얘기다
        ("증권: 삼성증권(+8.7%), 미래에셋증권(+4.0%), 키움증권(+3.8%)", "016360"),
        ("증권주 강세 … 한국금융지주 +6%, 미래에셋증권 +5%", "006800"),
        ("#증권\n[+29.8%] SK증권\n[+14.2%] 상상인증권", "001510"),
        ("▷이에 금일 SK증권, 미래에셋증권, 대신증권, 한양증권 등 증권 테마가 하락.", "003540"),
        # 증권사 자신의 소식 — 명사형 '전망치'·'예상보다', ㄹ 받침 뒤 '전망', 자기 계획·문서
        ("키움증권이 올해 2분기 시장 전망치를 대폭 뛰어넘는 '어닝 서프라이즈'를 기록했다.", "039490"),
        ("삼성증권은 2분기 역대 최대 분기 실적을 기록했으나 예상보다 큰 인건비 증가로 컨센서스를 소폭 하회했다.", "016360"),
        ("한양증권은 곧바로 중앙그룹 익스포저의 87%를 연내 회수할 전망이라며 진화에 나섰다.", "001750"),
        # ㄹ 관형형이 '을'·'를'로 끝나는 꼴(받침 있는 줄기 `있을`·`높을`, 르 불규칙 `이를`)과
        # 증권사 사업 이름 `발행어음`(리서치의 '발행'이 아니다)
        ("키움증권은 거래대금 증가로 이익 증가 효과가 있을 전망.", "039490"),
        ("미래에셋증권은 자사주 소각으로 배당 여력이 높을 전망.", "006800"),
        ("키움증권은 올해 순이익이 1조원에 이를 전망.", "039490"),
        ("삼성증권이 발행어음 사업 확대로 수혜를 입을 전망.", "016360"),
        ("키움증권은 별도 순이익 30% 이상 환원 계획을 제시했다.", "039490"),
        ("NH투자증권이 최근 발간한 2026 지속가능통합보고서는 지난해와 비교해 분위기가 확연히 달라졌다.", "005940"),
        ("삼성증권이 9년 만에 숙원사업인 발행어음 사업에 진출한다.", "016360"),
        ("4일 삼성증권에 따르면 회사는 지난 2분기 영업이익과 당기순이익이 모두 늘었다.", "016360"),
        # 자사주 공시의 중개 증권사는 센다 — 2026-08-19 SK하이닉스 40조 공시의 이 칸이 SK증권 상한가를 불렀다
        ("취득방법 : 장내매수\n중개업자 : SK증권(SK Securities Co., Ltd.)\n결정일자 : 2026-08-19", "001510"),
        ("취득목적 : 자기주식 소각을 통한 주주가치 제고\n신탁기관 : SK증권\n\n※ 시총 : 1,096 조원", "001510"),
        # 공시·목록에서 그 회사가 주인공인 자리
        ("(유가)미래에셋증권 - 투자설명서(일괄신고)", "006800"),
        ("기업명: 대신증권(시가총액: 1조 3,084억) A003540\n보고서명: 주식소각결정", "003540"),
        # 괄호 귀속의 발행처와 그 리포트의 주인공이 한 줄에 있다 — 주인공은 산다
        ("- 미래에셋증권 (현대차증권, 상향, BUY/목표주가 4.2만원)", "006800"),
    ],
)
def test_brokerage_stock_mentions_survive(text, code):
    found, house = _broker(text)
    assert code in found
    assert code not in house


def test_paren_publisher_beside_its_subject_goes_to_house():
    found, house = _broker("- 미래에셋증권 (현대차증권, 상향, BUY/목표주가 4.2만원)")
    assert "001500" not in found and house == {"001500": "현대차증권"}


def test_one_real_spot_keeps_the_brokerage_as_a_mention():
    # 한 글에 화자 자리와 주가 자리가 같이 있으면 종목 언급이다(미장 은행과 같은 규칙).
    text = "유진투자증권은 UAE 잠재 사업을 26조원으로 추산했다.\n증권주 강세 … 유진투자증권 +5.2%"
    found, house = _broker(text)
    assert "001200" in found and house == {}


def test_other_companies_as_speakers_still_count():
    # 증권사가 아닌 회사는 제 전망을 말해도 그 회사 언급이다.
    found, house = _broker("삼성전자는 3분기 영업이익이 늘 것으로 전망했다")
    assert found == {"005930"} and house == {}


def test_extract_without_house_arg_keeps_old_signature():
    # 이벤트 추출·데일리 노트처럼 house 를 안 주는 호출은 화자 자리를 그냥 건너뛴다.
    match_to_code = dict(BROKER_DICT)
    pattern, caseless = build_pattern(list(match_to_code))
    found = extract("유진투자증권은 30조원을 4604원으로 환산했다.", pattern, match_to_code,
                    {k: "dict" for k in match_to_code}, set(), caseless)
    assert found == {}


def test_is_house_is_shared_by_both_markets():
    from config.stock_extraction import HOUSE_METHOD, is_house
    from config.us_stock_extraction import is_house as us_is_house

    assert us_is_house is is_house
    assert is_house({"stock_code": "001200", "method": HOUSE_METHOD})
    assert not is_house({"stock_code": "001200", "method": "dict"})
    assert not is_house({"stock_code": "001200", "method": "alias"})
    assert not is_house({"stock_code": "001200"})


def test_phantom_check_counts_what_the_card_counts(monkeypatch):
    # 유령 감시는 카드와 같은 언급만 센다 — 화자 행은 빼고 본다.
    import check_phantom_stocks as cp

    rows = [
        {"channel_handle": "a", "message_id": 1, "posted_at": "2026-09-26T13:23:00+09:00", "text": "유진투자증권은 … 추산",
         "telegram_message_stocks": [{"stock_code": "001200", "match_text": "유진투자증권", "method": "house"}]},
        {"channel_handle": "b", "message_id": 2, "posted_at": "2026-09-26T14:00:00+09:00", "text": "유진투자증권 +5%",
         "telegram_message_stocks": [{"stock_code": "001200", "match_text": "유진투자증권", "method": "dict"}]},
    ]
    monkeypatch.setattr(cp, "load_window_keyset", lambda *_a, **_k: rows)
    got = cp.load_mentions(None, ["001200"], "2026-09-25", "2026-09-27")
    assert [m["channel"] for m in got["001200"]] == ["b"]


# ── 2026-10-03 주간 점검 3회차(09-27~10-03) ─────────────────────────────────────────────
# 사례는 그 주(일부는 전 기간) 코퍼스의 실제 문장이다. 근거와 전량 재현 수치는 config/stock_extraction.py 주석.

WEEK3_DICT = {
    "에코프로": "086520", "에코프로에이치엔": "383310", "신세계": "004170", "신세계 I&C": "035510",
    "SK증권": "001510", "에스케이증권제11호스팩": "472230", "HRS": "036640", "CS": "065770",
    "SK": "034730", "KT": "030200", "CJ": "001040", "STX": "011810", "NICE": "034310", "GS": "078930",
    "제우스": "079370", "DL": "000210", "DMS": "068790", "대모": "317850", "넵튠": "217270",
    "오로라": "039830", "모비스": "250060", "한화": "000880", "오텍": "067170", "카카오페이": "377300",
    "웅진": "016880", "한국경제TV": "039340", "아시아경제": "127710", "YTN": "040300", "SBS": "034120",
}


def _week3(text: str) -> set[str]:
    from config.stock_extraction import ALIASES

    match_to_code = dict(WEEK3_DICT)
    method = {k: "dict" for k in match_to_code}
    for alias, official in ALIASES.items():
        if official in WEEK3_DICT and alias not in match_to_code:
            match_to_code[alias] = WEEK3_DICT[official]
            method[alias] = "alias"
    pattern, caseless = build_pattern(list(match_to_code))
    ambiguous = set(match_to_code) & AMBIGUOUS_NAMES
    return set(extract(text, pattern, match_to_code, method, ambiguous, caseless))


@pytest.mark.parametrize(
    "text",
    [
        "노보 노디스크가 Hengrui의 주 1회 경구 GLP-1/GIP 이중작용제 HRS-1596 글로벌 권리를 확보했습니다.",
        "또한 CBRS의 차세대 CS-4 플랫폼은 4Q26에 램프업되며 2배 빠른 토큰 속도를 제공",
        "인도네시아는 T-50i 22대, KT-1 20대를 운용 중으로",
        "이 사업을 이끌기 위해 Chirantan “CJ” Desai가 Meta에 합류해",
        "STX -10%, WDC -7%  도시바는 AI 데이터센터용 HDD 생산능력을 2배로 확대",
        "• 나이스 (NICE) — D.A. 데이비슨이 투자의견 ‘매수’를 유지하면서",
        "GS에 따르면 S&P 500은 연초 이후 13% 상승했지만",
        "TTA로부터 GS(Good Software) 인증 1등급을 획득",
        "국산 신작 MMORPG '제우스' 및 '이클립스' 흥행 소식 등에 상승",
        "SCL사이언스, ‘이노씰 플러스 DL’ 태국 진출 교두보 마련",
        "ITER 핵융합 플라즈마 디스럽션 완화시스템(DMS) 계측제어 공급계약",
        "AMD, ‘AI 대모’ 페이페이 리의 월드랩스 82억 달러에 인수",
        "제목 : 넵튠 인슈어런스 홀딩스, 이사회 7명으로 확대",
        "트룰리브 캐너비스(-12.17%), 틸레이 브랜즈(-5.06%), 오로라 캐나비스(-3.23%)",
        "'신차 부품 개발 못한다'...모비스 주요 협력사, 보이콧 통보",
        "차 부품서 로봇 근육으로…모비스·만도, 영토 확장 본격화",
        "<한화 임혜윤 오늘 개장전 꼭 알아야 할 5가지_9/29 Bloomberg>  ① 미·이란 합의 기대 후퇴",
        "17. 한섬: 26년 연말의 주식이 될 상인가? (한화 이진협)",
        "장기금리에도 영향을 주는 변수로 커지고 있다는 의견 (26.09.28 한화)",
        '"POSCO홀딩스, 3분기 실적 컨센서스 밑돌 전망…목표가↓"-한화 https://www.hankyung.com/article/1',
        "[아이뉴스24] 오텍캐리어, 엔비디아 검증 CDU에 AI 유지관리 결합",
        "삼성전자도 토큰으로 해외서 거래 될까…카카오페이증권·온도파이낸스 맞손",
        "과자·음료값 10월부터 줄인상…해태제과·웅진식품 가격 올린다",
        "📡 한국경제TV 특별 생방송 ON AIR 추석 이후 시장의 방향과",
        "HLB, 담관암 뚫고 상한가 직행…간암 신약은 언제? / 한국경제TV뉴스",
        "• 삼성전자 — 와이스트릿(긍정), 한국경제TV(긍정)",
        "금융위, 은행 부동산PF 신용공여 20% 제한 예고 <아시아경제> https://alie.kr/7x9IBT0",
        "英서 1871억 추가 수주…단일 전선사업 최대 '잭폿' (아시아경제 · 2026-10-02)",
        "YTN 취재 결과, 지난 21일 비무장지대 수색로 개척 임무 도중",
        "SBS 취재에 따르면 오늘(30일) 북한산국립공원 안에 있는 구천폭포 인근",
    ],
)
def test_week3_phantoms_are_not_stocks(text):
    assert _week3(text) == set()


@pytest.mark.parametrize(
    "text, code",
    [
        # 별칭이 제자리를 찾는다
        ("마이크론 뚫은 에코프로HN, 수주 2500억 쌓았다", "383310"),
        ("신세계아이앤씨, ‘메타 글래스’ 국내 총판", "035510"),
        ("메타 AI 글래스 신제품 韓 상륙…신세계I&C, 9개 모델 국내 판매 시작", "035510"),
        ("(코스닥)SK증권제11호스팩 - 반기보고서 (2026.06)", "472230"),
        # 등락률은 붙임표 뒤 숫자라도 진짜다
        ("관련 자회사 비중 높은 SK-4.4%, SK스퀘어 -4.1%", "034730"),
        ("HRS (036640) ( +3.1% ) 실리콘 고무 국산화", "036640"),
        # 같은 이름의 진짜 언급
        ("(유가)STX - 최대주주변경 보고자:STX", "011810"),
        ("2026.09.29 14:15:13 기업명: 모비스(시가총액: 980억) A250060 보고서명: 단일판매ㆍ공급계약체결", "250060"),
        ("[특징주] 모비스, 네오텍과 4.2억 스마트공장 계약…제조 AI 수주 확대", "250060"),
        ("YTN 최대주주 변경승인 취소되나…방미통위, 청문 의결", "040300"),
        ("(코스닥)아시아경제 - 주식등의대량보유상황보고서(일반)", "127710"),
        # 한화는 그룹 이름 자리 규칙만 탄다 — 리포트 제목·기사 제목·제품 귀속은 산다
        ("[한화/지주회사/통신서비스] 제목: 쪼갠 후 증가한 시가총액, 실적 개선과 주주환원 기대", "000880"),
        ("[한화, KAI 지분 15% 넘겨…기업결합심사 신청 예정] • 한화시스템이 KAI 지분을 매입", "000880"),
        ("라인메탈+LIG D&A의 지대공 JV, 레드백(한화)+대드론포탑(록히드마틴UK)", "000880"),
        ("1.9조 '한국판 미티어' 누가 품나…한화 vs 현대로템·LIG, 수주전 치열", "000880"),
        ("[관련 종목] 롯데쇼핑 | 두산밥캣 | SK | 한화", "000880"),
        ("카카오페이, 해외배송 199개국으로 넓힌다", "377300"),
        ("(유가)오텍 - 단일판매ㆍ공급계약체결", "067170"),
    ],
)
def test_week3_real_mentions_survive(text, code):
    assert code in _week3(text)


# ── 2026-10-06: 미장 레딧(RDDT) ← 게시판 레딧 이야기 ─────────────────────────────────────────
# 채널은 게시판 레딧을 남의 종목 관심을 재는 출처로 쓴다(정형 글 `미국 레딧 게시물 분석` · `레딧 관심도`). 10-05 미장 테마
# '소프트웨어'의 언급 상위 종목에 레딧이 올랐는데 최근 사흘 근거 글 8건이 전부 이 꼴이었다. 회사 자리는 남는다.
# 규칙은 config.us_stock_extraction.NEGATIVE_CONTEXT["레딧"].

@pytest.fixture(scope="module")
def us_tagger():
    import extract_telegram_us_stocks as us

    mt = us.build_dictionary()
    pattern, caseless = us.build_pattern(list(mt))
    return lambda text: set(us.extract(text, pattern, mt, caseless))


@pytest.mark.parametrize(
    "text",
    [
        "2026년 10월 4일 미국 레딧 베스트 게시물 분석\n\n🤖 NVDA / AI 반도체\n\n· 반도체만 계속 시장 주도",
        "미국 레딧 게시물 분석\n(2026년 9월 11일 00:00~06:00 기준)",
        "레딧 관심도 현황\n\n유가, 브로드컴 그리고 금",
        "레딧 관심도는 마이크론, 나이키에 집중",
        "미국 레딧 최대 관심사는 유가..;;;",
        "현시간 레딧에서 많이 언급되는 종목 및 워딩\n\n1위 유가, 2위 타코",
        "미국 최대 온라인 커뮤니티 ‘레딧’에선 ‘사이버캡이 우버를 무너트릴 수 있을까?’",
        "▸ 2,000달러 이상 가격과 스펙 타협 우려: 레딧(r/apple) 유저들은 \"2,000달러가 넘는 기기인데\"",
        "레딧 베플글 번역:\n\n한국 증시? 솔직히 지금 정상적인 시장이라고 보기 어렵다.",
        "레딧서 화제인 태국 16세 소녀 ㄷㄷ...mp4",
        "레딧에 도는짤....",
        "아모레퍼시픽: 레딧 최다(447건 net +0.33)·COSRX 기반 견조하나",
    ],
)
def test_reddit_board_is_not_rddt(us_tagger, text):
    assert "RDDT" not in us_tagger(text)


def test_reddit_board_post_keeps_the_stocks_it_talks_about(us_tagger):
    # 게시판 글이 다루는 종목은 그대로 센다 — 빠지는 건 레딧 자리 하나다.
    assert us_tagger("레딧 관심도 현황\n\n유가, 브로드컴 그리고 금") == {"AVGO"}


@pytest.mark.parametrize(
    "text",
    [
        # 등락 · 실적 · 광고 매출 · 지수 편입 · 티커 표기
        "레딧(+5.22%)은 법원이 앤트로픽에 대한 데이터 무단수집 소송에서 레딧의 계약상 주장을 계속 심리할 수 있다고 판단",
        "제목 : 레딧, 2분기 매출 8억 490만 달러 기록… 전년비 큰 폭 성장",
        "레딧은 2분기 광고 매출이 61% 성장하며 미국 광고 사업에서 높은 성장세를 보였다",
        "레딧, 상장 2년 만에 S&P500 편입 확정",
        "구글이 레딧(NYS: RDDT)과의 AI 라이선스 계약을 재협상하는 과정에서",
        # 앞 문맥이 '커뮤니티'여도 회사 소식이다 — 그래서 앞은 안 본다
        "美 온라인 커뮤니티 레딧, S&P500 편입...시간외 12% 폭등",
        # `에는` · `게시판` 은 규칙에 없다 — 둘 다 회사(주가) 이야기로 왔다
        "이번 보도가 사실이라면 레딧에는 상당한 후퇴가 될 수 있다",
        "하락 배경은 AI 모델이 레딧 게시판 트래픽을 잠식할 것이라는 우려",
        # 한 글에 게시판 자리와 회사 자리가 같이 있으면 회사 자리가 남긴다
        "레딧 관심도는 메타에 몰빵...\n[레딧(+3.0%)] S&P500 편입. 시간외 +10%",
    ],
)
def test_reddit_company_mentions_survive(us_tagger, text):
    assert "RDDT" in us_tagger(text)


# ── 2026-10-06: 대교(019680) ← 다리 이름 ─────────────────────────────────────────────────────
# 사례는 전 기간 코퍼스의 실제 문장이다. 근거와 전량 재현 수치는 config/stock_extraction.py 의 HOMONYM_CUES["대교"] 주석.


def _daegyo(text: str) -> set[str]:
    match_to_code = {"대교": "019680"}
    pattern, caseless = build_pattern(list(match_to_code))
    ambiguous = {"대교"} & AMBIGUOUS_NAMES
    return set(extract(text, pattern, match_to_code, {"대교": "dict"}, ambiguous, caseless))


@pytest.mark.parametrize(
    "text",
    [
        "우크라이나 키이우의 드니프로강을 가로지르는 북부 대교를 러시아의 S8000 반데롤 순항 미사일이 타격하는 장면",
        "북한 신의주와 중국 단둥을 잇는 신압록강대교가 조만간 개통할 것이라는 관측이 나온다. "
        "북·중 수교 기념일 개통설은 실현되지 않았지만 대교 주변 시설 정비와 차량 이동 등 준비 움직임이 관측되고 있다.",
        "러시아 하산과 북한 나선시를 잇는 '하산 두만강 대교'가 곧 개통될 예정이다.",
        "🎯 크림반도 방공망 무력화와 케르치 대교 고립 전략",
        "상하이는 도시 고속도로가 현재 정상 교통을 재개했으나 양쯔강 대교는 시속 60km의 제한 속도를 유지하고 있으며",
        "샤먼시 ‘양안 교류 12개항 조치’ 발표 중 진먼-샤먼 대교 건설 계획 밝혀",
        "* 대교 이어 목화·시범까지 … 여의도 래미안 벨트",
        "46. '해상 랜드마크' 어디 가고 '다리 없는 대교'...갈팡질팡 영일만대교 노선",
    ],
)
def test_bridges_are_not_daegyo(text):
    assert _daegyo(text) == set()


@pytest.mark.parametrize(
    "text",
    [
        "(유가)대교 - 주요사항보고서(자기주식처분결정) http://dart.fss.or.kr/api/link.jsp?rcpNo=1",
        "2026.10.06 14:52:54 기업명: 대교(시가총액: 653억) A019680 보고서명: 주요사항보고서(자기주식처분결정)",
        "[실적속보]대교, 올해 2Q 매출액 1586억(-2.4%) 영업이익 -37.2억(적자전환) (연결)",
        "- [편출] 대교(019680), 진흥기업(002780), 케어젠(214370), 외 9개",
        "28. 대교 거래정지(주식병합)",
        "대교·교원·웅진이 '시니어 학습지' 공들이는 까닭",
        "'눈높이' 대교의 반전…학원 대신 '이 사업'에 꽂혔다",
        "* MLCC 슈퍼사이클…다시 뛰는 삼성전기·삼화콘덴서\n\n* 사업 다각화 속도내는 대교\n\n* 국내 유일 기체분리막 기술로",
    ],
)
def test_daegyo_stock_mentions_survive(text):
    assert _daegyo(text) == {"019680"}


# ── 2026-10-10: SDN(099220) ← 미국 제재 명단 · 말레이시아 법인 접미사 · 다른 기술 약어 ─────────────
# 사례는 전 기간 코퍼스의 실제 문장이다. 근거와 전량 수치는 config/stock_extraction.py 의 HOMONYM_CUES["SDN"] 주석.


def _sdn(text: str) -> set[str]:
    match_to_code = {"SDN": "099220", "테크윙": "089030"}
    pattern, caseless = build_pattern(list(match_to_code))
    ambiguous = set(match_to_code) & AMBIGUOUS_NAMES
    return set(extract(text, pattern, match_to_code, {k: "dict" for k in match_to_code}, ambiguous, caseless))


@pytest.mark.parametrize(
    "text",
    [
        "미국 재무부 해외자산통제국(OFAC)도 이날 아카네 소장 등 2명을 제재 대상인 특별지정국민(SDN) 명단에추가했다.",
        "이란 금속 산업과 연계된 다수의 기업을 특별지정제재대상(SDN, Specially Designated Nationals)으로 지정했다.",
        "선박 22척과 법인 27개, 개인 6명을 제재 명단(SDN)에 올렸다.",
        "대상 기업들은 OFAC의 Specially Designated Nationals(SDN) 명단에 추가돼 미국 금융시스템 접근이 사실상 차단",
        "미 우주군의 우주 데이터 네트워크 백본(SDN-B) 사업자로 선정됐다고 발표했다.",
        "글로벌 소프트웨어 정의 네트워크(SDN)를 활용해 지연 시간을 줄이며 기업들의 AI 추론 수요를 지원",
        "취득회사 : NEXILIS MANAGEMENT MALAYSIA SDN. BHD.(말레이시아) 주요사업 : 투자업",
    ],
)
def test_sdn_sanctions_list_and_other_acronyms_are_not_the_stock(text):
    assert "099220" not in _sdn(text)


def test_sdn_bhd_mask_keeps_the_real_mention_in_the_same_message():
    text = "테크윙(089030)은 Micron Memory Malaysia SDN. BHD.와 약 106억6810만원 규모의 반도체 검사장비 공급계약 체결"
    assert _sdn(text) == {"089030"}


@pytest.mark.parametrize(
    "text",
    [
        "(코스닥)SDN - 임원ㆍ주요주주특정증권등소유상황보고서 보고자:박춘용",
        "기업명: SDN(시가총액: 412억) A099220 보고서명: 기타시장안내(관리종목지정우려종목)",
        "에스에너지 [+25.5%] 한화솔루션 [+18.0%] OCI홀딩스 [+17.4%] SDN [+12.7%] HD현대에너지솔루션 [ +8.3%]",
        "태양광: 한화솔루션>HD현대에너지솔루션>신성이엔지>한솔테크닉스>에스에너지>SDN  배터리: 셀 3사",
        "[실적속보]SDN, 3년 중 최고 매출 달성, 영업이익은 전년동기 대비 -89%",
        "△제이엠아이  △SDN  △옴니시스템  △이노인스트루먼트",
        "27. SDN 거래정지(주식병합) 28. 한울앤제주 추가상장(유상증자)",
    ],
)
def test_sdn_stock_mentions_survive(text):
    assert "099220" in _sdn(text)


# ── 2026-10-10 주간 점검 4회차(10-04~10-10) ─────────────────────────────────────────────────
# 사례는 그 주 코퍼스의 실제 문장이다. 근거와 수치는 config/stock_extraction.py 의 같은 날짜 주석.
WEEK4_DICT = {
    "카카오": "035720", "신세계": "004170", "한국전력": "015760", "솔루엠": "248070", "이녹스": "088390",
    "잉글우드랩": "950140", "바이오솔루션": "086820", "스피어": "347700", "CJ": "001040", "와이씨": "232140",
    "BGF": "027410", "BGF에코머티리얼즈": "126600", "광전자": "017900", "디바이스": "187870", "머큐리": "100590", "오로라": "039830",
    "OCI": "456040", "에프앤가이드": "064850", "한국경제TV": "039340", "YTN": "040300", "SBS": "034120",
    "아시아경제": "127710", "STX": "011810", "GS": "078930", "DB": "012030", "효성": "004800",
    "효성중공업": "298040", "두산": "000150", "두산에너빌리티": "034020", "LS": "006260",
}


def _week4(text: str) -> set[str]:
    from config.stock_extraction import ALIASES

    match_to_code = dict(WEEK4_DICT)
    method = {k: "dict" for k in match_to_code}
    for alias, official in ALIASES.items():
        if official in WEEK4_DICT and alias not in match_to_code:
            match_to_code[alias] = WEEK4_DICT[official]
            method[alias] = "alias"
    pattern, caseless = build_pattern(list(match_to_code))
    ambiguous = set(match_to_code) & AMBIGUOUS_NAMES
    return set(extract(text, pattern, match_to_code, method, ambiguous, caseless))


@pytest.mark.parametrize(
    "text",
    [
        "제작자 : 투행 텔레그램, 블로그, 카카오톡 오픈채팅방에서 '투행'을 검색해주세요.",
        "합병 법인은 Skydance Corporation으로 출범 - 신세계프라퍼티(이마트 100% 자회사)는 합병 법인에 $1bn 투자",
        "7일 부산 동래 호텔농심에서 열린 한국전력소자산업협회 전력반도체 지산학 K-포럼에서",
        "보고자:솔루엠코스메틱 http://dart.fss.or.kr/api/link.jsp?rcpNo=1",
        "이녹스리튬, 트라피구라와 2029년까지 최대 3만톤 수산화리튬 장기 마케팅 계약 체결",
        "잉글우드랩코리아 매출액 211억원(YoY -33%)으로 전분기 수준 정체",
        "이머전트 바이오솔루션스($EBS) 등 방역 물자 조달 관련 기업들의 주가가 주목받았으나",
        "제목 : 스피어엔터테인먼트, ‘오즈의 마법사’ 수요 둔화에 투자의견 하향",
        "최근 '브리쎄 레빗텅 틴트 필름'이 CJ 올리브영의 10월 '올영픽'으로 선정되며",
        "와이씨코스닥벤처일반사모투자신탁제7호 와이씨코스닥벤처일반사모투자신탁제8호",
        "인공지능(AI) 데이터센터 증설 경쟁으로 인해 광전자 부품 공급 물량이 2029년 초까지 사실상 전량 매진",
        "LG전자 - 3Q26 잠정실적: \"디바이스 수요 vs AI 신사업\" [ SK증권 박형우, 정영환 ]",
        "제목 : 애틀랜티쿠스 홀딩스, '머큐리' 상표권 2750만 달러에 매각",
        "제목 : 큐라리프, 오로라 캐너비스 인수 조건 상향…주당 5달러 상당",
        "인텔은 EIC+PIC를 통합한 OCI 칩렛으로 CPU·GPU 패키지 내부 광연결을 겨냥",
        "에프앤가이드 컨센서스는 영업이익 약 108조원·매출 약 202조원으로",
        "한국경제TV에 출연한 박세익 체슬리투자자문 대표 발언 요약",
        "→ YTN 인터뷰에서 석병훈 이화여대 교수는 한국부동산원 9월 넷째 주 자료를 근거로",
        "제도를 대폭 손볼 때가 됐다.(아시아경제, 사설) 3. 산부인과 진료받는",
        "제시된 보다 평범한 해결책은 토시바/STX가 시장 수요를 충족하기 위해 TDK의 HDD 헤드 캐파 2배 확대에",
        "다음 주 주요 실적 발표 예고: • 미국 주요 은행(C, GS, JNJ, JPM, UNH, WFC, BAC, BLK, MS 등)",
        "부채와 재정적자를 유지하면서 경제가 이를 버텨내는 상태가 지속될 것 DB 설문이 말하는 미국 부채의 미래",
    ],
)
def test_week4_phantoms_are_not_stocks(text):
    assert _week4(text) == set()


@pytest.mark.parametrize(
    "text, code",
    [
        # 별칭이 제자리를 찾는다
        ("순환매 :전력기기(효성重 -5.6%) 부진 속 LS에코에너지(+3.1%)", "298040"),
        ("📌 두산중공업 주식, 베트남 발전소 수주 확보", "034020"),
        ("제목 : BGF에코머티, 818억 규모 KNW지분 지주사에 매각", "126600"),
        ("BGF에코머티리얼즈, 자사주 공개매수·소각 소식에 12%대 급등", "126600"),
        # 같은 이름의 진짜 언급은 산다
        ("[리포트 브리핑]카카오, '밸류에이션 저감' 목표가 44,000원 - 키움증권", "035720"),
        ("인스타그램, 총 사용시간서 카카오톡 첫 추월…두 달 연속 우위", "035720"),
        ("[주요주주 지분공시]국민연금공단, 신세계의 지분율 1.38% 축소", "004170"),
        ("광소자·레이저: 빛과전자, 광전자, 우리로 광섬유·케이블: 대한광통신", "017900"),
        ("#반도체/소부장 [+16.4%] 디바이스 [+15.9%] 다원넥스뷰", "187870"),
        ("(코스닥)YTN - 기타시장안내", "040300"),
        ("KBS·YTN 등 방송사 11곳에 시정명령···\"편성위·편성규약 법적 의무\"", "040300"),
        ("정유: 후티 반군-사우디 등 교전에 WTI 90$ 재돌파(S-Oil +3.2%, GS +3.9%)", "078930"),
        ("OCI, 642억 투입…전북대와 반도체 소재 R&D 산학협력 추진", "456040"),
    ],
)
def test_week4_real_mentions_survive(text, code):
    assert code in _week4(text)


# ── 2026-10-10: 예스24(053280) ← 책 출간 홍보의 서점 구매 링크 · 공연장 ─────────────────────────────
# 사례는 전 기간 코퍼스의 실제 문장이다. 근거와 전량 수치는 config/stock_extraction.py 의 HOMONYM_CUES["예스24"] 주석.


def _yes24(text: str) -> set[str]:
    match_to_code = {"예스24": "053280", "카카오": "035720"}
    pattern, caseless = build_pattern(list(match_to_code))
    ambiguous = set(match_to_code) & AMBIGUOUS_NAMES
    return set(extract(text, pattern, match_to_code, {k: "dict" for k in match_to_code}, ambiguous, caseless))


@pytest.mark.parametrize(
    "text",
    [
        "📚책 구매와 주변에 포워딩해 주시는 것 모두 저에게 정말 큰 힘이 됩니다! 감사합니다\n\n교보문고\n"
        "https://product.kyobobook.co.kr/detail/S000221518506\n\n예스24\nhttps://m.yes24.com/goods/detail/197293320\n\n"
        "알라딘\nhttps://www.aladin.co.kr/m/mproduct.aspx",
        "🛒 [구매링크]\n교보문고 https://siglab.short.gy/kyobo\n예스24 https://siglab.short.gy/yes24\n"
        "알라딘 https://siglab.short.gy/aladin\n\n- SignalLab Research",
        "교보문고 : https://gdrb.kr/k000pa\n예스24 : https://gdrb.kr/y000pd\n알라딘 : https://gdrb.kr/a000pb",
        "아래 링크 공유드립니다.\n\n예스24: https://m.yes24.com/goods/detail/193052366\n\n"
        "알라딘: https://www.aladin.co.kr/m/mproduct.aspx?ItemId=397175707",
        "⬇️ 교보문고 ⬇️\nhttps://vo.la/gLuKdAK\n\n예스24, 알라딘, 쿠팡, 카카오 선물하기 등에서도 찾아보실 수 있습니다.",
        "네오위즈는 오는 10월 10일 오후 7시 서울 광진구 예스24 라이브홀에서 ‘MIRACLE 10.10’ 공연을 개최한다고 21일 밝혔다.",
    ],
)
def test_yes24_bookstore_links_and_venue_are_not_the_stock(text):
    assert "053280" not in _yes24(text)


@pytest.mark.parametrize(
    "text",
    [
        "(코스닥)예스24 - 반기보고서 (2026.06)\nhttp://dart.fss.or.kr/api/link.jsp?rcpNo=20260814002825",
        "(코스닥)예스24 - 단기차입금증가결정\nhttp://dart.fss.or.kr/api/link.jsp?rcpNo=20260929900899",
        "[실적속보]예스24, 3년 중 최저 매출 기록, 영업이익은 적자지속 (연결)\n\nhttp://spot.rassiro.com/rd/20260814/1007673",
        "기업명: 예스24(시가총액: 815억) A053280\n보고서명: 반기보고서 (2026.06)",
    ],
)
def test_yes24_stock_mentions_survive(text):
    assert "053280" in _yes24(text)


# ── 2026-10-15: 미장 RTX(레이시온) ← GPU · 폼팩터(FORM) ← 일반 낱말 · 이턴(ETN) ← 다른 회사 ─────────────────────
# RTX 태그 96건 중 50건이 GPU 글, FORM 36건 중 27건이 '기기 꼴'이라는 일반 낱말이었다. 10월 태그 875건을 옛 · 새 판으로
# 돌리면 RTX 152 · FORM 274 · ETN 8 이 빠지고 새로 잡히는 것은 0, 빠진 것은 모두 다른 뜻이었다.
# 규칙은 config.us_stock_extraction 의 NEGATIVE_CONTEXT · NEGATIVE_BEFORE · COMPANY_ONLY.

@pytest.mark.parametrize(
    "text",
    [
        "엔비디아 지포스 RTX 5090의 유럽 판매 가격이 5,000유로를 돌파",
        "블랙웰 기반 RTX 50 시리즈 우선 지원",
        "NVIDIA RTX PRO 5500 체크",
        "엔비디아의 신형 인공지능(AI) 칩 'RTX 프로 5500' 구매를 승인",
        "MS(+0.09%)는 엔비디아 RTX Spark를 탑재한 Surface Laptop Ultra",
        "AI 인프라 외에 RTX/DGX 스파크 PC 칩과 소프트웨어",
        "협력 범위는 데이터센터 외에 RTX·DGX 스파크 PC용 칩",
        "서피스 랩톱 울트라는 엔비디아의 RTX 계열 칩을 활용해",
        "엣지 컴퓨팅은 기존의 게이밍/RTX, 프로페셔널 비주얼라이제이션",
    ],
)
def test_rtx_gpu_is_not_raytheon(us_tagger, text):
    assert "RTX" not in us_tagger(text)


@pytest.mark.parametrize(
    "text",
    [
        "━━━ 🛡️ Defense ━━━\n• RTX: $194.44  🔺0.48%\n• Lockheed",
        "방산주 강세. 록히드마틴과 RTX(+1.9%)가 함께 올랐다",
        "RTX 26Q3 Preview: 상업용 항공 정비 수요",
        "AI 기반 공장을 짓는 Hadrian(RTX 프로그램 납기 준수율 98%)",
        "RTX Corp. 미 국방부와 패트리엇 미사일 계약",
        "RTX 10월 21일 실적 발표 예정",
        "방산주 RTX 20% 급등",
        "RTX 2026년 가이던스 상향",
        "RTX 계열사 프랫앤휘트니 엔진 결함 점검",
    ],
)
def test_raytheon_stays(us_tagger, text):
    assert "RTX" in us_tagger(text)


@pytest.mark.parametrize(
    "text",
    [
        "삼성전자의 혁신적 폼팩터가 글로벌 경쟁력을 입증",
        "제품은 E3.S, E1.S, 2.5인치 폼팩터로 출시되며",
        "온디바이스 AI 확산에 따라 안경 폼팩터의 차별적 경쟁력이 부각",
    ],
)
def test_form_factor_word_is_not_formfactor(us_tagger, text):
    assert "FORM" not in us_tagger(text)


@pytest.mark.parametrize(
    "text",
    [
        "테라다인(TER)이 프로브카드 업체인 폼팩터(FORM)에 $300M 전략적 지분 투자 결정",
        "▶️ 특징주 [폼팩터(+9.6%)] Deutsche Bank가 NVIDIA",
        "수많은 프로브 카드를 필요로 하게 됩니다. 폼팩터(FormFactor), 마이크로닉스 재팬",
    ],
)
def test_formfactor_company_stays(us_tagger, text):
    assert "FORM" in us_tagger(text)


def test_eton_pharma_is_not_eaton(us_tagger):
    assert "ETN" not in us_tagger("제목 : 이턴 파머슈티컬스, 2분기 매출 99% 급증…연간 전망치 상향")
    assert "ETN" in us_tagger("전력기기 강세. 이턴(+2.1%) · 버티브(+3.4%)")


# ── 2026-10-19: CS(065770) ← 괄호 속 약어 풀이 · 고객 응대 · 강재 표기 · 미국 회사 기사(이슈 #775) ─────────
# 사례는 전 기간 코퍼스의 실제 문장이다. 근거와 수치는 config/stock_extraction.py 의 HOMONYM_CUES["CS"] 주석.


def _cs(text: str) -> set[str]:
    match_to_code = {"CS": "065770"}
    pattern, caseless = build_pattern(list(match_to_code))
    ambiguous = set(match_to_code) & AMBIGUOUS_NAMES
    return set(extract(text, pattern, match_to_code, {"CS": "dict"}, ambiguous, caseless))


@pytest.mark.parametrize(
    "text",
    [
        "•증권업계는 AI 자본지출이 기업 이익 성장의 핵심 동력이며, 글로벌 CS)의 투자 확대가 지속되고 있다고 분석.",
        "medicube(에이피알)는 인지도 대비 광고 피로·기기 CS 불만이 부담.",
        "과거 SVB 파산, 레고랜드 사태, 크레디트스위스(CS) AT1 전액 상각 사례에서 보듯",
        "심지어 고객 센터(CS)를 두지 않아도 사용자들이 알아서 찾아옵니다.",
        "셀룰로오스 스페셜티(CS) 평균 판매 가격이 전년 동기 대비 21% 상승하며 실적을 이끌었다.",
        "계약내용 : COLUMS/HEAVT WALL DRUM(CS,SS,CLAD) 공급계약 계약상대 : JGC Fluor BC LNG",
        "제목 : CS 디스코, 2분기 매출 13% 증가한 4310만 달러…순손실 축소 *이데일리FX*",
        "제목 : 올레녹스 인더스트리즈, 비트코인 채굴업체 인수 후 2분기 매출 194% 급증 *이데일리FX* CS 디지털 벤처스 인수",
    ],
)
def test_cs_other_meanings_are_not_the_stock(text):
    assert _cs(text) == set()


@pytest.mark.parametrize(
    "text",
    [
        "알엔투테크놀로지 -5 / -17 / -11 CS -1 / -23 / -12 이노인스트루먼트 0 / 0 / -3",
        "2) 윤성에프앤씨 (29.99% / 0억) 3) CS (29.98% / 16억) 4) 비큐AI (29.93% / 30억)",
        "관련주 : 대한광통신, 기가레인, 케이엠더블유, 이노인스트루먼트, CS, 쏠리드, 우리로, RFHIC",
        "(코스닥)CS - 단일판매ㆍ공급계약체결(자율공시)",
        "CS(065770) 단일판매ㆍ공급계약체결  기간대비(%) : 5.36",
        "알멕(+15.79%) 북미 우주항공 사업 확대 · CS(+18.89%) 해외 중계기와 CCTV 사업 추진",
        "상장폐지 절차 유예 속 상한가  CS (065770) (+29.97%)",
        "49. 에스아이리소스 추가상장(유상증자) 50. CS 추가상장(유상증자)",
    ],
)
def test_cs_stock_mentions_survive(text):
    assert _cs(text) == {"065770"}


# ── 2026-10-21: 동아제약(000640)의 옛 사명 ─────────────────────────────────────────────────────
# stocks 가 새 사명으로 바뀌자 옛 표기로 적힌 지난 글 100건의 태그가 빠졌다. 근거는 config/stock_extraction.py 의 같은 날짜 주석.
DONGA_DICT = {"동아제약": "000640", "동아에스티": "170900"}


def _donga(text: str) -> set[str]:
    from config.stock_extraction import ALIASES

    match_to_code = dict(DONGA_DICT)
    method = {k: "dict" for k in match_to_code}
    for alias, official in ALIASES.items():
        if official in DONGA_DICT and alias not in match_to_code:
            match_to_code[alias] = DONGA_DICT[official]
            method[alias] = "alias"
    pattern, caseless = build_pattern(list(match_to_code))
    ambiguous = set(match_to_code) & AMBIGUOUS_NAMES
    return set(extract(text, pattern, match_to_code, method, ambiguous, caseless))


@pytest.mark.parametrize(
    "text, codes",
    [
        ("<동아쏘시오홀딩스[000640] 동아제약을 품고 다음 단계로> 다올투자증권 이지수", {"000640"}),
        ("[특징주] 동아쏘시오홀딩스, 동아제약 흡수합병에 7%대 강세", {"000640"}),
        ("(유가)동아제약 - 단일판매ㆍ공급계약체결 (자회사의 주요경영사항)", {"000640"}),
        ("이후 동아제약과 동아쏘시오홀딩스, 동아에스티에서 연구개발 전략", {"000640", "170900"}),
        ("동아쏘시오그룹, AI 신약개발 플랫폼 가동…후보물질 발굴 속도 높인다", set()),
    ],
)
def test_donga_old_name_finds_new_code(text, codes):
    assert _donga(text) == codes


# ── 2026-10-26: 미장 애보트(ABT) ← 텍사스 주지사 · 스카이댄스(SKYD) ← 다른 파라마운트(이슈 #796) ──────────────────────
# 사례는 전 기간 코퍼스의 실제 문장이다. 근거와 수치는 config/us_stock_extraction.py 머리말의 같은 날짜 절.

@pytest.mark.parametrize(
    "text",
    [
        "텍사스를 인공지능(AI) 발전의 진원지로 추켜세웠던 그렉 애보트(Greg Abbott) 텍사스 주지사가 재선 가도에서",
        "그레그 애보트 텍사스 주지사, 지역 사회 지지 확보 실패한 데이터 센터 기업 비판",
        "데이터 센터 붐에 대한 애보트 주지사의 태도 변화",
        "텍사스 Greg Abbott 주지사도 8월 3일 신규 데이터센터 건설을 일시 중단하고",
        "공화당이 상원 지키고 Abbott 텍사스 주지사 연임된다면 AI 자본지출 지속될 것",
        "1. Abbott 주지사는 9월 21일 ERCOT 감사 완료 전 데이터센터가 신청한 TCEQ 허가",
        "폴 애보트(Paul Abbott) 아멕스 GBT 최고경영자(CEO)는 “이번 이정표로",
        # '애벗'은 사전에 없다 — 대개 이 주지사다
        "그레그 애벗 텍사스 주지사는 ERCOT 계통연계 대기열에 포함된 모든 데이터센터에 대한 감사를 지시",
    ],
)
def test_texas_governor_is_not_abbott(us_tagger, text):
    assert "ABT" not in us_tagger(text)


@pytest.mark.parametrize(
    "text",
    [
        "머크(-2.62%), 브리스톨마이어스(-4.03%), 애보트(-3.42%), 보스턴사이언티픽(-4.52%)",
        "• 애보트 래버러토리스 (ABT) — 울프리서치, 투자의견 Outperform으로 상향하고 목표주가 130달러",
        "제목 : [美특징주]애보트래보라토리스, 매출 성장률 전망치 하향에 하락 *이데일리FX*",
        "▶ Abbott, 세계 최초 혈당·케톤 동시 측정 센서 Libre Duo FDA 승인",
        "Dexcom G7·Abbott Libre와의 직접 경쟁에서 차별화되나",
    ],
)
def test_abbott_company_stays(us_tagger, text):
    assert "ABT" in us_tagger(text)


@pytest.mark.parametrize(
    "text",
    [
        "• 스카이댄스 (SKYD) — 일론 머스크가 데이비드 엘리슨의 스카이댄스에 10억 달러를 투자한 것으로 세마포가 보도.",
        "[스카이댄스(-23.8%)] 수요일 배당락 이후 급락.",
        "이 날 파라마운트 320억달러 회사채 발행",
        "[美특징주]파라마운트스카이댄스, 워너브라더스 인수 마무리…주가는 하락",
        "• SKYD (-23.84%): Skydance가 Warner Bros. Discovery 인수 후 Class B 주주에게 배당한",
    ],
)
def test_skydance_and_paramount_are_skyd(us_tagger, text):
    assert "SKYD" in us_tagger(text)


@pytest.mark.parametrize(
    "text",
    [
        "파라마운트 골드 네바다는 네바다주 윈무카에 본사를 두고 있으며",
        "온폴리오 홀딩스가 파라마운트 헬륨(Paramount Helium, LLC)을 인수하기로 했던 계획을 철회",
        "SRFM (+7.14%) Skydance Air와 운항 계약 체결",
    ],
)
def test_other_paramounts_are_not_skyd(us_tagger, text):
    assert "SKYD" not in us_tagger(text)


# ── 2026-11-02: 미장 C.H. 로빈슨(CHRW) ← 맨 '로빈슨'은 사람 이름 · 도어대시 · 포티넷(이슈 #799) ────────────────────
# 사례는 전 기간 코퍼스의 실제 문장이다. 근거와 수치는 config/us_stock_extraction.py 머리말의 같은 날짜 절.

@pytest.mark.parametrize(
    "text",
    [
        "[C.H.로빈슨(-10.9%), RXO(+22.5%)] C.H.로빈슨이 RXO를 인수하는 합병",
        "제목 : [美특징주]CH로빈슨월드와이드, 급락…트럭 사고 6억달러 배상 평결 *이데일리FX*",
        "Bottom5: 레녹스 인터내셔널(-23.1%), CH 로빈슨 월드와이드(-20.8%), 버티브 홀딩스(-16.8%)",
        "제목 : [AI시그널] 로빈슨 월드와이드, 하락세 지속 및 매도 압력 강해 *이데일리FX*",
        "» RXO(+22.5%) / C.H. Robinson(-10.9%)",
        "[C.H 로빈슨(-11.1%)] 3Q26 실적은 예상을 상회했지만",
    ],
)
def test_ch_robinson_company_stays(us_tagger, text):
    assert "CHRW" in us_tagger(text)


@pytest.mark.parametrize(
    "text",
    [
        "패라지와 거리를 두는 대신 반이민 운동가 토미 로빈슨과 신생 정당 ‘Restore Britain’을",
        "린지 클랜시, 타일러 로빈슨, 션 콤스 등 주요 사건에서",
        "유엔은 로빈슨 도법을 사용해왔으나",
        "최근의 상업적 성과로 로빈슨 언맨드(Robinson Unmanned)와의 협력 기회",
    ],
)
def test_bare_robinson_is_not_chrw(us_tagger, text):
    assert "CHRW" not in us_tagger(text)


def test_doordash_and_fortinet(us_tagger):
    assert us_tagger("1. 인스타카트 (+7.83%) / 도어대시 (-6.12%)") == {"DASH"}
    assert us_tagger("크라우드스트라이크(-0.51%), 팔로알토(-1.79%), 포티넷(-5.90%) 등 사이버보안 기업들도 동반 하락") >= {"FTNT"}
    assert "FTNT" in us_tagger("*FORTINET SHARES PLUNGE 27%, SET FOR WORST DAY ON RECORD")


# ── 2026-11-09: 미장 페르미(FRMI) · 에코스타(ECHO) · 페덱스(FDX) ← 페르미 왕 · 엔리코 페르미 · 페덱스 프레이트(이슈 #808) ────
# 사례는 전 기간 코퍼스의 실제 문장이다. 근거와 수치는 config/us_stock_extraction.py 머리말의 같은 날짜 절.

@pytest.mark.parametrize(
    "text",
    [
        "현대건설 일감도 늘어날까..美 원전 파트너 페르미, 텍사스 전력 인프라 11GW→17GW로 확대",
        "전력 & AIDC: AMD와의 개발 지원 계약 소식에 페르미(+14.46%)가 폭등했고",
        "현대건설(HDEC)은 하반기 팔리세이즈, 불가리아(2차 ESC), 페르미아메리카(텐서웨이브 임대계약 체결로 EPC수주에 근접)",
        "» Fermi(+14.5%) AMD와 신용지원 계약 및 최대 650MW 전력 인프라 확장 협력 발표.",
        "1단계 임대계약 종결 - Fermi America는 Texas Project Matador의 발전용량을 기존 11GW에서 17GW로",
    ],
)
def test_fermi_company_stays(us_tagger, text):
    assert "FRMI" in us_tagger(text)


@pytest.mark.parametrize(
    "text",
    [
        "보유 자금은 총 2억 7230만 달러로 집계됐다. 페르미 왕(Fermi Wang) 암바렐라 사장 겸 최고경영자(CEO)는",
        "1987년 국민투표 이후 Caorso와 Enrico Fermi 원전을 영구정지했던 이탈리아가",
        "엔리코 페르미가 설계한 시카고 파일-1",
        "Fermilab은 CERN 과 함께",
        # 퍼미언 분지 · 퍼미언 리소시스(PR)도 '페르미안'으로 적는다. 뒤에 한글이 붙어 경계에서 빠진다.
        "에너지: 레인지 리소시스, 페르미안 리소시스, 타르가 리소시스, 엑슨모빌",
        "페르미안 분지 등에서 석유 및 천연가스 탐사와 개발 사업을 영위하고 있다.",
    ],
)
def test_other_fermis_are_not_frmi(us_tagger, text):
    assert "FRMI" not in us_tagger(text)


@pytest.mark.parametrize(
    "text",
    [
        "스페이스X(+1.22%)는 통신사인 에코스타(+1.33%)의 무선 서비스 사업부인 부스트 모바일을 인수하거나",
        "제목 : 모건스탠리, 에코스타 '비중확대' 추천…\"스페이스X 지분 할인 효과\"",
        "▶ AT&T closes $23 billion deal to acquire spectrum from Echostar",
        "• ASTS (-11.33%): 워싱턴포스트, SpaceX가 EchoStar의 Boost Mobile 인수 협상 중이라고 보도",
    ],
)
def test_echostar_is_echo(us_tagger, text):
    assert "ECHO" in us_tagger(text)


@pytest.mark.parametrize(
    "text",
    [
        "페덱스(FDX)는 실적 개선과 가이던스 상향에도 시간외 하락.",
        "제목 : [실적공시] 페덱스, 실적·가이던스 호조에도 시간외 하락",
        "📈 FedEx (+40) 매출 12% 증가, EPS 예상치 상회",
        "▶️FedEx margins decline, shares fall despite bigger than expected quarterly profit",
    ],
)
def test_fedex_company_stays(us_tagger, text):
    assert "FDX" in us_tagger(text)


@pytest.mark.parametrize(
    "text",
    [
        "제목 : 페덱스 프레이트, 독립법인 전환 후 첫 4개월 매출 33억 달러…전년比 9.2% 증가 *이데일리FX*",
        "[페덱스 프레이트(+14.9%)] 독립 상장 이후 첫 실적 발표.",
        "▶FedEx Freight forecasts quarterly earnings above estimates on improving volumes",
        "[+14.9%] (18.8B)FedEx Freight Holding Company - 화물 운송 및 물류 서비스 제공업체",
        "FEDEX FREIGHT HOLDING CO 지분 신규 편입",
    ],
)
def test_fedex_freight_is_not_fdx(us_tagger, text):
    assert "FDX" not in us_tagger(text)


def test_honorific_ssi_is_not_sea():
    # '씨'는 사전에 넣지 않았다(SCAN_IGNORE). 넣으면 사람 이름 뒤 존칭이 전부 Sea Ltd 가 된다.
    from config.us_stock_extraction import SCAN_IGNORE, US_NAMES

    assert "씨" not in US_NAMES and "SE" in SCAN_IGNORE


# ── 2026-11-16 스캔(이슈 #817): 이뮤노반트 · 혼다 · 로우스(Lowe's) ──────────────────────────────
# 사례는 코퍼스의 실제 문장이다. 근거와 수치는 config/us_stock_extraction.py 의 US_NAMES · NEGATIVE_CONTEXT · SCAN_IGNORE 주석.


@pytest.mark.parametrize(
    "text, ticker",
    [
        ("제목 : 이뮤노반트, 회계연도 2분기 순손실 9725만 달러…임상 결과 및 개발 현황 발표 *이데일리FX*", "IMVT"),
        ("한올바이오파마의 미국 파트너사인 이뮤노반트(Immunovant)는 9일(현지시간) 2분기(7~9월) 실적을", "IMVT"),
        ("• 이뮤노반트 (IMVT) — IMVT-1402 600mg이 난치성 류마티스관절염 임상에서", "IMVT"),
        ("제목 : [美특징주]혼다, 美 신규 공장 건설에 30억弗 투자…주가 약세 *이데일리FX*", "HMC"),
        ("4분기는 일회성 보상금 소멸 및 혼다 JV 등 신규 캐파 초기 가동에 따른 고정비로", "HMC"),
        ("- 일본 혼다(Honda)가 오하이오주에 30억 달러를 투입해 연산 24만 대 규모의 하이브리드 공장을", "HMC"),
        ("제목 : [美특징주]로우스, 스티펠 '매도' 하향에 약세 *이데일리FX*", "LOW"),
        ("장전 실적: 타깃(TGT), 로우스(LOW), TJX(TJX), 포니AI(PONY)", "LOW"),
        ("－ 홈디포와 로우스는 급등 후 상승 폭을 줄여 각각 약 5%, 7% 상승세를 보였습니다.", "LOW"),
        ("아마존닷컴(NAS:AMZN), 월마트(NYS:WMT), 로우스(NYS:LOW) 등 제휴 브랜드의 카드 이용자들이", "LOW"),
        ("JPMORGAN CUTS LOWE’S COMPANIES PRICE TARGET TO $252 FROM $279 ...", "LOW"),
    ],
)
def test_scan_817_companies(us_tagger, text, ticker):
    assert ticker in us_tagger(text)


@pytest.mark.parametrize(
    "text",
    [
        # Loews Corp(L) — 실적 일정표 · 티시 가문 지분 공시
        "장전 실적: 매리어트(MAR), 에르티로더(EL), 로우스(L), 템퍼스AI(TEM), 체크포인트(CHKP)",
        "제목 : 앤드류 티쉬, 로우스 지분 7.3% 보유 공시 *이데일리FX*\n총 1502만 4959주 보유…신탁 배분 등으로 지분 변동",
        "미국의 다각화된 지주회사 로우스(LOEWS CORP, L)의 지분",
        # 식료품 체인 Lowes Foods
        "로우스 푸드(Lowes Foods)를 앵커 임차인으로 둔 시설이다.",
    ],
)
def test_loews_and_lowes_foods_are_not_lowes(us_tagger, text):
    assert "LOW" not in us_tagger(text)


def test_loews_ticker_is_ignored_by_scan():
    from config.us_stock_extraction import SCAN_IGNORE, US_NAMES

    assert "L" in SCAN_IGNORE and "L" not in US_NAMES.values() and US_NAMES["로우스"] == "LOW"


# ── 2026-12-02: 한 글자 이름 원(205500) — 종목을 표기한 자리에서만 인정한다 ─────────────────────────
# 넥써쓰의 새 상호 `원` 이 사전에 들어온 날(12-01 저녁) 전 기록에 태그 82,930건이 붙었다. 유령 사례는 코퍼스의 실제 문장이고,
# 진짜 사례는 옛 이름이 적힌 실제 틀에 새 이름을 넣은 것이다. 근거와 수치는 config/stock_extraction.py 결 ⑨.

WON_DICT = {
    "원": "205500", "원익QnC": "074600", "원익IPS": "240810", "원텍": "336570", "원준": "382840",
    "SK하이닉스": "000660", "삼성전자": "005930",
}


def _won(text: str, aliases: bool = True) -> dict[str, tuple[str, str]]:
    from config.stock_extraction import ALIASES

    match_to_code = dict(WON_DICT)
    method = {k: "dict" for k in match_to_code}
    for alias, official in ALIASES.items() if aliases else ():
        if official in WON_DICT and alias not in match_to_code:
            match_to_code[alias] = WON_DICT[official]
            method[alias] = "alias"
    pattern, caseless = build_pattern(list(match_to_code))
    return extract(text, pattern, match_to_code, method, set(match_to_code) & AMBIGUOUS_NAMES, caseless)


@pytest.mark.parametrize(
    "text",
    [
        # 더 긴 낱말의 앞 글자
        "대형 원자로 4기에 맞먹는 전력",
        "해외 원정 도박으로 구속",
        "원전 4기에 맞먹는",
        "대형 원자력발전소 4기",
        "우호적인 환율과 금·구리 등 주요 원부재료 가격 안정화",
        "원문보기",
        "원화 약세",
        # 띄어 쓴 금액 단위
        "삼성전자는 3분기 매출 195조 원, 영업이익 107조4천억 원을 기록",
        "2천만 달러(약 3조2천863억 원)를 기록했다고 발표했다.",
        "예산으로 3조 9천억 원을 편성했다.",
        "1만 원대",
        # 부호 · 조사
        "매출대비(%) : 13.68\n계약금액(원) : 18 억",
        "원/달러 환율 1,377.3",
        "[달러/원 환율 하방 압력 및 예상",
        "원·달러 환율",
        "세트 원가 부담으로 이익 7% 하락",
        "단위: 원",
        "달러, 원, 엔 모두 약세",
        # 표기 자리와 닮았지만 아닌 꼴
        "#원전 #SMR",
        "#원/달러 1,400 돌파",
        "[특징주]원·달러 환율 급등에 수출주 강세",
        "[특징주]원전株, 체코 수주 기대에 강세",
        "[연합뉴스] 원, 달러 대비 약세",
        "기업명: 삼성전자(시가총액: 600조) A005930\n보고서명: 단일판매ㆍ공급계약체결\n계약금액 : 3조 원",
        "코스닥(원)",
        # 채널 태거가 낱말 머리의 이름에 코드를 끼운 꼴(2026-12-11 · kwtok 키워드 줄) — 코드 주석 뒤에 글자가 붙는다
        "센트러스에너지 LEU 원(205500)자력 우라늄농축 실적전망   ※ 본 콘텐츠는 AI가 분석",
        "프리모 브랜즈 PRMB 경영진변동 이사선임 원(205500)록캐피털",
        "본사는 조지아주 뷰퍼드에 있다.   원(205500)워터마린 ONEW 연간실적 실적공시",
        "(코스닥)원(205500)자력 관련주",
        "#원(205500)자력",
        # 주석 뒤가 조사꼴 음절이어도 같다(원가 · 원로)
        "철강 원(205500)가 부담 실적전망",
        "영화계 원(205500)로 배우 별세",
    ],
)
def test_single_char_name_is_not_counted_in_running_text(text):
    assert "205500" not in _won(text)


@pytest.mark.parametrize(
    "text",
    [
        "2026.12.01 16:07:17\n기업명: 원(시가총액: 1,318억) A205500\n보고서명: 주요사항보고서(유상증자결정)",
        "(코스닥)원 - 주식등의대량보유상황보고서(일반)\n보고자:대표이사",
        "(코스닥) 원 - [기재정정]주요사항보고서",
        "유형자산 양수 결정에 정규장 급등, 애프터마켓 하락\n\n원\n(205500)\n( -3.89% )\n장 마감 후 주주총회",
        "• 하나투어 (039130) · 여행/레저 · 4,306억\n• 원 (205500) · 게임 · 1,456억",
        "원(205500) 상장폐지 사유 해소",
        "[실적속보]원, 올해 3Q 매출액 329억(+257%) 영업이익 -47.6억(적자전환) (연결)",
        "[특징주] 원, 원스토어 합병 기대에 강세",
        "#넥써쓰 (#원) #Game\n\n본사 부산 이전!!",
        "#원 본사 부산 이전",
    ],
)
def test_single_char_name_survives_in_notation_positions(text):
    # 별칭 없이도 잡혀야 한다 — 새 이름만 적힌 글이 받는 자리다.
    assert "205500" in _won(text.replace("넥써쓰", "옛이름"), aliases=False)


@pytest.mark.parametrize(
    "text",
    [
        "원(옛 넥써쓰) 대표는 지난 19일 부산시립미술관에서 열린 지스타 2026 기자간담회에서",
        "[상호 변경 알림]\n- 넥써쓰 → 원",
        "18. 넥써쓰 실적발표",
        "[실적속보]넥써쓰, 올해 3Q 매출액 329억(+257%)",
    ],
)
def test_old_company_name_is_an_alias_of_the_renamed_stock(text):
    found = _won(text)
    assert found["205500"] == ("넥써쓰", "alias")


def test_single_char_name_in_a_schedule_list_is_the_known_miss():
    # 일정 목록 · 기사 문장은 못 받는다. 같은 자리에 금액 단위가 놓여 자리로 못 가른다(결 ⑨ 주석의 '놓칠 몫').
    assert "205500" not in _won("17. 고영 실적발표\n18. 원 실적발표\n19. 제주항공 실적발표", aliases=False)
    assert "205500" not in _won("원과 원스토어의 본사를 부산으로 이전한다고 발표했다", aliases=False)
    # 코드 주석 뒤에 조사가 붙은 꼴도 못 받는다. 받으면 태거가 끼울 `원(205500)가` · `원(205500)로`(원가 · 원로)가 같이 든다.
    assert "205500" not in _won("원(205500)은 유상증자를 결정했다고 공시했다", aliases=False)


def test_single_char_rule_leaves_longer_names_alone():
    assert set(_won("(코스닥)원익QnC - 신규시설투자등\n원익IPS, 원텍 강세")) == {"074600", "240810", "336570"}
    assert set(_won("193,200원, SK하이닉스는 1,045,000원")) == {"000660"}


def test_renamed_stock_keeps_its_old_name_in_the_real_dictionary(monkeypatch):
    import extract_telegram_stocks as ets

    stocks = [{"code": "205500", "name": "원"}, {"code": "005930", "name": "삼성전자"}]
    monkeypatch.setattr(ets, "load_all", lambda *_a, **_k: stocks)
    match_to_code, method, _ambiguous = ets.load_dictionary(None)
    assert match_to_code["원"] == "205500" and match_to_code["넥써쓰"] == "205500" and method["넥써쓰"] == "alias"


def test_us_single_char_name_keeps_the_two_sided_boundary(us_tagger):
    # 미장 짝은 일부러 다르게 둔다. 미장 사전의 한 글자 표기는 `델`(DELL) 하나이고, 홀로 서는 낱말이 아니라서 양쪽 경계만으로
    # 갈린다(config 결 ⑨ 주석의 '미장 짝'). 표기 자리 규칙을 미장에 걸면 아래 문장 속 언급을 잃는다.
    assert "DELL" in us_tagger("신고가를 가장 먼저 돌파한 게 서버 업체입니다. 델, HPE, 레노버")
    assert "DELL" in us_tagger("델(+9.32%)과 HP엔터프라이즈(+3.02%)도 강세")
    assert "DELL" in us_tagger("한편 델은 데이터센터 계획 지연으로")
    assert "DELL" not in us_tagger("신형 모델 공개")
    assert "DELL" not in us_tagger("델타항공 실적 발표")


# ── 2026-12-11: 신흥(004080) ← 뒷말을 꾸미는 일반어 `신흥 시장` · `신흥 부자` · `신흥 CSP`(이슈 #845) ─────────────
# 사례는 전 기간 코퍼스의 실제 문장이다. 근거와 수치는 config/stock_extraction.py 의 PREFIX_NAMES · HOMONYM_CUES["신흥"] 주석.


def _shinheung(text: str) -> set[str]:
    from config.stock_extraction import HEAD_NOUN_NAMES, PREFIX_NAMES

    assert "신흥" in HEAD_NOUN_NAMES and "신흥" in PREFIX_NAMES  # 실제 목록을 따른다 — 빠지면 아래가 샌다
    match_to_code = {"신흥": "004080", "대륙제관": "004780", "오파스넷": "173130"}
    pattern, caseless = build_pattern(list(match_to_code))
    ambiguous = set(match_to_code) & AMBIGUOUS_NAMES
    return set(extract(text, pattern, match_to_code, {k: "dict" for k in match_to_code}, ambiguous, caseless))


@pytest.mark.parametrize(
    "text",
    [
        # 경보가 난 창(12-04~06)의 다섯 건 가운데 셋
        "벼락부자가 되어서 그런 듯.\n신흥 부자가 올드머니 써클에 들어와서 인정받기는 쉽지 않다.",
        "작성일: 2026.04.01\n[신흥 부자 'K-에밀리'의 특성과 부의 형성 경로]\n· 최근 10년 내 금융자산 10억 원 이상을 축적한 50대 이하 부자",
        "2. 신흥 기술 및 사이버보안에 관한 정부와 산업계의 협력",
        # 전 기간에서 가장 많던 꼴
        "신흥 시장 통화가 강세를 보이고 있습니다.",
        "NVIDIA는 공급망 비용 상승분을 고객과 분담하고 있다고 설명했음. ‘신흥 클라우드 업체’ 고객에 대해서는 자금 조달 능력과",
        "- 글로벌 주식형 ETF로 대규모 자금 유입 지속 (북미 +353.4억달러, 신흥 아시아 +365.3억달러 유입)",
        "\n4) 신흥 캐리 트레이드, 엔화 충격 흡수\n올해 인기를 끌고 있는",
        "지정학적 리스크, 공급망 다변화, 신흥 생산 기지 구축으로 무역 재편이 선행되었으며",
    ],
)
def test_shinheung_before_a_spaced_word_is_not_the_stock(text):
    assert "004080" not in _shinheung(text)


@pytest.mark.parametrize(
    "text",
    [
        # 뒷말이 라틴 글자이거나 가운뎃점 · 빗금으로 이어져 뒤 자리 규칙이 못 보는 꼴 — 단서가 맡는다
        "- 다만 AI용 특수 MLCC의 공급업체 집중도가 높고, 신흥 CSP들의 자금조달 여건이 악화될 가능성은 주요 위험 요인",
        "\n신흥 AI·방산 기업은 공화당 및 정부 정책과의 연결성이 부각",
        "- 2026년 홍콩 증시는 본토 하드테크에 주도권을 내주며 글로벌/신흥/본토 시장 대비 큰 폭의 부진을 기록함",
        "높은 변동성 속에서 조정 국면을 이어감. 신흥·성장주 중심의 테크 섹터가 가장 큰 타격을 받으며",
        "유동성 위험이 금융시장 충격을 증폭시키고, 신흥·개도국의 높은 부채 부담이 경제성장을 제약할 수 있다고 지적했다.",
        "창설 70주년, 3.2만 기업 참여…신흥·미래산업 구역 마련 - 리창 “개도국과 함께 현대화”",
    ],
)
def test_shinheung_latin_or_dotted_compounds_are_not_the_stock(text):
    assert "004080" not in _shinheung(text)


@pytest.mark.parametrize(
    "text",
    [
        "(유가)신흥 - 주식소각결정\nhttp://dart.fss.or.kr/api/link.jsp?rcpNo=20261204800226",
        "(유가)신흥 - 최대주주등소유주식변동신고서\n보고자:신흥\nhttp://dart.fss.or.kr/api/link.jsp?rcpNo=1",
        '신흥(004080)\n주식 "소각" 결정\n\n소각비율 : 1.09 % (발행대비)',
        "2026.12.04 11:41:24\n기업명: 신흥(시가총액: 1,274억) A004080\n보고서명: 주식소각결정",
        "[공시] 신흥, 자사주 14억원 소각 결정\n• 보통주 100,000주 (발행주식의 1.09%)",
        "오파스넷/ 주식소각결정/  상세보기 \n신흥/ 주식소각결정/  상세보기 \n인텔리안테크/ 자기주식처분결정/  상세보기 ",
        "[주요주주 지분공시]이용익 회장, 신흥의 지분율 0.01% 축소",
        "[실적속보]신흥, 올해 2Q 영업이익 36.4억원, 전년동기比 114%↑... 영업이익률 대폭 개선 (연결)",
        "  82. 한독크린텍 - 120.9 %\n  83. 신흥 - 114.3 %\n  84. 웅진 - 106.8 %",
        "✅ 신흥(+6.62%)\n\n❗️ 52주 신고가  돌파\n\n거래대금 : 0억",
        # 이름 뒤가 줄바꿈이면 다음 줄 첫 낱말은 뒷말이 아니다
        "(몰루) 대륙제관, 신흥\n\n주말 잘 보내세요!",
        "\n신흥\n- 대량보유 보고서/  상세보기 \n\n영광\n- 대량보유 보고서/  상세보기",
    ],
)
def test_shinheung_stock_mentions_survive(text):
    assert "004080" in _shinheung(text)


def test_shinheung_cue_does_not_take_other_stocks_in_the_same_message():
    # 단서는 그 이름만 거른다. 같은 글의 다른 종목은 그대로다.
    text = "오파스넷/ 주식소각결정/ 상세보기\n\n· 신흥 CSP들의 자금조달 여건이 악화될 가능성"
    assert _shinheung(text) == {"173130"}


# ── 2026-12-20: 신원(009270) ← `신원 확인` · `신원 관리` 할 때의 신원(이슈 #872) ───────────────────────────────
# 사례는 전 기간 코퍼스의 실제 문장이다. 근거와 수치는 config/stock_extraction.py 의 PREFIX_NAMES · HOMONYM_CUES["신원"] 주석.


def _sinwon(text: str) -> set[str]:
    from config.stock_extraction import HEAD_NOUN_NAMES, PREFIX_NAMES

    assert "신원" in HEAD_NOUN_NAMES and "신원" in PREFIX_NAMES  # 실제 목록을 따른다 — 빠지면 아래가 샌다
    match_to_code = {"신원": "009270", "신흥": "004080", "나노": "187790", "현대엘리베이터": "017800", "SK하이닉스": "000660"}
    pattern, caseless = build_pattern(list(match_to_code))
    ambiguous = set(match_to_code) & AMBIGUOUS_NAMES
    return set(extract(text, pattern, match_to_code, {k: "dict" for k in match_to_code}, ambiguous, caseless))


@pytest.mark.parametrize(
    "text",
    [
        # 경보가 난 창(12-17~19)의 네 건 가운데 둘 — 따옴표와 쉼표 뒤라 앞 낱말 규칙(HEAD_NOUN_NAMES)이 못 본 자리
        "기업의 AI 에이전트 도입이 급증하면서 생기는 '신원 관리 사각지대'를 해소하기 위함",
        "별도의 업무 시스템 구축, 신원 인증 체계 마련, 금융기관과의 지급 절차 연계, 추가적인 운영인력 투입까지 동시에 필요해지고 있음.",
        # 전 기간에서 가장 많던 꼴
        "제주 무수천 인근서 또 변사체 발견…남성 시신, 신원 확인 중",
        "옥타 -8%\n\n'신원 보안'에 강점이 있는 사이버보안 기업 옥타가 실적 발표 후 주가가 하락했습니다.",
        "사건 경위. 신원 미상의 외부인이 학교 행정실에 허가 없이 들어간 뒤",
        "📉 코인원 (-10)\n고객 데이터 유출 및 피싱/신원 도용 주의 당부",
        "1. 국가 모바일 신분증을 구현한 디지털 신원인증 기업\n- 신원 확인과 접근 권한 관리를 수행하는 디지털 신원인증 기업",
        "네덜란드 보건복지체육부 장관의 비보프(Bibob, 신원 및 배경 조사) 최종 결정이 확정되지 않은 상태에서",
    ],
)
def test_sinwon_before_a_spaced_word_is_not_the_stock(text):
    assert "009270" not in _sinwon(text)


@pytest.mark.parametrize(
    "text",
    [
        # 조사가 붙었거나 쉼표 · 가운뎃점 · 괄호로 이어져 뒤 자리 규칙이 못 보는 꼴 — 단서가 맡는다
        "또한 고유한 역할, 신원, 이메일을 가진 하위 에이전트를 구성해 다단계 작업을 수행할 수 있으며",
        "포트폴리오를 보유한 글로벌 지주회사로 콘텐츠, 신원, 커머스 및 퍼포먼스 마케팅 분야에서 사업을 영위하고 있다.",
        "이는 지난달 ‘제인 도’(신원을 밝히지 않은 여성을 가리키는 가명)로 알려진 여성이 소송을 낸 데 따른 것이다.",
        "6. 신원을 확인해 보니 그 인물이 엔비디아 CEO 젠슨 황이었다는 이야기.",
        "투자자에게 이는 보안 섹터 전체가 아닌, 신원, 권한, 클라우드, 애플리케이션, 네트워크 등에서 실제 행동을 통제하는 계층의",
        "AI해킹 급증에...블록체인, 신원·권한 확인 대안될까\nhttps://www.sedaily.com/article/20100125",
        "지난 금요일, 신원이 밝혀지지 않은 한 트레이더가 오늘 만기인 엔비디아($NVDA) 행사가 160달러 콜옵션에 340만 달러를 투자했다.",
        "약 6.5억 달러를 조달했으며, 신원이 공개되지 않은 고객으로부터 15억 달러 이상의 추가 선급금을 받을 것으로 예상",
        "기업들에 디지털 시스템 업그레이드를 촉구하면서, 신원·접근 관리(IAM) 기업 옥타(NAS:OKTA)를 비롯한 주요 사이버보안주가",
        "바클레이스는 피해 유형을 기밀 데이터 유출, 통신 탈취, 신원·인증 위조, 자산 소유권 침해 네 가지로 나눴습니다.",
        "필요 이상의 민감 데이터를 돌려줄 수 있음. 신원(identity)은 누가 연결하는지만 알려줄 뿐",
    ],
)
def test_sinwon_with_josa_or_in_a_listing_of_concepts_is_not_the_stock(text):
    assert "009270" not in _sinwon(text)


@pytest.mark.parametrize(
    "text",
    [
        "(유가)신원 - 반기보고서 (2026.06)\nhttp://dart.fss.or.kr/api/link.jsp?rcpNo=1",
        "신원(009270)\n반기보고서 (2026.06)(연결)\n\n[영업이익] 76 억원",
        "2026.08.14 16:35:03\n기업명: 신원(시가총액: 1,228억) A009270\n보고서명: 반기보고서 (2026.06)",
        "[실적속보]신원, 3년 중 최고 매출 달성, 영업이익은 전년동기 대비 644%↑ (연결)",
        "신원, 창립 이래 최대 매출…17%대 급등[특징주]\nhttps://www.edaily.co.kr/news/newspath.asp",
        "[+19.1%/ 166억] 대아티아이\n[+16.2%/ 70억] 신원\n[+11.4%/ 7억] 모나용평",
        "신원 (1,427억) +16.2%\n- 2분기 역대 최대 실적 발표에 따른 긍정적 시장 반응.",
        "· 후성(+4.60%) 상반기 영업익 123%↑\n· 신원(+8.41%) 2분기 역대 최대 실적",
        "[관련 종목] 아난티 | 현대엘리베이 | 신원 | 대아티아이 | 푸른기술",
        "한국알콜/ 자기주식취득결정/  상세보기 \n신원/ 자기주식취득결정/  상세보기 \n미원상사/ 자기주식취득결정/  상세보기 ",
        "대아티아이, 현대엘리베이터, 신원, 모나용평, 비비안, 부산산업",
        # 이름 뒤가 줄바꿈이면 다음 줄 첫 낱말은 뒷말이 아니다
        "신원\n(009270)\n( -1.87% )\n시간외 일부 남북경협/ 패션/의류 테마 하락",
        # 홀로 선 `등` 은 뒷말이 아니다 — 종목을 늘어놓은 줄의 끝이다(전 기간 진짜 3건이 이 꼴)
        "재영솔루텍, TP, 대아티아이, 현대엘리베이터, 신원 등\n\n☀️모닝리포트 바로가기 : https://vo.la/o35zFbX",
        "현대엘리베이터, 신원 등 남북경협주가 강세를 보였다.",
    ],
)
def test_sinwon_stock_mentions_survive(text):
    assert "009270" in _sinwon(text)


def test_sinwon_cue_does_not_take_other_stocks_in_the_same_message():
    # 단서는 그 이름만 거른다. 같은 글의 다른 종목은 그대로다.
    text = "SK하이닉스/ 자기주식취득결정/ 상세보기\n\n· 신원을 밝히지 않은 관계자에 따르면"
    assert _sinwon(text) == {"000660"}


@pytest.mark.parametrize(
    ("text", "tail"),
    [
        ("신원 등\n", False),  # 줄 끝
        ("신원 등 남북경협주", False),  # 띄어 쓴 다음 낱말
        ("신원 등, 의류주", False),
        ("신원(009270) 등 의류주", False),  # 코드 주석 뒤
        ("신원 등급 조정", True),  # `등` 으로 시작하는 다른 낱말은 예전대로 뒷말이다
        ("신원 등록 절차", True),
        ("신원 등을 확인", True),  # 조사가 붙은 `등을` 은 그대로 뒷말로 둔다 — 진짜에서 본 적 없는 꼴이라 넓히지 않는다
        ("신원 확인", True),
        ("신원, 권한", False),
        ("신원\n확인", False),
    ],
)
def test_prefix_context_does_not_count_a_standalone_deung_as_a_tail(text, tail):
    from extract_telegram_stocks import prefix_context

    assert prefix_context(text, len("신원")) is tail


def test_standalone_deung_also_lets_the_other_prefix_names_through():
    # 같은 함수를 쓰는 나노 · 신흥도 종목을 늘어놓은 줄의 끝(`… 등`)에서는 살아난다. `신흥 등 치과주` 는 PREFIX_NAMES 주석이
    # 죽는다고 적어 둔 진짜 꼴이었다.
    assert "004080" in _sinwon("덴티움, 신흥 등 치과주 강세")
    assert "004080" not in _sinwon("신흥 시장 통화가 강세를 보이고 있습니다.")
    assert "187790" not in _sinwon("나노 소재 기업들이 강세")


# ── 2026-12-21: 선진(136490) ← `선진 시장` · `선진 원자로` · `선진 해외 사례` 할 때의 선진 ─────────────────────────────
# 사례는 전 기간 선진 태그 67건의 실제 문장이다(지어낸 문장은 그렇게 적었다). 근거와 수치는 config/stock_extraction.py 의
# PREFIX_NAMES · HOMONYM_CUES["선진"] 주석.


def _sunjin(text: str) -> set[str]:
    from config.stock_extraction import HEAD_NOUN_NAMES, PREFIX_NAMES

    assert "선진" in HEAD_NOUN_NAMES and "선진" in PREFIX_NAMES  # 실제 목록을 따른다 — 빠지면 아래가 샌다
    match_to_code = {
        "선진": "136490", "선진뷰티사이언스": "086710", "신흥": "004080", "나노": "187790", "신원": "009270",
        "대주전자재료": "078600", "하림지주": "003380",
    }
    pattern, caseless = build_pattern(list(match_to_code))
    ambiguous = set(match_to_code) & AMBIGUOUS_NAMES
    return set(extract(text, pattern, match_to_code, {k: "dict" for k in match_to_code}, ambiguous, caseless))


@pytest.mark.parametrize(
    "text",
    [
        # 10-19 아침 급부상 카드에 오른 창(10-16~18)의 두 꼴 — 콜론과 쉼표 뒤라 앞 낱말 규칙(HEAD_NOUN_NAMES)이 못 본 자리
        "구독 스트리밍 가격 인상: 선진 시장을 시작으로 신흥 시장까지 스트리밍 구독료 인상 여력 확대.",
        "• 일본 경제산업성, 선진 원자로 개발에 NEDO 자금 투입 위한 법 개정 검토",
        # 10-23 하루 다섯 채널에 복붙된 꼴
        "전환 한도 1,779만주가 공모로 모두 소진돼 불가능한 상황\n\n■ 선진 해외 사례) 대부분은 전환이 자유롭고 괴리 2% 내외",
        # 글머리표 · 화살표 · 따옴표 · 줄머리 뒤
        "- 선진 시장은 물론 이머징 마켓에 제품 판매 확대 예상",
        "🌐 하루 5% 등락한 날 33일…블룸버그, 韓에 ‘투자 불가’ 국가 분류\n\n→ 선진 지수 편입은 물 건너간 건가.",
        "· 선진 및 이머징 지역을 아우르는 해외법인의 세전 순이익이 전년 동기 대비 474.1% 증가했으며",
        "■ 주목할 뉴스\n\n- 시진핑 주석, 선진 제조업 발전 강조\n: 시진핑 주석은 16~17일 열린 '전국첨단제조업 대회'에서 선진 제조업을 계속 육성",
        "⚠️ 선진 셀 제조 기술에 대한 수출 제한 조치",
        "주식형 ETF 시장: 북미 +130.5억달러, 선진 글로벌 +115.9억달러, 총 +289.2억달러 순유입",
        "★지역별 투자 아이디어\n\n① 미국 동일, RSP \n② 선진 유럽, IEUR ",
        "확대하기 위한 '선진 원전 5GW 마스터플랜'을 공개하고 넥스트에라(NextEra), 테라파워(TerraPower)",
        '[이데일리] 두나무 찾은 10개국 정부 당국자들…"선진 디지털자산 역량 확인"',
        "선진 사회의 맥락도 모르고 \n개념도 없이 유학 보내려고 했냐?",
        # 앞이 줄바꿈 없는 공백(U+00A0)이라 앞 낱말 규칙이 못 본 자리 — 뒤는 보통 공백이다
        "기업의 가치가 시장에서 정당하게 평가받는\xa0선진 자본시장으로 도약하기 위해서는",
    ],
)
def test_sunjin_before_a_spaced_word_is_not_the_stock(text):
    assert "136490" not in _sunjin(text)


@pytest.mark.parametrize(
    "text",
    [
        # 뒷말이 가운뎃점 · 괄호로 이어져 뒤 자리 규칙이 못 보는 꼴 — 단서가 맡는다
        "- (국가) 선진·신흥 양호한 수요 속 대중동 역성장 (품목) AI IT 초강세 연장",
        "- 5~7년물 선호…장기물에도 점차 긍정적 - 美 재정위험 경계…선진·신흥국 분산 권고   [뉴욕=이데일리 성주원 특파원]",
        "주식: 국내 7.5%(1M), 미국 28.5%(1M), 선진(미국제외) 12.0%(1M), 신흥 7.0%(1M)",
    ],
)
def test_sunjin_joined_to_emerging_or_in_an_asset_table_is_not_the_stock(text):
    assert "136490" not in _sunjin(text)


@pytest.mark.parametrize(
    "text",
    [
        "(유가)선진 - 반기보고서 (2026.06)\nhttp://dart.fss.or.kr/api/link.jsp?rcpNo=1",
        "(유가)선진 - 주식등의대량보유상황보고서(일반)\n보고자:하림지주\nhttp://dart.fss.or.kr/api/link.jsp?rcpNo=1",
        "선진(136490)\n반기보고서 (2026.06)(연결)\n\n[영업이익] 434 억원",
        "2026.08.13 15:07:55\n기업명: 선진(시가총액: 2,504억) A136490\n보고서명: 반기보고서 (2026.06)",
        "[실적속보]선진, 3년 중 최고 매출 달성, 영업이익은 전년동기 대비 -2.1%↓ (연결)",
        "선진, 베트남 축산농가에 한국형 축산 운영 노하우 접목\nhttps://www.hankyung.com/article/1",
        '"돼지고기 회사가 인도엔 왜?"…선진의 \'젖소 사료\' 승부수\nhttps://www.hankyung.com/article/1',
        "📌기업분석\n📈대주전자재료(078600)\n📈선진(136490)\n📈메가스터디교육(215200)",
        "🎬대주전자재료•선진•메가스터디교육, '쏠림'이 끝나는 순간: 중소형주의 시간이 시작된다 [산업 보고서]",
        "🎖️. 선진, [AI] 배합사료와 양돈·식육을 아우르는 축산식품기업",
        "25. 선진 136490 | 한국IR협의회 한국IR협의회 기업리서치센터(AI)",
        "[선진 / 필수소비재]\n제목: 사업보고서 AI가 묻고 답하다: 선진(136490)",
        "• 선진 — (AI) 배합사료와 양돈·식육을 아우르는 축산식품기업 | 한국IR협의회",
        # 종목 분석 글의 제목 — 뒷말이 홀로 선 `분석` 이고 거기서 줄이 끝난다(전 기간 진짜 1건이 이 꼴)
        "선진 분석\n\n📝 핵심적 본문 요약\n동사는 국내 양돈·사료 업체로, 미얀마와 베트남에서 사업을 영위한다.",
    ],
)
def test_sunjin_stock_mentions_survive(text):
    assert "136490" in _sunjin(text)


def test_sunjin_rules_do_not_take_other_stocks_in_the_same_message():
    # 단서와 뒤 자리 규칙은 그 이름만 거른다. 같은 글의 다른 종목은 그대로다.
    text = "(유가)대주전자재료 - 반기보고서 (2026.06)\n\n- (국가) 선진·신흥 양호한 수요 속 대중동 역성장"
    assert _sunjin(text) == {"078600"}
    # 지어낸 문장 — 띄어 쓴 뒷말을 붙여 더 긴 종목명이 되면 그 종목이다(승격이 뒤 자리 규칙보다 먼저다).
    assert _sunjin("선진 뷰티사이언스(086710) 2분기 실적") == {"086710"}


@pytest.mark.parametrize(
    ("text", "tail"),
    [
        ("선진 분석\n\n📝 핵심적 본문 요약", False),  # 제목 — 줄이 `분석` 에서 끝난다
        ("선진 분석", False),  # 글 끝
        ("선진 분석 \n", False),  # 줄 끝 공백
        ("선진(136490) 분석\n", False),  # 코드 주석 뒤
        # 아래는 지어낸 꼴이다 — 줄이 `분석` 에서 안 끝나면 예전대로 뒷말이다
        ("선진 분석 기법을 도입", True),
        ("선진 분석가 전망", True),
        ("선진 분석을 통해", True),
        ("선진 분석: 양돈 호황", True),  # 진짜에서 본 적 없는 꼴이라 넓히지 않는다
        ("선진 시장\n", True),
    ],
)
def test_prefix_context_does_not_count_a_title_ending_in_analysis_as_a_tail(text, tail):
    from extract_telegram_stocks import prefix_context

    assert prefix_context(text, len("선진")) is tail


# ── 2026-12-11 스캔(이슈 #854): 앤트로픽 · 사노피 · 인스메드 · 토요타 · 루브릭 · 오토데스크 · 심보틱 · 애로우헤드 · 세일포인트 · 센티넬원 · 콜스 ──
# 사례는 코퍼스의 실제 문장이다. 근거와 수치는 config/us_stock_extraction.py 의 US_NAMES · NEGATIVE_CONTEXT · NEGATIVE_BEFORE 주석.


@pytest.mark.parametrize(
    "text, ticker",
    [
        ("앤트로픽, 상장 첫날 111.5달러에 거래 시작…시총 2조달러 돌파", "ANT"),
        ("- 다우 -2.2%, S&P500 -2.0%, 나스닥 -2.3%\n- 앤스로픽 +17.1%, 엔비디아 -3.3%, AMD -7.7%", "ANT"),
        ("앤트로픽(ANT.O) 주가는 상승세를 이어가며 현재 8.1% 상승했습니다.", "ANT"),
        ("1. Anthropic IPO 공모가 상향 가능성: Anthropic, 기존 희망 공모가 70~78달러의 상단인 78달러", "ANT"),
        ("제약업계 빅딜 성사…사노피, 410억달러에 인스메드 인수", "SNY"),
        ("앞서 애브비(AbbVie)는 임상3상에서 유효성을 입증했습니다. 사노피(Sanofi)와 국내 바이오기업인", "SNY"),
        ("제약업계 빅딜 성사…사노피, 410억달러에 인스메드 인수", "INSM"),
        ("🇺🇸 미국 시장 상승률 상위\n[+14.2%] (37.3B)Insmed - 희귀질환 치료제 개발 및 상업화 전문 바이오제약업체", "INSM"),
        ("도요타, 엔저·하이브리드 수요에 연간 영업이익 전망 상향", "TM"),
        ("■토요타, 미국 시장에 미니 트럭 출시", "TM"),
        ("▣ Toyota and Hyundai risk getting squeezed by 'Made in Europe' rules aimed at China (Reuters)", "TM"),
        ("일본 자동차 제조업체 토요타 자동차를 이끄는 도요다 아키오 회장의 장남이", "TM"),
        ("사이버보안 업체인 루브릭(-13.60%)은 견조한 실적에도 분기 매출", "RBRK"),
        ("[+16.4%] (24.4B)Rubrik - 데이터 보안 솔루션 제공업체", "RBRK"),
        ("장후 실적: 델(DELL), HP(HPQ), 워크데이(WDAY), 오토데스크(ADSK)", "ADSK"),
        ("테라다인(-9.96%), 심보틱(-6.12%)등 로봇 관련주는 중국 당", "SYM"),
        ("[+7.6%] (22.8B)Symbotic - 물류 자동화 솔루션 제공업체", "SYM"),
        ("◆애로우헤드 RNAi 비만약, 체중 감량 11% - 티르제파티드 단독 5% 감량 대비 우위", "ARWR"),
        ("• Novo Nordisk(ADR): $40.91 ▼0.78%\n• Arrowhead: $49.25 ▼5.29%", "ARWR"),
        ("[에로우헤드 Arrowhead] 4Q 어닝 콜 요약", "ARWR"),
        ("실적: 오토존(AZO), 시놉시스(SNPS), 룰루레몬(LULU), 세일포인트(SAIL)", "SAIL"),
        ("[+17.2%] (15.6B)SailPoint - 클라우드 기반 ID 관리 솔루션 제공업체", "SAIL"),
        ("팔로알토(PANW) +6.42%, 옥타(OKTA) +5.75%, 센티넬원(S) +2.87%", "S"),
        ("S (SentinelOne): 장 마감 후 Fiscal Q3 2027 발표", "S"),
        ("제목 : [美특징주]콜스, 연간 전망 상향·자사주 매입 재개에도 주가 약보합 *이데일리FX*\n미국 백화점 체인 콜스(KSS)는", "KSS"),
        ("어제는 11월 소비심리지수 호조 및 콜스(+19.5%), 달러트리(+11.2%) 호실적에 따른", "KSS"),
        ("두 자릿수 매출 성장과 시장 예상치를 상회하는 이익 기록. Kohl’s 3Q EPS $2.15로", "KSS"),
        ("로우스·콜스·JC페니 등도 조기 방문 고객", "KSS"),
    ],
)
def test_scan_854_companies(us_tagger, text, ticker):
    assert ticker in us_tagger(text)


@pytest.mark.parametrize(
    "text",
    [
        # 따로 상장한 도요타 계열사
        "일본에서는 도요타통상(Toyota Tsusho)과 협력해 수년간 관리해 온 고정형 배터리를",
        "□ Toyota Tsusho·Denso, SDV 소프트웨어 개발 협력 추진",
        "신규 직기 설비 3,000대가 필요하나, 도요타(Toyota Industries)의 연간 생산량은 2,000대에 불과해",
        "▶️ onsemi, Toyota Industries Corp. Agree to Collaborate on Electric Compressors for xEV",
        "시트 제조사 토요타보쇼쿠가 인도 마하라슈트라주 삼바지나가르에 약 40억루피를 투자해",
        "▶️ Toyota Boshoku, 인도에 40억루피 신규 시트·부품공장",
    ],
)
def test_toyota_group_affiliates_are_not_toyota_motor(us_tagger, text):
    assert "TM" not in us_tagger(text)


@pytest.mark.parametrize(
    "text",
    [
        # 호주 슈퍼마켓 체인 콜스(Coles)
        "구다이글로벌 '조선미녀', 호주 대형마트 콜스 입점",
        "조선미녀, K-뷰티 최초 호주 콜스 800개 매장 입점",
        "토니모리가 대형 슈퍼마켓 콜스 800개점과 종합 할인점 케이마트 300개점",
        "한국 화장품 브랜드 최초로 호주 대표 유통체인 콜스(Coles) 전국 800개 매장에 입점",
        "구다이글로벌, 日·美 이어 호주 법인…콜스 850곳 입점",
        "콴타스, 콜스, 울워스, 텔스트라에 이어 최근 버닝스까지",
        # 바클레이즈 애널리스트 사이먼 콜스
        "19일(현지시간) 바클레이즈의 사이먼 콜스 연구원은 보고서에서 SK하이닉스의",
        "애널리스트 사이먼 콜스(Simon Coles)는 미국의 전공정(front-end) 제조 환경이",
        '콜스 연구원은 "SK하이닉스는 시가총액의 약 15%를 환원하면서도 향후 수년간 생산능력 확대를',
    ],
)
def test_coles_is_not_kohls(us_tagger, text):
    assert "KSS" not in us_tagger(text)


def test_scan_854_tickers_are_not_matching_keys():
    # 티커는 매칭 키로 안 넣었다 — S 는 한 글자, TM 은 상표 표시, ANT 는 앤트그룹의 약칭이기도 하다.
    from config.us_stock_extraction import US_NAMES

    assert not {"S", "TM", "ANT", "KSS", "SYM", "SAIL"} & set(US_NAMES)


# ── 2026-12-14 스캔(이슈 #860): 모덱서스(옛 모딘) ──
# 사례는 코퍼스의 실제 문장이다. 근거와 수치는 config/us_stock_extraction.py 의 US_NAMES 주석.


@pytest.mark.parametrize(
    "text",
    [
        "[1보] 삼성전자, 미국 데이터센터 냉각업체 모덱서스 19조원에 지분 100% 인수",
        "모덱서스(MOD) | +22.70% 삼성전자가 미국 데이터센터",
        "상승 종목\n• 모덱서스 솔루션스 +54.91%\n• 리게티 컴퓨팅 +7.96%",
        "*SAMSUNG TO BUY FULL STAKE IN MODEXUS SOLUTIONS FOR $14.46B",
        # 정식 이름을 붙여 쓴 꼴
        "데이터센터 냉각업체 모덱서스솔루션스(+32.6%)는 삼성전자의 약 150억 달러 인수 막바지 협상 보도에",
        "삼성전자[005930]가 미국 모덱서스솔루션을 144억6천만달러에 인수하기로 했다.",
        "📈 모딘매뉴팩처링 (+50) 미국 데이터센터 냉각업체 인수 추진",
        # 2026-11 사명 변경 전 이름
        "제목 : 모딘 매뉴팩처링, 1분기 순매출 28% 증가한 8억 7410만 달러 기록",
        "냉각설비 관련 모딘(-21.43%)도 급락.",
        "[차선호주] Modine Manufacturing(MOD) | 현재가 $190.7",
    ],
)
def test_modexus_and_its_old_name_are_mod(us_tagger, text):
    assert "MOD" in us_tagger(text)


@pytest.mark.parametrize(
    "text",
    [
        # 모딘의 자동차 열관리 사업부를 인수한 젠섬(THRM) 기사
        "제목 : 젠섬, 3분기 매출 4억 510만 달러·적자 전환…모다인 사업부 인수 반영해 연간 전망치 상향",
        # 티커와 글자만 같은 다른 낱말
        "커리어 전반에 걸쳐 영국 국방부(MOD), 주요 방산 계약업체, 정부",
        "LSI, MOD 합병(12월)으로 상사 부진을 레저/AM 부문 성장(+130억원)으로 상쇄",
    ],
)
def test_other_mods_are_not_modexus(us_tagger, text):
    assert "MOD" not in us_tagger(text)


# ── 2026-12-21 스캔(이슈 #875): 자빌 · 트럼프 미디어 ──
# 사례는 코퍼스의 실제 문장이다(따로 적은 한 줄만 지어낸 것). 근거와 수치는 config/us_stock_extraction.py 의 US_NAMES 주석.


@pytest.mark.parametrize(
    "text",
    [
        '제목 : [美특징주]자빌, 상승…UBS "AI 지출 수혜주" 투자의견 상향',
        "- 자빌(+21.0%)은 FY27 데이터센터 AI 인프라 매출 92% 증가 전망에 급등, 코어위브",
        "오라클($ORCL), 자빌($JBL) 등 AI 인프라 관련주도 강세.",
        "» Jabil(-10.0%)\n실적과 FY27 가이던스 모두 예상 상회하고 AI 수요 가속도 강조했지",
        "11위: JABIL INC (2.98%)\n12위: ADVANCED MICRO DEVICES INC",
        # 표기가 갈리는 두 꼴
        "JBL · 제이빌 | +19.53% (09:32 ET 개장 직후)",
        "미, 중 반도체 협력 기대와 재빌 실적, 마이크론 공급계약에 AI 관련주 반등",
    ],
)
def test_jabil_spellings_are_jbl(us_tagger, text):
    assert "JBL" in us_tagger(text)


@pytest.mark.parametrize(
    "text",
    [
        # 삼성전자 자회사 하만의 오디오 상표
        "삼성 JBL 창립 80주년…최대 48% 할인 기획전",
        "하만 JBL, 블루투스 스피커 ‘익스트림 5’ 출시",
        "라이프스타일 부문: 창립 80주년을 맞이한 JBL 중심으로 포터블 스피커 판매 호조를 기록 중",
        # 티커만 적은 시세판 줄은 놓친다 — 위 상표와 가를 수 없어 티커를 키로 안 넣었다
        "High 3: JBL (20.99%), CIEN (13.68%), P (11.88%)",
        # 이름 두 글자가 다른 낱말 안에 든 자리
        "1(성분명 자빌루진 알마데노렙벡)’의",
        "역삼동 프라자빌딩 등 보유 부동산 3곳의",
    ],
)
def test_jbl_brand_and_lookalikes_are_not_jabil(us_tagger, text):
    assert "JBL" not in us_tagger(text)


@pytest.mark.parametrize(
    "text",
    [
        "제목 : 트럼프 미디어, 가상자산 평가손에 2억달러 적자…주가 8% 하락",
        "트럼프 관련주는 약세를 보이며 트럼프미디어가 24.5%, 테슬라가 3.3% 하락했습니다.",
        "트루스소셜 운영업체 '트럼프 미디어 & 테크놀로지 그룹'(DJT)은 이 서비스 이용료로 월 10만달러",
        "» Trump Media(-8.0%)\n암호화폐 등 디지털자산 가치 하락 영향으로",
        "TRUMP MEDIA SHAREHOLDERS APPROVE MERGER WITH NUCLEAR FUSION COMPANY",
        # 정식 이름을 붙여 쓴 꼴
        "98.8%\n트럼프미디어앤테크놀로지(DJT)가 핵융합",
        "‘정보 장사’ 소송. 트럼프미디어앤드테크놀로지그룹(TMTG)는 이달 ‘트루스 API’ 서비스를 출시하고",
    ],
)
def test_trump_media_spellings_are_djt(us_tagger, text):
    assert "DJT" in us_tagger(text)


@pytest.mark.parametrize(
    "text",
    [
        # 트럼프 대통령이 글 끝에 적는 서명
        "이 문제에 관심을 가져주셔서 감사합니다!\n\nPresident DJT",
        '하지만 무슨 일이 있었나요? "미국을 다시 위대하게!" 대통령 DJT',
        # 대통령 게시물의 출처로 불린 트루스소셜
        "- 트럼프 대통령은 트루스소셜에 올린 글에서 푸틴 러시아 대통령이",
        "트럼프는 토요일 트루스 소셜(Truth Social) 게시물에서 자신이",
        # 지어낸 문장 — 앞에 글자가 붙으면 회사 이름이 아니다
        "친트럼프 미디어로 꼽히는 방송사",
    ],
)
def test_signature_and_truth_social_are_not_djt(us_tagger, text):
    assert "DJT" not in us_tagger(text)


def test_scan_875_tickers_are_not_matching_keys():
    # JBL 은 하만의 오디오 상표이고 DJT 는 대통령의 서명이다. 트루스소셜은 게시물의 출처로 불린다.
    from config.us_stock_extraction import US_NAMES

    assert not {"JBL", "DJT", "TMTG", "트루스소셜", "트루스 소셜", "Truth Social"} & set(US_NAMES)


def test_scan_875_themes():
    from config.us_stock_themes import US_THEMES

    assert "JBL" in US_THEMES["AI 인프라·클라우드"]
    assert "DJT" in US_THEMES["가상자산"]
    # 앤트로픽은 시세 이력이 짧아 맨 뒤에 둔다(US_THEMES 주석). 자빌을 그 앞에 넣었다.
    assert US_THEMES["AI 인프라·클라우드"][-1] == "ANT"


# ── 2026-12-28 스캔(이슈 #882): 바이오젠을 받고 무디스는 뺐다 ──
# 사례는 코퍼스의 실제 문장이다. 근거와 수치는 config/us_stock_extraction.py 의 머리말 · US_NAMES · SCAN_IGNORE 주석.


@pytest.mark.parametrize(
    "text",
    [
        "제목 : [美특징주]바이오젠, 호실적·연간 이익 전망치 상향에 주가 강세 *이데일리FX*",
        "가상자산 관련주는 급락한 반면, 루푸스 치료제 임상 3상을 충족한 바이오젠(+18.71%)은 급등했습니다.",
        "에자이와 바이오젠이 공동개발한 알츠하이머병 신약 ‘레켐비SC' 가 중국 규제당국으로부터도 승인을 받았습니다.",
        "비자(NYS:V), 마스터카드(NYS:MA), 바이오젠(NAS:BIIB) 등 9개 종목이 포함된다.",
        "올해 적용영역을 넓혀가며 GSK, 바이오젠(Biogen), 노바티스(Novartis)를 포함한 글로벌 회사 4곳과 계약을 체결했습니다.",
        # 한글 없이 영문으로만 적은 꼴
        "▶ Biogen, Leqembi 글로벌 매출 $184mn. +15% YoY 증가 (+1.76%)",
        "-BIOGEN (+18.71%)\n-PALO ALTO NETWORKS INC (+14.17%)",
    ],
)
def test_biogen_spellings_are_biib(us_tagger, text):
    assert "BIIB" in us_tagger(text)


@pytest.mark.parametrize(
    "text",
    [
        # 국내 상장사 원바이오젠(307280) · 인바이오젠(101140) — 앞 글자 경계에서 빠진다
        "(코스닥)원바이오젠 - 현금ㆍ현물배당결정",
        "[실적속보]인바이오젠, 올해 2Q 매출액 15.1억(-18%) 영업이익 -9.2억(적자지속) (개별)",
        # 이름이 다른 회사 이름 안에 든 자리
        "네리드로네이트는 이탈리아 아비오젠 파마(Abiogen Pharma S.p.A.)가 개발한 차별화된 비스",
        "유통·뷰티: Giant Biogene(02367), Focus Technology",
        # 티커만 적은 줄은 놓친다 — 티커는 키로 안 넣었다(config 머리말의 bare 토큰 원칙). 약 번호(BIIB080)도 티커가 아니다
        "High 3: BIIB (18.71%), FFIV (18.14%), PANW (14.17%)",
        "디라너센(BIIB080)은 타우 ASO 기전으로, 잇단 타우 약물의 실패 속에서",
    ],
)
def test_biogen_lookalikes_and_bare_ticker_are_not_biib(us_tagger, text):
    assert "BIIB" not in us_tagger(text)


@pytest.mark.parametrize(
    "text",
    [
        "[미국 특징주] 무디스, GM 신용등급 전망 '긍정적'으로 상향",
        "무디스 마크 잔디, 2028년경 AI가 일자리 증가를 저해할 수 있다고 경고 (AI could be taking away job growth by 2028, said Moody’s Mark Zandi)",
        '무디스·한신평 "신용등급, 반도체 등 상향 우위…고금리 등에 업종별 격차"',
    ],
)
def test_moodys_the_rating_agency_is_not_a_stock_mention(us_tagger, text):
    assert "MCO" not in us_tagger(text)


def test_scan_882_dictionary_and_themes():
    from config.us_stock_extraction import RESEARCH_HOUSES, SCAN_IGNORE, US_NAMES
    from config.us_stock_themes import US_THEMES

    assert US_NAMES["바이오젠"] == "BIIB" and US_NAMES["Biogen"] == "BIIB"
    assert "BIIB" not in US_NAMES  # 티커는 키가 아니다
    # 무디스는 등급을 매기는 쪽이라 사전에도 은행 화자 목록에도 없다. 무시 목록에 이유를 적어 둬야 다음 주에 다시 안 올라온다.
    assert "MCO" in SCAN_IGNORE
    assert "MCO" not in set(US_NAMES.values()) and "MCO" not in RESEARCH_HOUSES
    assert "BIIB" in US_THEMES["바이오·헬스케어"]


# ── 2026-12-21: 한화(000880) ← 제목 뒤 증권사 표기 `<…> 한화 임혜윤` · 원화 환산 `(한화 8조 원대)`(이슈 #877) ─────────
# 사례는 전 기간 한화 태그 2,005건의 실제 문장이다(지어낸 문장은 그렇게 적었다). 근거와 수치는 config/stock_extraction.py 의
# HOUSE_GROUP_NAMES · NOT_MENTION_PATTERNS 주석.

HANWHA_DICT = {"한화": "000880", "한화오션": "042660", "DB": "012030", "HD현대": "267250", "LG": "003550", "SK": "034730"}


def _hanwha(text: str) -> set[str]:
    from config.stock_extraction import HOUSE_GROUP_NAMES

    assert {"한화", "DB"} <= HOUSE_GROUP_NAMES  # 실제 목록을 따른다 — 빠지면 아래가 샌다
    match_to_code = dict(HANWHA_DICT)
    pattern, caseless = build_pattern(list(match_to_code))
    ambiguous = set(match_to_code) & AMBIGUOUS_NAMES
    return set(extract(text, pattern, match_to_code, {k: "dict" for k in match_to_code}, ambiguous, caseless))


@pytest.mark.parametrize(
    "text",
    [
        # 12-21 저녁 급부상 1위 한화의 창에 든 글 — 한 줄 요약에 이 글의 첫 꼭지가 섞여 나갔다
        "<오늘 개장전 꼭 알아야 할 5가지_12/21 Bloomberg> 한화 임혜윤\n\n① 美 상원 대중국 AI칩 수출통제 강화 법안 통과\n- 미국 상원이",
        # 같은 채널의 옛 제목 꼴(07-19~08-19)
        "<오늘 개장전 꼭 알아야할 5가지_7/20 Bloomberg> 한화 임혜윤\n\n1) 미국 반도체주 약세장?\n반도체 주식은 AI에 대한 수요에 힘입어",
        # 글이 그 줄에서 끝나도 같다(지어낸 문장)
        "<오늘 개장전 꼭 알아야 할 5가지_12/22 Bloomberg> 한화 임혜윤",
    ],
)
def test_hanwha_after_a_closed_title_with_an_analyst_name_is_the_brokerage(text):
    assert "000880" not in _hanwha(text)


@pytest.mark.parametrize(
    "text",
    [
        # 여는 괄호 + 원화 금액
        "트레이더트레이터(TraderTraitor) 그룹이 바이낸스 해킹으로 60억 달러 이상(한화 8조 원대)을 탈취했으며, 국내 금융권 37개사 연쇄 해킹으로",
        "발언한 뒤 비트코인 가격이 다시 8만달러(한화 약1억1038만원) 아래로 떨어졌다.",
        "신규 해외 브랜드 1000개를 도입하고 관련 매출 100억 위안(한화 2조 1010억 원)을 달성한다는 목표를 제시",
        "당사 사업 금액은 TWD 7,399,970,156과 EUR 13,774,980 (한화 3,585억원, VAT 포함) 입니다.",
        # `한화로` + 환산
        "엔비디아가 전력 인프라 개발업체 랜시엄에 최대 30억 달러, 한화로 약 4조2천억원을 투자한다고 보도했다.",
        "회계상 손실이 2천780억크로네(약 297억달러·39조원)에 달했다고 발표했다. 한화로 환산하면 약 39조원 수준이다.",
        "NBIM의 운용자산의 시가총액은 약 22조6천억크로네로 한화로 따지면 약 3천500조원에 달한다.",
        "계약 금액은 최대 32억2천300만 달러로, 한화로 하면 약 4조4천165억 원이다.",
        "베트남 로또 52억 한국인 당첨\n\n한화로 52억원.\n\n대한민국은 ?",
        # 기준 · 환산
        "누적 순매도 규모는 5,471억7,138만 원(한화 기준)이었음.",
        "판매 가격 : 64,000위안\n한화 환산 : 약 1,300만원\n\n현지 중국인 후기 영상인데 굉장히 반응 좋음",
    ],
)
def test_hanwha_as_korean_won_is_not_the_stock(text):
    assert "000880" not in _hanwha(text)


@pytest.mark.parametrize(
    "text",
    [
        # 뒤에 숫자가 와도 회사다 — 목표주가 · 투자 금액 · 수주 금액
        "목표주가: LG 140,000원, HD현대 280,000원, 한화 185,000원, LS 452,000원, CJ 166,000원",
        "* SK 7조·한화 5조·LG 4.5조…'분위기 심상치 않다' 비상",
        "한화 3.2조 잭팟…美 LNG선 10척 통째로 따냈다\nhttps://www.sedaily.com/article/1",
        "▶️ 한화 330만弗 쏟아부을 때… HD현대 美 대관비는 ‘無’",
        "· 한국알콜 43억\n   · 한화 250억\n   · 고스트스튜디오 (기간 만료)",
        # 뒤가 세 글자 낱말 + 줄 끝이어도 제목을 닫은 자리가 아니면 회사다
        "▶️ 트럼프 행정부, 美 군함 2척 韓 건조 길 열어… 현지 거점 쥔 한화 시험대\n\nhttps://buly.kr/8eoQzXZ",
        # 인용 줄 머리의 `>` 는 제목을 닫은 것이 아니다(지어낸 문장)
        "> 한화 급등세\n이유가 뭔가요",
        # 12-21 창의 진짜 언급
        "4. 미국 조선업 부흥\n\n한화\n필리조선소 확장에 50억 달러 투자.",
        "✅ 한화, 필리조선소에 50억 달러 투자",
        "[핀칸티에리, 美 해군상륙함 주도권…한화 추가 수주 '불발']",
        # 가리는 것은 그 자리뿐이다 — 같은 글의 회사 언급은 산다(지어낸 문장)
        "한화는 필리조선소 확장에 50억 달러(한화 7조원)를 투자한다고 밝혔다.",
        # `한화로` 뒤가 환산이 아니면 회사다(지어낸 문장)
        "오스탈 최대주주가 한화로 바뀐다",
    ],
)
def test_hanwha_the_company_survives(text):
    assert "000880" in _hanwha(text)


def test_issue_877_mask_keeps_length_and_other_names():
    from extract_telegram_stocks import MASK_CHAR, mask_patterns

    text = "한화오션은 60억 달러(한화 8조 원대) 규모 수주를 공시했다."
    masked = mask_patterns(text)
    assert len(masked) == len(text)
    assert masked.count(MASK_CHAR) == 2 and masked.startswith("한화오션은")
    # 꼴에 안 맞는 글은 그대로 돌려준다
    assert mask_patterns("한화 185,000원") == "한화 185,000원"
    # 같은 글의 다른 종목은 그대로다(지어낸 문장)
    assert _hanwha(text) == {"042660"}


def test_no_homonym_cue_is_hidden_by_a_mask_pattern():
    # 꼴 가림도 구절 가림처럼 단서보다 먼저 지운다 — 단서가 가려지면 영영 안 걸린다(위 test 와 같은 까닭).
    from config.stock_extraction import HOMONYM_CUES
    from extract_telegram_stocks import mask_patterns

    for name, cues in HOMONYM_CUES.items():
        for cue in cues:
            assert mask_patterns(cue) == cue, (name, cue)
