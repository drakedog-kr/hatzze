/**
 * lib/krx-prev-close.ts — 야후 등락률의 전 거래일 종가를 저장된 KRX 종가로 갈아 끼워도 되는 때.
 * 2026-12-11 한국피아이엠(448900.KQ): 야후 12-10 봉이 거래량 0 · 12-09 종가의 복사본이라 데일리 노트 종목 칸과 카더라 표 두 곳에
 * +44.03% 가 섰다(실제 +19.21%). 돌리는 법: `npm test`.
 */
import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { barChangeOn, krxPrevClose, krxSameDayRate, storedClose } from "../lib/krx-prev-close.ts";

// 그날 야후 응답 그대로 — 12-10 봉이 12-09 종가의 복사본이다.
const copied = [
  { date: "2026-12-07", close: 55200 },
  { date: "2026-12-08", close: 57900 },
  { date: "2026-12-09", close: 58600 },
  { date: "2026-12-10", close: 58600 },
];
// 같은 날 `stocks` · `stock_price_daily` 의 12-10 줄.
const krx = { date: "2026-12-10", close: 70800, changeRate: 20.82 };
const price = 84400;

describe("krxPrevClose", () => {
  it("전날 봉이 그 전날 종가의 복사본이면 저장된 KRX 종가로 셈한다 — +44.03% 가 아니라 +19.21%", () => {
    const prev = krxPrevClose("2026-12-11", copied, krx);
    assert.equal(prev, 70800);
    assert.equal(((price / prev! - 1) * 100).toFixed(2), "19.21");
    // 야후 직전 봉으로 셈하면 화면에 섰던 값이다.
    assert.equal(((price / copied[3].close - 1) * 100).toFixed(2), "44.03");
  });

  it("야후 봉이 멀쩡한 날도 저장 종가를 준다 — 같은 값이라 등락률이 안 바뀐다", () => {
    const bars = [
      { date: "2026-12-08", close: 187000 },
      { date: "2026-12-09", close: 182400 },
      { date: "2026-12-10", close: 186900 },
    ];
    assert.equal(krxPrevClose("2026-12-11", bars, { date: "2026-12-10", close: 186900, changeRate: 2.47 }), 186900);
  });

  it("전날 봉이 비어 와도(종가 null) 저장 줄이 그날 것이면 쓴다", () => {
    const bars = [...copied.slice(0, 3), { date: "2026-12-10", close: null }];
    assert.equal(krxPrevClose("2026-12-11", bars, krx), 70800);
  });

  it("야후에 전날 봉이 아예 없어도 저장 줄이 더 새 거래일이면 쓴다", () => {
    assert.equal(krxPrevClose("2026-12-11", copied.slice(0, 3), krx), 70800);
  });

  it("저장 줄과 시세 날짜 사이에 야후 봉이 있으면 안 쓴다 — KRX 를 못 받은 거래일이 끼면 이틀치 등락이 된다", () => {
    const stale = { date: "2026-12-09", close: 58600, changeRate: 1.21 };
    assert.equal(krxPrevClose("2026-12-11", copied, stale), null);
  });

  it("저장 줄이 시세 날짜와 같거나 뒤면 안 쓴다", () => {
    assert.equal(krxPrevClose("2026-12-10", copied.slice(0, 3), krx), null);
    assert.equal(krxPrevClose("2026-12-09", copied.slice(0, 2), krx), null);
  });

  it("시세 날짜가 분할 · 권리락일이면 안 쓴다 — 야후가 지난 봉을 다 고쳐 눈금이 갈린다", () => {
    // 1주를 2주로 나눈 날: 야후 지난 봉은 절반, KRX 줄은 원종가 그대로.
    const halved = copied.map((b) => ({ date: b.date, close: b.close / 2 }));
    const real = { date: "2026-12-10", close: 58600, changeRate: 0 };
    assert.equal(krxPrevClose("2026-12-11", halved, real), null);
  });

  it("전날이 권리락일이었으면 쓴다 — 저장 등락률이 고친 기준가에서 나와 야후 눈금과 이어진다", () => {
    // 12-10 에 1주를 2주로: 야후 12-09 봉 29,300(고친 값), KRX 12-10 줄 35,400원 +20.82%(기준가 29,300).
    const bars = [
      { date: "2026-12-08", close: 28950 },
      { date: "2026-12-09", close: 29300 },
      { date: "2026-12-10", close: 35400 },
    ];
    assert.equal(krxPrevClose("2026-12-11", bars, { date: "2026-12-10", close: 35400, changeRate: 20.82 }), 35400);
  });

  it("맞춰 볼 것이 없으면 안 쓴다 — 저장 줄 · 등락률 · 그 앞 봉 · 시세 날짜", () => {
    assert.equal(krxPrevClose("2026-12-11", copied, null), null);
    assert.equal(krxPrevClose("2026-12-11", copied, { ...krx, changeRate: null }), null);
    assert.equal(krxPrevClose("2026-12-11", [{ date: "2026-12-10", close: 58600 }], krx), null);
    assert.equal(krxPrevClose("2026-12-11", [{ date: "2026-12-09", close: null }, { date: "2026-12-10", close: 58600 }], krx), null);
    assert.equal(krxPrevClose("2026-12-11", [], krx), null);
    assert.equal(krxPrevClose(null, copied, krx), null);
  });
});

