/**
 * 파이프라인을 정시에 시작시키는 **시계의 판단부**.
 *
 * 왜 깃헙 밖에 두나. 2026-08-26~28 에 깃헙 예약이 무너졌다. 실행이 3시간 27분,
 * 10시간 41분씩 늦게 생기다가, 08-28 에는 **네 발화 중 둘이 8시간 늦게 오고 둘은 아예
 * 오지 않아 하루 두 번을 다 손으로 돌렸다**(아침 본 21:30Z→05:31Z, 아침 백업 22:30Z→
 * 06:12Z, 저녁 본·백업은 끝내 없음). 깃헙 문서가 인정하는 동작이다 — 부하가 높으면 예약을
 * 지연시키고, 심하면 큐에 있던 잡을 버린다. 워크플로 안에 백업 크론을 하나 더 둬 봤지만
 * 그것도 같은 예약 장치라 같은 날 같이 사라졌다. 그래서 **시계만** 밖으로 뺀다.
 * 일하는 곳은 그대로 깃헙 러너다(Vercel 함수는 90분짜리 파이썬 파이프라인을 못 담는다).
 *
 * ⭐ **이게 유일한 시계다.** 처음엔 깃헙 예약을 백업 두 줄(`30 22`·`30 9`)로 남겨 뒀는데
 *    위와 같은 이유로 그것도 껐다. 지금 예약된 워크플로들이 도는 유일한 길은
 *    `workflow_dispatch` 이고, 그걸 던지는 건 여기뿐이다.
 *
 * ⚠️ **던지는 조건은 '아예 안 돌았을 때' 하나뿐이다.** 발화 뒤에 생긴 실행이 있으면
 *    결과가 실패여도 던지지 않는다. 워크플로 안의 게이트는 반대로 실패를 '미처리'로 보고
 *    다음 예약을 통과시키는데(예약이 만회 수단이라서), 그 규칙을 여기까지 쓰면 사고가 난다.
 *    2026-08-28 이 그랬다 — 지표 셋이 403 으로 실패했을 뿐 브리핑은 이미 나간 실행을
 *    미처리로 보고 8시간 늦은 예약이 통과해, 같은 브리핑이 한 번 더 나갈 뻔했다.
 */

export type SlotKey = "morning" | "evening";

export type Job = {
  key: string;
  label: string;
  /** 던질 워크플로 파일. 워크플로 넷이 이 라우트 하나를 같이 쓴다. */
  workflow: string;
  /** '이 몫이 이미 처리됐나'를 세는 경계(UTC, HH:MM). 발사 시각이 아니라 슬롯의 시작선이다.
   *
   * 하루 두 번 도는 파이프라인은 **슬롯 경계**(05:30·16:30 KST)를 쓴다. 아침 실행이
   * 저녁 몫으로 세어지면 안 되기 때문이다. 하루 한 번짜리(발송·스캔)는 **KST 자정**
   * (15:00Z)을 쓴다 — 그날 아무 때 손으로 돌린 실행도 '오늘 몫'으로 세어야 두 번
   * 나가지 않는다. */
  fireUtc: string;
  /** 던질 때 넘길 입력. 요일에 따라 달라지므로 함수다. */
  inputs: (now: Date) => Record<string, string>;
  /** 본 발화가 못 던진 몫을 다시 보는 **만회** 크론인가(아래 CATCH_UP_MIN). 알림 문구만 가른다. */
  catchUp?: boolean;
  /** 못 던졌을 때 운영자 알림 끝에 붙일 말. 없으면 '손으로 돌려야 한다'고 적는다 — 못 던져도 손댈 일이 없는 잡만 쓴다. */
  ifMissed?: string;
};

/**
 * 만회 크론은 본 발화 몇 분 뒤에 같은 잡을 한 번 더 본다(automation#0).
 *
 * 시계가 이것 하나라 본 발화가 못 던지면 그 몫을 메울 호출이 없었다 — 깃헙이 3분 넘게 5xx 를 주거나(라우트의 재시도가
 * 그 안에 끝난다), Vercel 이 크론 하나를 아예 안 부르면(전달이 best effort, 문서 명시) 그날 지표·카더라·발송이 통째로
 * 빠지고 아무도 몰랐다. 만회 호출은 판단이 본 발화와 같다 — 같은 슬롯 경계로 '이미 돌았나'를 보므로 본 발화가 던졌으면
 * (돌고 있어도) 스스로 빠진다. 그 판단이 틀려 하나를 더 던져도 워크플로가 막는다 — 같은 워크플로는 한 번에 하나만 돌고(concurrency),
 * 기다렸다 시작한 쪽은 이 시간대를 이미 누가 처리했으면 빠진다(daily-update.yml guard). 2026-10-05 17:50 에 깃헙 실행 목록이 도는
 * 실행을 순간 빼고 돌려줘 만회가 하나를 더 던졌고, 둘이 나란히 돌다 손으로 취소했다.
 *
 * ⚠️ 아침은 늦출수록 개장(09:00) 전 브리핑이 밀린다. 20분이면 KRX 게이트(08:00)에서 덜 자는 만큼이라 거의 그대로다.
 * ⚠️ 토큰이 만료된 날은 만회도 같이 실패한다 — 그때를 위해 라우트가 운영자에게 알린다(route.ts alertOperator).
 */
