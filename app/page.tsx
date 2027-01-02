import { SCORE_TREND_DAYS, getKospiCloseSeries, getKrIndexClosesSide, getLatestDailyScore, getPublicIndicators, getScoreHistory, getTopStockHighGaps } from "@/lib/data";
import { formatKstUpdate } from "@/lib/format";
import { pageRefreshedAt } from "@/lib/refreshed-at";
import { assertLoaded, isLoadFailed } from "@/lib/load-state";
import type { IndicatorCategory } from "@/lib/data";
import { Icon, stageForScore } from "./ui";
import { pick, GenericCard } from "./home/parts";
import { ANCHOR_ALIAS, BAND_LABELS, CARD_NAME, DIST_FILL } from "./home/Hero";
import type { BandItem } from "./home/Hero";
import { BriefModule, IndexModule } from "./home/V2Briefing";
import { CoverIndexCell, CoverLinkCell, CoverMeta, Module, type CoverLink } from "./kadera/V2Modules";
import { CardBuffett, CardLeverage, CardMarketActions, CardTurnover, CardHighGap, CardSpeed, CardVkospi, CardAsia, CardGoldRatio, CardVolume, CardLevInv, CardNetBuy, CardLimitUp, CardPutCall, CardDeposit, CardCredit } from "./home/cards-market";
import { CardDivergence, CardTrend, CardSentiment, CardYoutube, CardSpending, CardUpbit, CardBrokerage, CardOutlook } from "./home/cards-sentiment";
import type { IconName } from "@/lib/icon-names";
import { loadSpotlight, type SpotChip } from "./home/spotlight-data";

// 캐시 주기는 루트 레이아웃의 `revalidate` 가 정한다(app/layout.tsx). 예전엔 여기가
// force-dynamic 이라 방문마다 서버가 새로 그렸다.

/**
 * 섹션 머리 — [제목 + 카드 수] ... [초고온 N].
 *
 * 가로줄을 걷었다. 줄은 "여기서부터 다른 묶음"이라는 것만 말하는데, 목업은 그 자리에
 * **숫자 둘**을 넣는다 — 이 묶음이 몇 장인지, 그중 몇 장이 지금 뜨거운지.
 *
 * 초고온 배지는 0일 때 회색이다. 빨간 알약에 "초고온 0"이라고 적으면 색이 먼저 읽혀서
 * 뜨겁다는 인상이 남는다. 색이 곧 값이어야 한다.
 *
 * ⚠️ 카드 수와 지표 수는 다르다(감성은 명품·오마카세가 한 장이다). 모듈 머리의 수(nMarket · nSocial)와 초고온 수는 **카드 수**다 —
 *    지표 수로 세던 때 머리는 '감성 지표 12개'인데 카드는 열한 장이었다(2026-10-08 운영자 지적). 햇쩨 지수 머리의 '지표 N개'도 카드 수다(아래 bandTotal) —
 *    점수 계산(calculate_score.py)은 지표 28개를 쓰지만 화면은 카드 27장을 센다(2027-01-02 디씨 주갤 감성 지수를 내리기 전엔 29 · 28).
 */
// ── 페이지 ────────────────────────────────────────────────────────
// 목업에서 명시적으로 배치·결합·순서가 정해진 slug들. 이 목록에 없는
// 공개 지표는 각 섹션 끝에 일반 카드로 덧붙여 자동 노출을 유지한다.
const LAID_OUT = new Set([
  "buffett_index", "leverage_etf_volume", "market_actions_30d", "turnover_concentration",
  "kospi_high_gap", "kospi_speed_60d", "vkospi", "kospi_asia_relative_strength",
  "kospi_gold_ratio", "kospi_volume_surge", "leverage_inverse_ratio",
  // 내린 지표 — 공개가 꺼지기 전(fetch_usdkrw_volatility 가 is_public 을 내리기 전)에도 판 끝에 덧붙지 않게 둔다.
  "usdkrw_volatility",
  "foreign_sell_at_high", "put_call_ratio", "limit_up_breadth", "investor_deposit", "credit_loan_growth",
  "naver_search_trend", "news_sentiment", "bestseller_finance_ratio",
  "youtube_finance_search_views", "luxury_consumption_index", "fine_dining_search_index",
  "upbit_speculation_index", "github_trading_bot_repos", "brokerage_app_rank",
  "small_business_crisis_index", "business_outlook", "youtube_stock_shorts",
]);

