/**
 * 야후 등락률의 전 거래일 종가를 **이미 읽어 둔 KRX 종가**로 갈아 끼워도 되는지 가린다. 계산만 있어 테스트가 직접 부른다.
 *
 * 쓰는 곳: lib/krx-gap.ts quoteChangeRate(데일리 노트 종목 칸 · 카더라 급부상 표 · 종목 리포트)와 lib/kadera-why.ts(카더라 '왜 올랐나').
 *
 * 야후 등락률은 야후 일봉의 직전 봉 종가로 셈하는데, 야후가 거래가 있던 날을 거래량 0 · 전날 종가 그대로인 봉으로 줄 때가 있다.
 * 2026-12-11 한국피아이엠(448900): 12-10 봉이 58,600원(12-09 종가의 복사본)이라 데일리 노트 종목 칸과 카더라 표 두 곳에
 * 84,400원 +44.03% 가 섰다. 실제 12-10 종가는 70,800원, 맞는 등락률은 +19.21%. 종가가 숫자라 빈 봉 판정(lib/yahoo-quote.ts prevGap)에도
 * 안 걸린다. KRX 종가는 다음 날 아침에 `stocks` · `stock_price_daily` 에 들어와 있으니(둘 다 KRX 일별매매정보) 그걸 먼저 쓴다.
 */

/** 야후 일봉 한 칸 — 거래소 날짜와 종가(야후가 비워 준 봉은 null). lib/yahoo-quote.ts YahooBar 와 같은 꼴(그 파일은 server-only 라 안 끌어온다). */
export type PriorBar = { date: string; close: number | null };

/** 저장된 KRX 종가 한 줄 — 그날 종가와 그날 등락률(%). */
export type StoredClose = { date: string; close: number; changeRate: number | null };

/** 눈금이 이어진다고 보는 폭 — lib/yahoo-history.ts fillKrxHoles 와 같은 1%. */
const SCALE_TOLERANCE = 0.01;

/** 표에서 읽은 종가 한 줄을 StoredClose 로. 날짜나 종가가 없으면 null. 숫자 칸이 문자열로 올 때가 있어 숫자로 바꾼다. */
export function storedClose(
  date: string | null | undefined,
  close: number | string | null | undefined,
  changeRate: number | string | null | undefined,
): StoredClose | null {
  if (!date || close == null) return null;
  const c = Number(close);
  if (!(c > 0)) return null;
  const r = changeRate == null ? null : Number(changeRate);
  return { date, close: c, changeRate: r != null && Number.isFinite(r) ? r : null };
}

/**
 * 시세 날짜(liveDate)의 등락률을 셈할 전 거래일 종가 — 저장된 KRX 종가(stored)를 써도 되면 그 종가, 아니면 null(호출부가 야후 값을 쓴다).
 *
 * 셋을 다 지나야 쓴다(priorBars 는 시세 날짜보다 앞선 야후 봉, 오래된→최신):
 *   ① 저장 줄이 시세 날짜보다 앞이다.
 *   ② 그 사이에 야후 봉이 없다 — 있으면 KRX 를 못 받은 거래일이 낀 것이라 저장 종가로 셈하면 이틀치 등락이 된다.
 *   ③ 눈금이 이어진다 — 야후 종가는 수정주가, KRX 는 원종가다. 저장 줄의 등락률로 거꾸로 낸 그 전날 종가가 야후의 그 전날 봉과
 *      1% 안일 때만 쓴다(fillKrxHoles 와 같은 잣대). 시세 날짜가 분할 · 권리락일이면 야후가 지난 봉을 다 고쳐 주므로 여기서 갈리고,
 *      그날은 야후 등락률이 맞다.
 * 맞춰 볼 봉이나 저장 등락률이 없으면 판정을 못 하므로 null.
 */
export function krxPrevClose(liveDate: string | null, priorBars: PriorBar[], stored: StoredClose | null): number | null {
  if (liveDate == null || !stored || !(stored.close > 0) || stored.date >= liveDate) return null;
  if (priorBars.some((b) => b.date > stored.date && b.date < liveDate)) return null;
  if (stored.changeRate == null || !(stored.changeRate > -100)) return null;
  let before: PriorBar | null = null;
  for (const b of priorBars) if (b.date < stored.date) before = b;
  if (!before || before.close == null || !(before.close > 0)) return null;
  const impliedPrev = stored.close / (1 + stored.changeRate / 100);
  return Math.abs(impliedPrev / before.close - 1) <= SCALE_TOLERANCE ? stored.close : null;
}

/** 시세와 저장 종가가 같은 값이라고 보는 폭 — lib/yahoo-quote.ts resolvePrevClose 의 '같은 세션' 판정과 같은 0.05%. */
const SAME_CLOSE_TOLERANCE = 0.0005;

/**
 * 저장 줄이 **시세 날짜와 같은 날** 것이면 그 줄의 등락률이 곧 그 세션의 등락률이다. 아니면 null.
 *
 * KRX 는 그날 종가를 다음 날 아침에 준다. 그 뒤로 다음 장이 열리기 전까지(이튿날 아침 · 주말) 야후 시세는 여전히 그 세션이고
 * 저장 줄도 그 세션이다 — 이때 krxPrevClose 는 ①에서 떨어져 야후 직전 봉으로 돌아간다. 금요일(2026-12-11) 저녁에 고친 값이
 * 토요일 아침 KRX 가 들어오면 월요일 개장까지 다시 +44.03% 가 되는 꼴이다. 저장 종가가 시세와 같을 때만 쓴다(다르면 다른 값을 보고 있다).
 * KRX 등락률은 기준가 대비라 권리락일에도 맞다.
 */
export function krxSameDayRate(liveDate: string | null, price: number, stored: StoredClose | null): number | null {
  if (liveDate == null || !stored || stored.date !== liveDate || stored.changeRate == null) return null;
  if (!(stored.close > 0) || Math.abs(price / stored.close - 1) >= SAME_CLOSE_TOLERANCE) return null;
  return stored.changeRate;
}

/**
 * 일봉(오래된→최신)에서 `date` 의 종가와 등락률(전 거래일 대비). 그날 봉이나 앞 봉이 없으면 null.
 * 전 거래일 종가는 저장된 KRX 종가를 먼저 쓰고(krxPrevClose) 못 쓰면 바로 앞 봉이다.
 */
export function barChangeOn(bars: { date: string; close: number }[], date: string, stored: StoredClose | null): { rate: number; close: number } | null {
  const i = bars.findIndex((b) => b.date === date);
  if (i <= 0) return null;
  const prev = krxPrevClose(date, bars.slice(0, i), stored) ?? bars[i - 1].close;
  if (!prev) return null;
  return { rate: (bars[i].close / prev - 1) * 100, close: bars[i].close };
}
