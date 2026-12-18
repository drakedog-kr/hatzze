/**
 * 세이브로(seibro.or.kr) 서울 경유 — `/api/seibro` 의 순수 조각.
 *
 * ## 왜
 *
 * 파이프라인은 깃헙의 해외 러너에서 돈다. 세이브로는 2026-12-15 부터 해외 IP 의 접속을 막는다(자동 취약점 탐색과 해킹
 * 시도가 늘어 국내 IP 만 받는다는 안내 화면을 200 으로 준다). 그날 저녁부터 국내 ETF 분배금(fetch_etf_dividends.py)과
 * ETF 기본 정보(fetch_etf_info.py)를 러너가 한 번도 못 받았다(#866). 일시 장애가 아니라 정책이라 기다려도 안 돌아온다.
 * 이 사이트의 함수는 서울(icn1 · vercel.json regions)에서 돈다. 파이프라인이 세이브로를 직접 부르지 않고 이 라우트에
 * 맡기면 서울에서 묻는다. 파이프라인 쪽은 data-pipeline/common/seibro.py `call` 이다(이 길이 안 되면 직접 묻는다).
 *
 * ## 막는 것
 *
 *   - 비밀(`SEIBRO_PROXY_SECRET`, 없으면 `REVALIDATE_SECRET`)이 맞아야 한다. 잠그지 않으면 누구나 우리 함수로 세이브로를
 *     두드려 비용을 올리고, 서울 IP 까지 막히게 만들 수 있다.
 *   - 주소는 서비스 호출 하나로 고정이다. 본문도 파이프라인이 실제로 부르는 서비스(SEIBRO_SERVICES)만 받는다.
 *   - 세이브로로 넘기는 요청 머리는 여기서 새로 만든다. 우리 비밀(authorization)이 세이브로로 새지 않는다.
 */

export const SEIBRO_URL = "https://seibro.or.kr/websquare/engine/proworks/callServletService.jsp";
/** 세이브로에 밝히는 우리 이름. 파이프라인이 직접 물을 때 쓰는 것과 같다(data-pipeline/common/seibro.py UA). */
export const SEIBRO_UA = "hatzze/1.0 (+https://hatzze.fun; contact: support@hatzze.fun)";

/**
 * 파이프라인이 부르는 서비스 — 작업(task) → 액션. 새 스크립트가 다른 서비스를 부르면 여기 한 줄 더한다.
 * 빠지면 400 이고 파이프라인은 직접 묻는다.
 */
export const SEIBRO_SERVICES: Readonly<Record<string, readonly string[]>> = {
  // ETF 분배금 지급 현황(fetch_etf_dividends.py) — 건수 · 목록
  "ksd.safe.bip.cnts.etf.process.EtfExerInfoPTask": ["exerInfoDtramtPayStatPlistCnt", "exerInfoDtramtPayStatPlist"],
  // ETF 종합정보(fetch_etf_info.py) — 총보수 · 설정일 · 운용사
  "ksd.safe.bip.cnts.etf.process.EtfCompstInfoPTask": ["compstInfoSecnDetailList"],
};

/** 요청 본문 상한. 파이프라인이 보내는 것은 400~500바이트다. */
export const MAX_BODY_BYTES = 2048;
const HEAD_RE = /^<reqParam action="([A-Za-z0-9]+)" task="([A-Za-z0-9.]+)">/;

/** 본문이 허락한 서비스 호출인가. 머리의 액션 · 작업만 본다(나머지 칸은 세이브로가 읽는다). */
export function allowedBody(body: string): boolean {
  const size = new TextEncoder().encode(body).length;
  if (size === 0 || size > MAX_BODY_BYTES) return false;
  const m = HEAD_RE.exec(body);
  if (!m || !body.endsWith("</reqParam>")) return false;
  return Object.hasOwn(SEIBRO_SERVICES, m[2]) && SEIBRO_SERVICES[m[2]].includes(m[1]);
}

/** 넘길 출처 주소. 세이브로 화면 주소가 아니면 null — 다른 사이트를 출처로 적어 보내지 않는다. */
export function seibroReferer(header: string | null): string | null {
  if (!header || header.length > 300) return null;
  return header.startsWith("https://seibro.or.kr/websquare/control.jsp?") ? header : null;
}

/** 비밀 검사. 비밀이 서버에 없으면 "unset"(라우트는 503) — 잠그지 않은 채 열지 않는다. */
export function authorize(header: string | null, secret: string | undefined): "ok" | "unset" | "denied" {
  if (!secret) return "unset";
  return header === `Bearer ${secret}` ? "ok" : "denied";
}

/** 라우트가 세이브로 응답에 붙이는 머리. 이것이 있으면 상태 코드가 세이브로의 것이고, 없으면 이 라우트 자신의 실패다. */
export const UPSTREAM_HEADER = "X-Seibro-Upstream";