// 내린 지표 가운데 **수집기가 돌지 않아 DB 의 공개(is_public)가 바로 안 내려가는 것.** calculate_score 가 다음 실행에서 내리지만
// (config/indicator_weights.py RETIRED_WITHOUT_COLLECTOR), 그 전에도 개수 · 구간 목록 · 판 끝에 나오지 않게 여기서 먼저 뺀다.
// 2027-01-02 디씨 주갤 감성 지수 — 원천이 봇 확인 화면 뒤로 들어가 못 받는다(이슈 #885).
const RETIRED = new Set(["dcinside_post_count"]);

const FALLBACK_ICONS: Record<string, IconName> = {
  시장: "insights",
  감성: "tag",
};

export default async function Home() {
  const [dailyScore, allIndicators, rawTopGaps, rawKospiPath, rawScoreTrend, spotlight, rawIndexes, refreshedAt] = await Promise.all([
    getLatestDailyScore(),
    getPublicIndicators(),
    getTopStockHighGaps(3),
    // 상승 속도 카드의 60일 궤적. 내부용 지표라 getPublicIndicators 에 안 잡힌다.
    getKospiCloseSeries(61),
    // 히어로의 햇쩨 지수 추이(최근 SCORE_TREND_DAYS 일).
    getScoreHistory(),
    // 히어로 바닥 '오늘 눈에 띄는 것' 칩. 실패해도 던지지 않는다(app/home/spotlight-data.ts 머리말) —
    // 그래서 아래 assertLoaded 에 넣지 않는다.
    loadSpotlight(),
    // v2 첫 줄의 지수 종가(국장 카더라와 같은 칸). 곁들이는 칸이라 실패해도 칸만 빠진다.
    getKrIndexClosesSide(),
    // 첫 줄 '업데이트' 라벨 — 이 화면이 실제로 새로 바뀐 시각(lib/refreshed-at.ts · 2026-10-18). 못 읽으면 점수 시각.
    pageRefreshedAt(),
  ]);

  /* 조회 실패를 "자료 없음" 과 가른다(lib/load-state.ts). 두 값 다 카드의 **곁가지**라,
     실패하면 예전엔 그 구간이 소리 없이 사라졌다 — 고점 근접 목록이 통째로 빠지고
     상승 속도 스파크라인이 안 그려졌는데, 카드는 멀쩡해 보였다.
     ⭐ 이 저장소의 규칙은 "카드는 숨기지 말고 이유를 적을 것" 이다. 그래서 값을 감추는
     대신 실패했다는 사실을 카드 안에 한 줄로 남긴다. */
  // 실패한 조회가 있으면 던진다 — 사본(ISR)에 실패한 화면을 담지 않는다(lib/load-state.ts).
  // 아래의 "실패했다는 사실을 카드에 남기는" 길은 그래서 실제로는 안 탄다. 남겨 두는 건
  // 던지지 않기로 되돌릴 때 그대로 살아나게 하려는 것이다.
  assertLoaded("/", { topGaps: rawTopGaps, kospiPath: rawKospiPath, scoreTrend: rawScoreTrend });
  const topGapsFailed = isLoadFailed(rawTopGaps);
  const topGaps = topGapsFailed ? [] : rawTopGaps;
  const kospiPathFailed = isLoadFailed(rawKospiPath);
  const kospiPath = kospiPathFailed ? [] : rawKospiPath;

  const indicators = allIndicators.filter((i) => !RETIRED.has(i.slug));
  const bySlug = new Map(indicators.map((i) => [i.slug, i]));
  const p = (slug: string) => pick(bySlug.get(slug));

  const extra = (cat: IndicatorCategory) =>
    indicators.filter((i) => i.category === cat && !LAID_OUT.has(i.slug));

  // 히어로 '지표 분포' — **카드**(27장)를 네 구간으로 센다. 과열도가 아직 없는 지표는 빼므로 햇쩨 지수 머리의 '지표 N개'도 이 합이다.
  // 지표 둘이 한 장인 카드(ANCHOR_ALIAS · 명품 + 오마카세)는 한 줄로 세고, 둘 중 더 뜨거운 쪽의 구간에 선다 — 카드의 초고온 표시(둘 중
  // 하나라도 초고온)와 같은 규칙이다. 지표로 세던 때 모듈 머리는 16 + 11 인데 이 머리는 28 이었다(2026-10-08 운영자 지적).
  // 카드의 구간 판정(overheatColor)·초고온 배지(isHit)와 **같은 값**을 쓴다: capped(0~100)
  // 를 stageForScore 에 넣는다. 다른 기준으로 세면 "초고온 3개"라고 적어 놓고 시트에는
  // 빨간 셀이 둘만 보이는 일이 난다.
  // capped 가 null 인 지표(자료가 아직 안 온 것)는 **빼고** 센다 — isHit 은 null 을 0 으로
  // 떨어뜨리지만, 그건 '초고온이 아니다'를 판정하려는 것이지 '저온이다'라는 뜻이 아니다.
  //
  // 세는 김에 **이름도 같이 담는다** — 줄에 마우스를 올리면 그 구간의 지표가 목록으로
  // 열린다. 개수와 목록이 같은 순회에서 나오므로 둘이 갈릴 자리가 없다.
  const bandItems: BandItem[][] = [[], [], [], []];
  const byCard = new Map<string, BandItem>();
  for (const i of indicators) {
    const v = pick(i).capped;
    if (v === null) continue;
    const card = ANCHOR_ALIAS[i.slug] ?? i.slug;
    const prev = byCard.get(card);
    if (!prev || v > prev.heat) byCard.set(card, { slug: card, name: CARD_NAME[card] ?? i.name, heat: v });
  }
  for (const it of byCard.values()) bandItems[BAND_LABELS.indexOf(stageForScore(it.heat))].push(it);
  // 구간 안에서는 뜨거운 것부터. 목록이 열두 줄까지 가는 구간이 있어서, 순서가 없으면
  // 그 구간에서 무엇이 경계에 가까운지가 안 읽힌다.
  for (const list of bandItems) list.sort((a, b) => b.heat - a.heat);
  const bandCounts = BAND_LABELS.map((label, i) => ({
    label,
    count: bandItems[i].length,
    fill: DIST_FILL[i],
    items: bandItems[i],
  }));
  const bandTotal = bandCounts.reduce((a, b) => a + b.count, 0);

  // 세 줄 요약의 굵은 지표 이름 → 그 카드. 괄호를 뗀 짧은 이름("VKOSPI")도 받는다 — 모델이 줄여 쓴다.
  const nameAnchors: Record<string, string> = {};
  for (const i of indicators) {
    const href = `#ind-${ANCHOR_ALIAS[i.slug] ?? i.slug}`;
    nameAnchors[i.name] = href;
    const short = i.name.replace(/\s*\([^)]*\)\s*$/, "");
    if (short && short !== i.name) nameAnchors[short] = href;
  }

  /* ── v2(2026-10-03) — 카더라 v2 의 디자인 규칙을 옮겼다 ──────────────────────────
     첫 줄 띠(지수 종가 · 링크 칸 · 업데이트) → 둘째 줄 [햇쩨 지수 | 오늘의 브리핑] → 지표 모듈 둘(시장 · 감성).
     페이지 제목 · 구간 제목('01 시장 지표')은 걷고 모듈 머리 띠가 이름을 말한다. 카드 안의 부제 · 바닥 설명 문장은 v2.css .v2-bf 가 숨긴다.
     링크 칸은 홈 '오늘 눈에 띄는 것'의 재료다(급부상 1위 · 테마 유입 1위). ⛔ 밤사이 미장 칸은 안 쓴다 — 2026-10-03 "별로". */
  // 언급 배수('언급 5.9배' · '첫 언급')엔 색을 싣지 않는다 — 빨강은 주가가 오른 말로 읽힌다(카더라 띠 · 표와 같은 규칙, 2026-10-05 점검).
  const toLink = (c: SpotChip): CoverLink => ({
    cap: c.cap,
    name: c.name,
    val: c.val.replace("▲", "+"),
    tone: c.val.includes("언급") ? "flat" : "up",
    href: c.href,
    ga: c.ga,
  });
  const coverLinks = [spotlight.timed.kadera, ...spotlight.fixed].filter((c): c is SpotChip => c !== null).map(toLink);
  const indexes = isLoadFailed(rawIndexes) ? null : rawIndexes;
  // 모듈 머리 — 카드 수와 그중 초고온 카드 수. 지표 둘이 한 카드인 자리(ANCHOR_ALIAS)는 한 장으로 세고, 둘 중 하나라도 초고온이면 그 카드가 초고온이다(카드 Shell 의 hit 와 같다).
  const cardOf = (slug: string) => ANCHOR_ALIAS[slug] ?? slug;
  const cards = (cat: IndicatorCategory, hitOnly = false) =>
    new Set(indicators.filter((i) => i.category === cat && (!hitOnly || pick(i).isHit)).map((i) => cardOf(i.slug))).size;
  const nMarket = cards("시장");
  const nSocial = cards("감성");
  const hitsMeta = (n: number, hits: number) => `${n}개${hits ? ` · 초고온 ${hits}` : ""}`;


  return (
    /* 뿌리의 hz-tx 는 카드 안 조판(시트 · 셀)을 켠다 — globals.css. v2-kd 는 v2 토큰 · 폭 단계, v2-bf 는 이 화면 전용 덮기(v2.css). */
    <div className="hz-tx v2-kd v2-bf">
            {/* 첫 줄 — 지수 종가 · 링크 칸(카더라로) · 업데이트 */}
            <div className="v2-cover">
              {indexes && <CoverIndexCell kospi={indexes.kospi} kosdaq={indexes.kosdaq} />}
              {coverLinks.map((c) => (
                <CoverLinkCell key={c.ga} c={c} />
              ))}
              {/* '지표 25개 분석'은 걷었다 — 바로 아래 햇쩨 지수 머리('지표 25개')와 같은 말이다(v2, 2026-10-03). */}
              <CoverMeta updated={dailyScore ? formatKstUpdate(refreshedAt ?? dailyScore.updated_at, "업데이트") : "업데이트 준비 중"} />
            </div>

            {/* 둘째 줄 — 햇쩨 지수 | 오늘의 브리핑 */}
            {dailyScore ? (
              <div className="v2-bf-band">
                <IndexModule dailyScore={dailyScore} trend={isLoadFailed(rawScoreTrend) ? null : rawScoreTrend} days={SCORE_TREND_DAYS} bands={bandCounts} total={bandTotal} />
                <BriefModule summary={dailyScore.ai_summary} nameAnchors={nameAnchors} />
              </div>
            ) : (
              <Module id="index" title="햇쩨 지수">
                <p className="v2-empty">아직 계산된 스코어가 없습니다.</p>
              </Module>
            )}

            {/* 시장 지표 (category=시장) — 모듈 하나에 셀 격자. 구간 제목(SectionIntro)의 앵커 id 는 모듈이 그대로 잇는다. */}
            <Module
              id="market"
              title="시장 지표"
              meta={hitsMeta(nMarket, cards("시장", true))}
              className="v2-sheet"
              // 지표 소개는 이름 말풍선에만 있다(parts.tsx Shell) — 이름이 링크처럼 생기지 않아 알려 줘야 한다. 첫 카드 이름 밑.
              // 감성 판에는 안 단다(같은 가르침은 한 번 · app/V2Hint.tsx). together — 구간 쪽지(home-dist)를 닫아야 뜨면 첫 화면 아래라
              // 아무도 못 본다(카더라 종목 쪽지와 같은 이유 · 2026-10-06 운영자 지시로 바로 뜨게).
              hint={{
                id: "indicator-name",
                anchor: ".hz-cards > :first-child .hz-name-tip",
                // 자리 표시를 떼는 기본값(targetOf)은 '.hz-cards > .hz-name-tip'(바로 밑 자식)이 돼 아무것도 못 잡는다 — 직접 준다.
                target: ".hz-name-tip",
                hover: true,
                together: true,
                text: "지표 이름에 마우스를 올리면 소개가 나옵니다",
                touchText: "지표 이름을 누르면 소개가 나옵니다",
              }}
            >
              <div className="hz-cards">
                {/* 순서 = 가중치(config/indicator_weights.py) × 직관성 × 변동성.
                    ① 가중치 1·2위(4.5/4.0)를 2칸으로 맨 앞에 — 둘 다 설명이 필요 없는 지표다.
                    (2026-10-16 가중치 재편성으로 거래대금 2.5 · 전고점 3.5 가 됐지만 순서는 그대로 둔다 — 직관성이 먼저다.)
                    ② 그 다음 핵심 수급·심리를 1칸으로 묶고,
                    ③ 콘텐츠가 풍부한 2칸 카드들, ④ 해석이 한 단계 필요한 지표 순.
                    버핏지수는 예전에 맨 앞이었지만 분기 GDP 기반이라 30일 변동계수가
                    0.04로 거의 안 움직여(가중치 주석의 "느림·비타이밍"과 같은 이유) 뒤로 뺐다. */}
                <CardHighGap v={p("kospi_high_gap")} tops={topGaps} failed={topGapsFailed} />
                <CardVolume v={p("kospi_volume_surge")} />
                <CardSpeed v={p("kospi_speed_60d")} path={kospiPath} failed={kospiPathFailed} />
                <CardLimitUp v={p("limit_up_breadth")} />
                <CardNetBuy v={p("foreign_sell_at_high")} />
                <CardTurnover v={p("turnover_concentration")} />
                <CardPutCall v={p("put_call_ratio")} />
                <CardMarketActions v={p("market_actions_30d")} />
                <CardVkospi v={p("vkospi")} />
                <CardLeverage v={p("leverage_etf_volume")} />
                <CardLevInv v={p("leverage_inverse_ratio")} />
                <CardBuffett v={p("buffett_index")} />
                <CardGoldRatio v={p("kospi_gold_ratio")} />
                <CardAsia v={p("kospi_asia_relative_strength")} />
                {/* 예탁금과 신용융자는 짝이다 — 둘 다 개인이 증권계좌로 들인 돈이다(신용융자는 빌린 돈). */}
                <CardDeposit v={p("investor_deposit")} />
                <CardCredit v={p("credit_loan_growth")} />
                {/* 순서 = 가중치 × 직관성 × 변동성. VIX 대비 VKOSPI 스프레드는 내렸다 — 1년의 76%가 과열도 0이라
                    종합점수에 기여하지 못했고, VKOSPI 에서 파생된 지표라 VKOSPI 카드와 겹쳤다.
                    v2 행 구성(4열, 칸 합계 16): [신고가·거래대금·속도·급등] [외국인·쏠림·풋콜·안전장치]
                                                [VKOSPI·레버리지·레버리지 대 인버스·버핏] [금·아시아·예탁금·신용융자] · 환율 변동성은 2026-10-08 내렸다
                    2026-10-06 예탁금이 들어오며 '준비 중'이 두 칸에서 한 칸이 됐고, 같은 날 신용융자가 그 칸을 채웠다. */}
                {extra("시장").map((i) => (
                  <GenericCard key={i.id} v={pick(i)} icon={FALLBACK_ICONS["시장"]} />
                ))}
              </div>
            </Module>

            {/* 감성 지표 (category=감성) */}
            <Module id="sentiment" title="감성 지표" meta={hitsMeta(nSocial, cards("감성", true))} className="v2-sheet">
              <div className="hz-cards">
                {/* 시장 지표와 같은 원칙으로 순서만 바꿨다. 검색량(그때 가중치 3.0 · 2026-10-16 부터 1.5)과 코인 투기를 앞세우고,
                    명품·오마카세는 재미는 크지만 가중치 0.5+0.5에 후행 지표라 뒤로.
                    v2 행 구성(4열, 칸 합계 12): [검색량·뉴스·디씨·코인] [여윳돈·실물괴리·유튜브·베스트셀러]
                                                [베스트셀러·봇레포·증권앱·기업 전망] → 2026-10-08 주식 쇼츠가 유튜브 옆에 들어와
                                                [여윳돈·실물괴리·유튜브·쇼츠] [베스트셀러·봇레포·증권앱·기업 전망] · 제보 칸은 걷었다(10-08)
                    2026-10-06 기업 체감 경기가 들어오며 제보 칸이 두 칸에서 한 칸이 됐다.
                    2027-01-02 디씨 주갤 감성 지수를 내렸다(원천이 봇 확인 화면 뒤로 들어가 못 받는다 · 이슈 #885). 11장이 돼 끝 칸에 제보 칸이 돌아왔다:
                                                [검색량·뉴스·코인·여윳돈] [유튜브·쇼츠·실물괴리·베스트셀러] [봇레포·증권앱·기업 전망·제보]
                    유튜브와 쇼츠가 2열 폭에서도 한 줄에 서게 실물괴리를 그 뒤로 옮겼다(한 칸씩 당기기만 하면 둘이 6 · 7번째라 줄이 갈린다). */}
                <CardTrend v={p("naver_search_trend")} icon="search" />
                <CardSentiment v={p("news_sentiment")} icon="newspaper" countNoun="뉴스" />
                <CardUpbit v={p("upbit_speculation_index")} />
                <CardSpending luxury={p("luxury_consumption_index")} dining={p("fine_dining_search_index")} />
                <CardYoutube v={p("youtube_finance_search_views")} />
                <CardYoutube v={p("youtube_stock_shorts")} />
                <CardDivergence v={p("small_business_crisis_index")} />
                <CardTrend v={p("bestseller_finance_ratio")} icon="menu_book" />
                <CardTrend v={p("github_trading_bot_repos")} icon="terminal" />
                <CardBrokerage v={p("brokerage_app_rank")} />
                <CardOutlook v={p("business_outlook")} />
                {extra("감성").map((i) => (
                  <GenericCard key={i.id} v={pick(i)} icon={FALLBACK_ICONS["감성"]} />
                ))}
                {/* 끝 줄을 채우는 칸 — 감성 카드 11장 + 이 칸으로 4열 · 2열이 꽉 찬다. 2026-10-08 에 12장이 차서 걷었던 칸을
                    2027-01-02 한 장이 빠져 되살렸다. 꼴은 v2.css .hz-report-cell(칸 가운데 링크 한 줄). 지표가 늘거나 줄면 끝 줄을 다시 셀 것. */}
                <a
                  className="hz-report-cell"
                  href="https://forms.gle/P4wzp2DkP2wyTPWP9"
                  target="_blank"
                  rel="noopener noreferrer"
                  data-ga="cta_click"
                  data-ga-cta="report_indicator"
                  data-ga-surface="sentiment_grid"
                >
                  <Icon name="add_circle" />
                  <strong>새로운 지표 제보하기</strong>
                </a>
              </div>
            </Module>
    </div>
  );
}