describe("krxSameDayRate", () => {
  // 토요일 아침 — KRX 가 금요일(12-11) 종가를 넣은 뒤. 야후 시세도 아직 금요일 세션이다.
  const friday = { date: "2026-12-11", close: 84400, changeRate: 19.21 };

  it("저장 줄이 시세와 같은 날이고 종가가 같으면 그 줄의 등락률이다 — 주말에 +44.03% 로 돌아가지 않는다", () => {
    assert.equal(krxSameDayRate("2026-12-11", price, friday), 19.21);
    // 이때 전 거래일 종가 판정은 떨어진다(저장 줄이 시세 날짜보다 앞이 아니다) — 이 함수가 없으면 야후 직전 봉으로 돌아간다.
    assert.equal(krxPrevClose("2026-12-11", copied, friday), null);
  });

  it("종가가 시세와 다르면 안 쓴다", () => {
    assert.equal(krxSameDayRate("2026-12-11", 84000, friday), null);
    assert.equal(krxSameDayRate("2026-12-11", 42200, friday), null);
  });

  it("저장 줄이 다른 날이면 안 쓴다 — 전 거래일 줄은 krxPrevClose 가 맡는다", () => {
    assert.equal(krxSameDayRate("2026-12-11", price, krx), null);
    assert.equal(krxSameDayRate("2026-12-14", 90000, friday), null);
  });

  it("등락률 · 저장 줄 · 시세 날짜가 없으면 null", () => {
    assert.equal(krxSameDayRate("2026-12-11", price, { ...friday, changeRate: null }), null);
    assert.equal(krxSameDayRate("2026-12-11", price, null), null);
    assert.equal(krxSameDayRate(null, price, friday), null);
  });
});

describe("barChangeOn", () => {
  // 카더라 '왜 올랐나'가 받는 일봉 — 위 봉들에 그날(12-11) 봉이 붙어 있다.
  const bars = [...copied, { date: "2026-12-11", close: price }];

  it("전날 봉이 복사본이면 저장된 KRX 종가로 그날 등락률을 낸다", () => {
    const y = barChangeOn(bars, "2026-12-11", krx);
    assert.equal(y?.close, 84400);
    assert.equal(y?.rate.toFixed(2), "19.21");
  });

  it("저장 줄이 없거나 못 쓰면 바로 앞 봉으로 셈한다(예전 그대로)", () => {
    assert.equal(barChangeOn(bars, "2026-12-11", null)?.rate.toFixed(2), "44.03");
    // 저장 줄이 이틀 전 것이면(KRX 를 12-10 치를 못 받음) 안 쓴다.
    assert.equal(barChangeOn(bars, "2026-12-11", { date: "2026-12-09", close: 58600, changeRate: 1.21 })?.rate.toFixed(2), "44.03");
  });

  it("저장 줄이 그날 것이면 전 거래일 종가로 안 쓴다 — 앞 봉으로 셈한다", () => {
    const today = { date: "2026-12-11", close: 84400, changeRate: 19.21 };
    assert.equal(barChangeOn(bars, "2026-12-11", today)?.rate.toFixed(2), "44.03");
  });

  it("지난 날짜도 그날 봉과 그 앞 봉으로 낸다", () => {
    const y = barChangeOn(bars, "2026-12-09", null);
    assert.equal(y?.close, 58600);
    assert.ok(Math.abs((y?.rate ?? 0) - (58600 / 57900 - 1) * 100) < 1e-9);
  });

  it("그날 봉이 없거나 앞 봉이 없으면 null", () => {
    assert.equal(barChangeOn(bars, "2026-12-12", krx), null);
    assert.equal(barChangeOn(bars, "2026-12-07", null), null);
    assert.equal(barChangeOn([], "2026-12-11", krx), null);
  });
});

describe("storedClose", () => {
  it("숫자 칸이 문자열로 와도 숫자로 바꾼다", () => {
    assert.deepEqual(storedClose("2026-12-10", 70800, "20.82"), { date: "2026-12-10", close: 70800, changeRate: 20.82 });
    assert.deepEqual(storedClose("2026-12-10", "70800", 20.82), { date: "2026-12-10", close: 70800, changeRate: 20.82 });
  });

  it("등락률이 없으면 null 로 둔다 — 줄은 남지만 눈금을 못 맞춰 krxPrevClose 가 안 쓴다", () => {
    const s = storedClose("2026-12-10", 70800, null);
    assert.deepEqual(s, { date: "2026-12-10", close: 70800, changeRate: null });
    assert.equal(krxPrevClose("2026-12-11", copied, s), null);
  });

  it("날짜나 종가가 없으면 null", () => {
    assert.equal(storedClose(null, 70800, 20.82), null);
    assert.equal(storedClose(undefined, 70800, 20.82), null);
    assert.equal(storedClose("2026-12-10", null, 20.82), null);
    assert.equal(storedClose("2026-12-10", 0, 20.82), null);
  });
});