export const CATCH_UP_MIN = 20;

/**
 * Vercel 크론 → 잡. 크론들이 같은 경로를 쓰므로 `x-vercel-cron-schedule` 헤더로 가른다.
 *
 * ⭐ **깃헙 예약은 셋 다 껐다(2026-08-29).** 여기 적힌 시각이 그 워크플로가 도는 유일한
 * 시각이다. `workflow_dispatch` 는 큐를 안 타서 생성과 시작이 같은 초라(실측), 적어 둔
 * 시각이 곧 실행 시작 시각이 된다.
 *
 * 층을 하나로 줄인 이유: 시계가 둘(깃헙 예약 + Vercel)이면 "누가 먼저 돌았나"를 매 경계
 * 마다 따져야 하고, 그 경계에서 중복 발송·누락이 계속 나왔다. 시계를 하나로 두면 그
 * 질문 자체가 사라진다. 되돌릴지 재려고 제품과 무관한 카나리를 매시 :23 에 8일 돌려
 * 봤지만 190시간에 47번뿐이었다(매시라면 190번, 전달률 25%). 회복 기색이 없어
 * 되돌리지 않기로 하고 카나리도 걷었다(2026-09-06).
 *
 * 발사는 아침 06:10 · 저녁 17:10 KST 다. 2026-09-23 에 둘 다 30분(06:30 · 17:30), 10-16 에 저녁 20분, 10-17 에 아침
 * 20분을 더 당겼다. 그전 07:00·18:00 에서는
 * 아침 국장 카더라 요약이 개장(09:00) 뒤로 밀리는 날이 늘었다 — 9/16~9/22 아침 여섯 번 중
 * 두 번, 9/23 은 09:36. 같은 여섯 번을 30분 당겨 재현하면 08:31~08:52 다.
 * 저녁은 2026-10-16 에 17:10 으로 20분 더 당겼다. 저녁 화면이 밤 21시 방문 봉우리(평일 시간당 21.9명) 앞에
 * 오게 하려는 것이다 — 10-08~10-16 저녁 일곱 번 중 브리핑이 19:39~21:09 였고 세 번은 20:46 이후였다.
 * ⚠️ 저녁은 야후 지수 종가 하한(16:00 KST)이 바닥이다. 17:10 이면 70분 남는다.
 * 아침 06:10 은 #748(아침 화면을 KRX 08:00 자료까지 합쳐 한 번에 바꾸고, 카더라 블록 중간의 08:00 대기를 걷음) 뒤라
 * 당긴 만큼 카더라 일이 앞당겨진다 — 09-26~10-16 아침 21회를 다시 짜 보면 한 번에 바뀌는 시각이 08:09~08:51 에서
 * 08:09~08:31 로(중앙 14분 · 최대 20분) 당겨진다.
 * ⚠️ 국장 미리보기는 발사를 따라오지 않는다. 따로 잡(daily-update.yml 의 kr_preview)이 **06:30 KST 까지 기다렸다**
 *    핀허브 종가를 받는다 — 06:30 발사 때(06:32~06:34)와 같은 시각이고, 미 서머타임이 끝나도(11월 첫 일요일 뒤 마감
 *    06:00 KST) 마감 30분 뒤다. 발사 3분 뒤에 바로 받으면 겨울엔 마감 13분 뒤라 종가가 굳었는지에 기대야 했다.
 *    fetch_kr_preview.py 는 시각을 확인하지 않으므로 그 대기를 걷으면 겨울에 장중 값이 '밤사이'로 들어갈 수 있다.
 * ⚠️ 더 당기면 아침 카더라 화면의 글 마감도 같이 일러진다(06:10 이면 06:25 쯤). 겨울엔 미장 마감(06:00) 직후 시황
 *    글이 아침 화면에서 빠지고 저녁으로 넘어간다. 이득도 적다 — 화면은 KRX 08:00 자료까지 합쳐 바뀌어 08:05~08:09 쯤이
 *    바닥이고, 06:10 부터는 배당 잡의 08:00 뒤 몫이 끝을 정하는 날이 더 많다.
 * ⚠️ (디시 감성은 2027-01-02 점수 · 화면에서 내렸다 — 되살릴 때 볼 것.) 디시 감성 표본은 실행 직전 두 시간이라 발사를 옮기면 같이 움직인다. 눈금은
 *    17:45~20:00 표본으로 잡았는데, 저녁을 30분 당기면 그 스텝이 평균 19:58 → 19:28 로 오고,
 *    17:10 으로 20분 더 당기면 19:08 안팎이다.
 *    눈금을 다시 잡을 일이 생기면 이 값부터 확인할 것.
 * ⚠️ `fireUtc` 는 발사 시각이 아니라 **슬롯의 경계**다. 경계는 발사보다 **반드시 앞**이어야
 *    한다 — 같거나 뒤면 `sinceIso` 가 경계를 미래로 보고 하루를 빼고, 그러면 직전 슬롯의
 *    실행이 '이미 처리됨'으로 잡혀 이 슬롯이 통째로 안 돈다. 크론 전달이 밀리초만 일러도
 *    그렇게 된다. **발사를 옮기면 경계도 같이 옮기고 30분 여유를 둘 것.**
 *    (예전 이 자리에는 "발사를 옮겨도 여기는 그대로 둔다"고 적혀 있었다. 한 시간 넘게
 *    옮길 때나 맞는 말이고, 30분 당기면 경계와 발사가 정확히 겹친다.)
 *    tests/cron-schedule.test.ts 가 이 여유를 검사한다.
 */
