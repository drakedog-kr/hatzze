/**
 * 내린 지표가 홈 화면에서 빠졌는지, 화면이 적는 지표 개수가 실제 카드 수와 같은지.
 *
 * 2027-01-02 디씨 주갤 감성 지수를 내렸다(이슈 #885 — 원천이 봇 확인 화면 뒤로 들어가 못 받는다). 이 지표는 수집기가 돌지 않아
 * DB 의 공개(is_public)가 다음 calculate_score 실행에서야 내려간다. 그 사이에도 홈의 개수 · 구간 목록에 잡히지 않게 app/page.tsx 가
 * RETIRED 로 먼저 거른다 — 파이프라인 쪽 목록(config/indicator_weights.py RETIRED_WITHOUT_COLLECTOR)과 같아야 한다.
 *
 * 개수는 2026-10-08 에 한 번 어긋났다("27개인데 28개로 뜬다"). 화면 글자(사이드바 · 설명 · 공유 카드)는 손으로 적는 숫자라
 * 카드를 넣고 뺄 때 같이 안 고치면 조용히 틀린다. 지표 판은 4열 · 2열이라 칸 수가 4의 배수가 아니면 끝 줄이 빈다.
 * 돌리는 법: `npm test`.
 */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";

const read = (p: string) => readFileSync(new URL(`../${p}`, import.meta.url), "utf8");

const page = read("app/page.tsx");
const moduleBody = (id: string) => {
  const m = page.match(new RegExp(`<Module\\s+id="${id}"[\\s\\S]*?</Module>`));
  assert.ok(m, `홈에 ${id} 모듈이 없다`);
  return m[0];
};
const cardsIn = (body: string) => [...body.matchAll(/^\s*<Card[A-Za-z]+ /gm)].length;
const market = moduleBody("market");
const sentiment = moduleBody("sentiment");
const fillers = [...sentiment.matchAll(/className="hz-report-cell"/g)].length;

describe("내린 지표", () => {
  const retiredPy = [...read("data-pipeline/config/indicator_weights.py").match(/\nRETIRED_WITHOUT_COLLECTOR[^=]*= \(([^)]*)\)/)![1].matchAll(/"([a-z_0-9]+)"/g)].map((m) => m[1]);
  const retiredTs = [...page.match(/\nconst RETIRED = new Set\(\[([^\]]*)\]\);/)![1].matchAll(/"([a-z_0-9]+)"/g)].map((m) => m[1]);

  it("파이프라인 목록과 화면 목록이 같다", () => {
    assert.deepEqual(retiredPy, ["dcinside_post_count"]);
    assert.deepEqual([...retiredTs].sort(), [...retiredPy].sort());
  });

  it("화면이 내린 지표를 조회 결과에서 거르고 카드로 그리지 않는다", () => {
    assert.match(page, /const indicators = allIndicators\.filter\(\(i\) => !RETIRED\.has\(i\.slug\)\);/);
    for (const slug of retiredPy) assert.ok(!page.includes(`p("${slug}")`), `${slug} 카드가 남았다`);
  });

  it("출처 표기에서 디시인사이드를 뺐다 — 안 받는 곳은 적지 않는다", () => {
    const items = [...read("app/disclaimer/page.tsx").matchAll(/items: "([^"]+)"/g)].map((m) => m[1]).join(" · ");
    assert.ok(!items.includes("디시인사이드"));
  });
});

describe("지표 판의 칸 수와 화면이 적는 개수", () => {
  it("시장 16장 · 감성 11장 + 채움 칸 하나 — 4열 · 2열에서 끝 줄이 비지 않는다", () => {
    assert.equal(cardsIn(market), 16);
    assert.equal(cardsIn(sentiment), 11);
    assert.equal(fillers, 1);
    assert.equal(cardsIn(market) % 4, 0);
    assert.equal((cardsIn(sentiment) + fillers) % 4, 0);
  });

  it("사이드바 · 사이트 설명 · 공유 카드가 적는 지표 개수가 카드 수와 같다", () => {
    const n = cardsIn(market) + cardsIn(sentiment);
    assert.equal(n, 27);
    assert.ok(read("app/AppShell.tsx").includes(`sub: "지표 ${n}개로 잰 오늘의 시장 온도"`));
    assert.ok(read("app/layout.tsx").includes(`${n}개 지표로 잰 과열도와 함께`));
    const og = read("app/opengraph-image/route.tsx");
    assert.ok(og.includes(`${n}개 지표로 잰 코스피 과열도`));
    assert.ok(og.includes(`시장·감성 ${n}개 지표를 하나의 과열도 점수로`));
  });

  it("유튜브 조회수와 쇼츠가 2열 폭에서도 한 줄에 선다 — 홀수 번째와 그다음 칸", () => {
    const slugs = [...sentiment.matchAll(/^\s*<Card[A-Za-z]+ (?:v|luxury)=\{p\("([a-z_0-9]+)"\)/gm)].map((m) => m[1]);
    const i = slugs.indexOf("youtube_finance_search_views");
    assert.equal(slugs[i + 1], "youtube_stock_shorts");
    assert.equal(i % 2, 0, `유튜브가 ${i + 1}번째 칸이라 쇼츠와 줄이 갈린다`);
  });
});
