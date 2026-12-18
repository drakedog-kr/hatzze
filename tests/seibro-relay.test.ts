/**
 * lib/seibro-relay.ts — 세이브로 서울 경유(`/api/seibro`)가 무엇을 받고 무엇을 막는지.
 * 세이브로는 2026-12-15 부터 해외 IP 를 막아 파이프라인(해외 러너)이 국내 ETF 분배금 · 기본 정보를 못 받았다(#866).
 * 이 라우트는 우리 함수로 남의 사이트를 두드리는 길이라, 비밀 · 고정 주소 · 허락한 서비스만 지난다.
 * 돌리는 법: `npm test`.
 */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";

import { MAX_BODY_BYTES, SEIBRO_SERVICES, SEIBRO_UA, SEIBRO_URL, UPSTREAM_HEADER, allowedBody, authorize, seibroReferer } from "../lib/seibro-relay.ts";

const read = (p: string) => readFileSync(new URL(`../${p}`, import.meta.url), "utf8");
const COUNT =
  '<reqParam action="exerInfoDtramtPayStatPlistCnt" task="ksd.safe.bip.cnts.etf.process.EtfExerInfoPTask"><START_PAGE value="1"/>' +
  '<END_PAGE value="30"/><fromRGT_STD_DT value="20261201"/><toRGT_STD_DT value="20261231"/></reqParam>';
const INFO =
  '<reqParam action="compstInfoSecnDetailList" task="ksd.safe.bip.cnts.etf.process.EtfCompstInfoPTask"><isin value="KR7069500007"/>' +
  '<MENU_NO value="180"/><W2XPATH value="/IPORTAL/user/etf/BIP_CNTS06032V.xml"/></reqParam>';

describe("allowedBody", () => {
  it("파이프라인이 부르는 서비스는 지난다", () => {
    assert.equal(allowedBody(COUNT), true);
    assert.equal(allowedBody(COUNT.replace("PlistCnt", "Plist")), true);
    assert.equal(allowedBody(INFO), true);
  });
  it("다른 액션 · 다른 작업 · 짝이 안 맞는 것은 막는다", () => {
    assert.equal(allowedBody(INFO.replace("compstInfoSecnDetailList", "somethingElse")), false);
    assert.equal(allowedBody(INFO.replace("EtfCompstInfoPTask", "MemberLoginPTask")), false);
    // 액션은 허락한 것인데 다른 작업의 것이다.
    assert.equal(allowedBody(INFO.replace("compstInfoSecnDetailList", "exerInfoDtramtPayStatPlist")), false);
    assert.equal(allowedBody(COUNT.replace('task="ksd', 'task="constructor" x="ksd')), false);
  });
  it("꼴이 다르거나 비었거나 큰 본문은 막는다", () => {
    assert.equal(allowedBody(""), false);
    assert.equal(allowedBody(" " + INFO), false);
    assert.equal(allowedBody(INFO + "<x/>"), false);
    assert.equal(allowedBody('{"action":"compstInfoSecnDetailList"}'), false);
    assert.equal(allowedBody(INFO.replace("</reqParam>", `<pad value="${"가".repeat(MAX_BODY_BYTES)}"/></reqParam>`)), false);
  });
  it("허락한 서비스는 파이프라인이 부르는 셋이다", () => {
    const actions = Object.values(SEIBRO_SERVICES).flat().sort();
    assert.deepEqual(actions, ["compstInfoSecnDetailList", "exerInfoDtramtPayStatPlist", "exerInfoDtramtPayStatPlistCnt"]);
    // 스크립트가 다른 서비스를 부르기 시작하면 여기서 걸린다 — 라우트가 400 을 주고 조용히 직접 길로 간다.
    const dividends = read("data-pipeline/scripts/fetch_etf_dividends.py");
    const info = read("data-pipeline/scripts/fetch_etf_info.py");
    for (const [task, acts] of Object.entries(SEIBRO_SERVICES)) {
      const src = dividends.includes(task) ? dividends : info;
      assert.ok(src.includes(`"${task}"`), task);
      for (const a of acts) assert.ok(src.includes(`"${a}"`), a);
    }
  });
});

describe("seibroReferer", () => {
  it("세이브로 화면 주소만 넘긴다", () => {
    const ok = "https://seibro.or.kr/websquare/control.jsp?w2xPath=/IPORTAL/user/etf/BIP_CNTS06030V.xml&menuNo=179";
    assert.equal(seibroReferer(ok), ok);
    assert.equal(seibroReferer(null), null);
    assert.equal(seibroReferer("https://example.com/"), null);
    assert.equal(seibroReferer("https://seibro.or.kr.example.com/websquare/control.jsp?x"), null);
    assert.equal(seibroReferer(ok + "&pad=" + "a".repeat(300)), null);
  });
});

describe("authorize", () => {
  it("비밀이 서버에 없으면 열지 않는다", () => {
    assert.equal(authorize("Bearer x", undefined), "unset");
    assert.equal(authorize("Bearer x", ""), "unset");
  });
  it("비밀이 맞아야 지난다", () => {
    assert.equal(authorize("Bearer s3cret", "s3cret"), "ok");
    assert.equal(authorize("Bearer nope", "s3cret"), "denied");
    assert.equal(authorize("s3cret", "s3cret"), "denied");
    assert.equal(authorize(null, "s3cret"), "denied");
  });
});

describe("파이프라인과 맞물리는 자리", () => {
  const py = read("data-pipeline/common/seibro.py");
  it("주소 · 우리 이름 · 응답 머리가 파이썬 쪽과 같다", () => {
    assert.ok(py.includes(`URL = "${SEIBRO_URL}"`));
    assert.ok(py.includes(`UA = "${SEIBRO_UA}"`));
    assert.ok(py.includes(`UPSTREAM_HEADER = "${UPSTREAM_HEADER}"`));
  });
  it("세이브로를 부르는 두 스텝이 경유 주소와 비밀을 받는다", () => {
    const yml = read(".github/workflows/daily-update.yml");
    for (const script of ["fetch_etf_dividends.py", "fetch_etf_info.py"]) {
      const at = yml.indexOf(`run: python data-pipeline/scripts/${script}`);
      assert.ok(at > 0, script);
      const step = yml.slice(yml.lastIndexOf("      - name:", at), at);
      assert.ok(step.includes("SEIBRO_PROXY_URL: https://hatzze.fun/api/seibro"), script);
      assert.ok(step.includes("SEIBRO_PROXY_SECRET: ${{ secrets.REVALIDATE_SECRET }}"), script);
    }
  });
});