const DAILY = "daily-update.yml";
const BROADCAST = "telegram-broadcast.yml";
const SCAN = "us-dict-scan.yml";
const KRX_REFETCH = "krx-refetch.yml";

/**
 * KRX 아침 자료 다시 받기가 기다리는 끝(KST HH:MM). 워크플로가 이 시각까지 데일리 파이프라인과 KRX 를 기다린다.
 *
 * 2026-12 의 아침 장애 셋은 08:56 · 09:18 · 09:56 에 풀렸다. 11:30 이면 그 둘째로 긴 것의 두 배쯤이고, 넘기면 저녁
 * 실행(17:10)이 받는다. 워크플로의 timeout-minutes(240)가 발사(08:45)부터 이 시각까지와 받는 시간을 덮어야 한다 —
 * tests/krx-refetch.test.ts 가 본다.
 */
export const KRX_REFETCH_UNTIL = "11:30";

/** 채널 발송 잡. 세 크론(수 12:30 · 토 10:30 · 일 21:00 KST)이 이 하나를 같이 쓴다. */
const BROADCAST_JOB: Job = {
  key: "broadcast",
  label: "채널 발송",
  workflow: BROADCAST,
  // KST 자정. 그날 실행이 하나라도 있으면(손으로 돌린 것 포함) 안 던진다.
  // 발송을 끈 미리보기만은 안 센다(PREVIEW_RUN_TITLE).
  fireUtc: "15:00",
  inputs: (now) => ({ send: "true", format: broadcastFormat(now) }),
};

const PIPELINE_MORNING: Job = {
  key: "pipeline-morning",
  label: "파이프라인 아침",
  workflow: DAILY,
  fireUtc: "20:30",
  // ⭐ `slot` 은 워크플로가 아침·저녁을 가르는 유일한 표시다. **주말에는 `broadcast` 가
  //    둘 다 'none' 이라 그것만으로는 못 가른다.** 뉴스 감성 · 국장 미리보기처럼 슬롯을 가리는 스텝이 이걸 본다.
  inputs: (now) => ({ broadcast: isKstWeekday(now) ? "morning" : "none", slot: "morning" }),
};

const PIPELINE_EVENING: Job = {
  key: "pipeline-evening",
  label: "파이프라인 저녁",
  workflow: DAILY,
  fireUtc: "07:30",
  inputs: (now) => ({ broadcast: isKstWeekday(now) ? "evening" : "none", slot: "evening" }),
};

/** 본 잡과 경계·입력이 같은 만회 잡(CATCH_UP_MIN). */
const catchUp = (job: Job): Job => ({ ...job, key: `${job.key}-catchup`, label: `${job.label}(만회)`, catchUp: true });

