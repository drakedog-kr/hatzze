import { MAX_BODY_BYTES, SEIBRO_UA, SEIBRO_URL, UPSTREAM_HEADER, allowedBody, authorize, seibroReferer } from "@/lib/seibro-relay";

/**
 * 세이브로 서울 경유. 파이프라인(해외 러너)이 세이브로를 직접 부르면 해외 IP 안내 화면만 받아, 이 함수(서울 icn1)가 대신 묻고
 * 받은 그대로 돌려준다. 왜 · 무엇을 막는지는 lib/seibro-relay.ts 머리말.
 *
 *     POST /api/seibro                 (본문은 세이브로 서비스 호출 XML 그대로)
 *     Authorization: Bearer <SEIBRO_PROXY_SECRET 또는 REVALIDATE_SECRET>
 *     Referer: https://seibro.or.kr/websquare/control.jsp?…   (그 서비스를 쓰는 세이브로 화면)
 *
 * 세이브로의 상태 코드 · 본문 · content-type 을 그대로 준다. 그 응답에만 X-Seibro-Upstream 이 붙는다. 이 라우트 자신의
 * 실패(비밀 · 허락 밖 본문 · 세이브로가 안 열림)에는 없다 — 파이프라인은 그걸 보고 서울 경유를 접고 직접 묻는다
 * (data-pipeline/common/seibro.py).
 * ⚠️ 서울에서도 해외 IP 안내 화면이 오면 그것도 200 으로 그대로 간다. 서비스 답인지는 파이프라인이 가른다.
 */
export const dynamic = "force-dynamic";
// 파이프라인 쪽 한 요청 시간 상한(40초)보다 길게 둔다.
export const maxDuration = 60;
const UPSTREAM_TIMEOUT_MS = 45_000;

export async function POST(req: Request) {
  const auth = authorize(req.headers.get("authorization"), process.env.SEIBRO_PROXY_SECRET || process.env.REVALIDATE_SECRET);
  if (auth === "unset") return Response.json({ ok: false, reason: "비밀이 설정되어 있지 않습니다" }, { status: 503 });
  if (auth === "denied") return new Response(null, { status: 401 });

  // 본문 길이를 먼저 본다 — 허락 밖의 큰 본문을 다 읽지 않는다.
  if (Number(req.headers.get("content-length") ?? "0") > MAX_BODY_BYTES) return new Response(null, { status: 400 });
  const body = await req.text();
  const referer = seibroReferer(req.headers.get("referer"));
  if (!referer || !allowedBody(body)) return new Response(null, { status: 400 });

  let upstream: Response;
  try {
    upstream = await fetch(SEIBRO_URL, {
      method: "POST",
      headers: { "User-Agent": SEIBRO_UA, Referer: referer, "Content-Type": "application/xml; charset=UTF-8" },
      body,
      cache: "no-store",
      redirect: "manual",
      signal: AbortSignal.timeout(UPSTREAM_TIMEOUT_MS),
    });
  } catch (e) {
    console.error("[api/seibro] 세이브로에 못 닿았습니다", e);
    return new Response(null, { status: 504 });
  }
  return new Response(upstream.body, {
    status: upstream.status,
    headers: {
      "Content-Type": upstream.headers.get("content-type") ?? "application/octet-stream",
      "Cache-Control": "no-store",
      [UPSTREAM_HEADER]: String(upstream.status),
    },
  });
}