export const CRON_TO_JOB: Record<string, Job> = {
  // ── 파이프라인. 여기 적힌 시각이 이 워크플로가 도는 유일한 시각이다. ──
  "10 21 * * *": PIPELINE_MORNING,
  "10 8 * * *": PIPELINE_EVENING,
  // 만회 — 본 발화 20분 뒤(06:30 · 17:30 KST). 본 발화가 던졌으면 스스로 빠진다(CATCH_UP_MIN 주석).
  "30 21 * * *": catchUp(PIPELINE_MORNING),
  "30 8 * * *": catchUp(PIPELINE_EVENING),

  // ── 채널 발송(주중 점검 · 이번 주 미장 흐름 · 한 주 정리). 요일마다 시각이 다르다. ──
  //
  // ⚠️ 요일이 곧 포맷이다 — 수=midweek · 토=us_weekend · 일=weekly2(broadcastFormat). 세 크론의
  //    UTC 요일이 KST 로도 같은 날이라(03:30Z=12:30 · 01:30Z=10:30 · 12:00Z=21:00 KST) 요일 판정은 그대로다.
  //
  // 시각은 GA4 요일×시간 실측(2026-08-14~09-10, 스파이크 3일 제외)으로 골랐다. 셋 다 14:00 이었는데
  // 수요일은 12~13시가 시간당 20명, 14시가 14명이고, 토요일은 12~13시가 9명으로 하루 바닥이라
  // 오전 10~11시(15~16명)로, 일요일은 21시(18명)가 주말 통틀어 유일한 봉우리라 거기로 옮겼다.
  // 재료는 수·토 글이 그날 아침 실행(07:00 시작 · ~08:27 완료)이 채운 것이라 당겨도 같고(이 워크플로는
  // 수집을 안 하므로 10:30 과 14:00 이 보는 DB 는 같다 · 다음 수집은 18:00 실행). 일요일 글의 창은
  // 보내는 시각까지지만(2026-10-18) 그 DB 도 일요일 저녁 실행이 모은 글에서 멈춰 있어 늦춰도 그대로다.
  "30 3 * * 3": BROADCAST_JOB,
  "30 1 * * 6": BROADCAST_JOB,
  "0 12 * * 0": BROADCAST_JOB,

  // ── 주 1회 사전 후보 스캔. 월 10:00 KST. ──
  "0 1 * * 1": {
    key: "us-dict-scan",
    label: "미국 종목 사전 스캔",
    workflow: SCAN,
    fireUtc: "15:00", // KST 자정(위 발송과 같은 이유)
    inputs: () => ({}),
  },

  // ── KRX 아침 자료 다시 받기. 매일 08:45 KST. ──
  //
  // KRX 가 08:00 공표 때 답하지 않은 날(2026-12 에 세 번) 아침 실행이 못 받은 자료를, KRX 가 돌아온 오전에 다시 받는다
  // (.github/workflows/krx-refetch.yml). **평소엔 던져도 일이 없다** — 워크플로가 밀린 것이 없음을 재고 끝난다(설치 40초쯤 + 재기).
  // 그 판단을 여기서 하지 않는 까닭: 무엇이 밀렸나는 DB 의 자료일을 KRX 휴장일 달력으로 재야 알고, 그 셈은 파이프라인
  // (data-pipeline/common/krx_refetch.py)에 하나만 둔다.
  //
  // 08:45 인 까닭: 아침 실행은 대개 08:08~08:36 에 끝난다(2026-11~12 실측). 더 늦게 끝나는 날은 워크플로가 끝나기를
  // 기다렸다 잰다 — 그러니 발사를 늦출 이유가 없고, 당기면 평소에도 기다리는 시간만 는다.
  // 경계는 KRX 공표 시각(08:00 KST = 23:00Z)이다. 그 뒤에 손으로 돌린 실행이 있으면 안 던진다. 주말에도 던진다 — 금요일치는
  // 토요일 아침에 들어오고, 일 · 월요일은 잴 것이 이미 있어 그대로 끝난다.
  // 만회 크론은 없다. 못 던져도 저녁 실행이 같은 자료를 받는다(ifMissed).
  "45 23 * * *": {
    key: "krx-refetch",
    label: "KRX 아침 자료 다시 받기",
    workflow: KRX_REFETCH,
    fireUtc: "23:00",
    inputs: () => ({ until: KRX_REFETCH_UNTIL }),
    ifMissed: "그대로 두어도 저녁 실행이 같은 자료를 받습니다.",
  },
};

/** 이 잡이 못 던진 몫을 다시 볼 만회 크론이 있나 — 알림이 '기다리면 된다'와 '손으로 돌려야 한다'를 가른다. */
export function hasCatchUp(job: Job): boolean {
  return !job.catchUp && Object.values(CRON_TO_JOB).some((j) => j.catchUp && j.key === `${job.key}-catchup`);
}

export function resolveJob(schedule: string | null): Job | null {
  if (!schedule) return null;
  return CRON_TO_JOB[schedule.trim()] ?? null;
}

/**
 * 가장 가까운 **과거**의 슬롯 경계(ISO). 이 시각 뒤에 생긴 실행이 있으면 슬롯은 처리된 것이다.
 *
 * 두 크론 다 자기 슬롯 경계보다 늦게 울리므로 보통은 같은 날짜지만, 값을 바꾸거나 호출이
 * 밀려 자정을 넘길 수 있어 미래로 계산되면 하루를 뺀다.
 */
export function sinceIso(fireUtc: string, now: Date): string {
  const [h, m] = fireUtc.split(":").map(Number);
  const fire = new Date(
    Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate(), h, m, 0, 0),
  );
  if (fire.getTime() > now.getTime()) fire.setUTCDate(fire.getUTCDate() - 1);
  return fire.toISOString().replace(/\.\d{3}Z$/, "Z");
}

/**
 * 한국 시각 기준 평일인가. 발송을 결정하는 데만 쓴다.
 *
 * ⚠️ 주말에는 발송을 none 으로 낮춰야 한다. 예약 실행의 발송 조건에는 평일 게이트가
 *    붙어 있지만, 수동 실행에서 넘기는 `broadcast` 입력은 **사람이 명시적으로 고른 것**이라
 *    그 게이트를 지나친다(그렇게 설계했다). 이 시계는 사람이 아니므로 요일을 스스로 본다.
 *    주말에 온도가 금요일 값 그대로인 글을 보내면 뮤트로 가는 지름길이다.
 */
export function isKstWeekday(now: Date): boolean {
  return kstDay(now) >= 1 && kstDay(now) <= 5;
}

/** 한국 시각 기준 일요일인가. */
export function isKstSunday(now: Date): boolean {
  return kstDay(now) === 0;
}

/**
 * 채널 발송 포맷. 요일이 곧 포맷이다 — 수=주중 점검 · 토=이번 주 미장 흐름 · 일=한 주 정리와 다음 주 일정.
 * 크론이 수·토·일에만 울리므로 나머지 요일은 오지 않지만, 오면 수요일 글로 둔다(값이 비면 워크플로가 기본값을 쓴다).
 */
export function broadcastFormat(now: Date): "midweek" | "us_weekend" | "weekly2" {
  const day = kstDay(now);
  if (day === 0) return "weekly2";
  if (day === 6) return "us_weekend";
  return "midweek";
}

function kstDay(now: Date): number {
  return new Date(now.getTime() + 9 * 60 * 60 * 1000).getUTCDay(); // 0=일 … 6=토
}

/**
 * 아무것도 보내지도 쓰지도 않는 실행의 제목 머리. telegram-broadcast.yml 의 `run-name` 이
 * send 를 끈 수동 실행(미리보기)에 붙이고, 실행 목록에는 `display_title` 로 온다.
 *
 * ⚠️ 이 실행은 '이미 처리됨'으로 세지 않는다. 기본값(send 끔)으로 손으로 돌려 본 미리보기가
 *    그날 몫으로 잡히면 정작 발송 크론이 안 던지고, 그날 글이 **한 통도** 안 나간다. 경계를
 *    KST 자정으로 둔 까닭(두 번 나가지 않게)과 반대 결과다. 워크플로 안의 게이트도 같은
 *    제목을 빼고 센다. 머리를 바꾸면 셋을 같이 고칠 것 — tests/cron-schedule.test.ts 가 본다.
 */
export const PREVIEW_RUN_TITLE = "미리보기";

/** 실행 목록에서 이 몫의 실행이 있는지 본다. 결과(성공·실패)는 보지 않는다 — 위 주석 참고.
 *  미리보기(PREVIEW_RUN_TITLE)만 뺀다. 제목이 없는 실행은 예전처럼 센다.
 */
export function hasRunSince(
  runs: { created_at: string; html_url?: string; conclusion?: string | null; display_title?: string }[],
  since: string,
): { covered: boolean; url?: string } {
  const hit = runs.find(
    (r) => r.created_at >= since && !(r.display_title ?? "").startsWith(PREVIEW_RUN_TITLE),
  );
  return hit ? { covered: true, url: hit.html_url } : { covered: false };
}
