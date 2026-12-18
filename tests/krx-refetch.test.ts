/**
 * KRX 아침 자료 다시 받기 — 시계(lib/cron-schedule.ts) · 워크플로(.github/workflows/krx-refetch.yml) · 판단부
 * (data-pipeline/common/krx_refetch.py)가 서로 맞는지.
 *
 * 셋이 어긋나면 **조용히 아무것도 안 받는다.** 판단부가 '이 스크립트를 돌려라'고 준 이름에 맞는 스텝이 없으면 그 자료만
 * 빠지고, 스텝의 조건이 다른 이름을 보면 영영 안 돈다. 반대로 받은 것이 없는데 화면을 비우면 첫 줄 '업데이트' 라벨만
 * 늦은 시각으로 바뀐다. 판단 자체(무엇이 밀렸나 · 무엇을 받았나)는 data-pipeline/tests/test_krx_refetch.py 가 본다.
 * 돌리는 법: `npm test`.
 */
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { chmodSync, existsSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, it } from "node:test";

import { CRON_TO_JOB, hasCatchUp, KRX_REFETCH_UNTIL, resolveJob } from "../lib/cron-schedule.ts";
import { parseRevalidatePaths, TOP_SEGMENTS } from "../lib/revalidate-paths.ts";

const read = (p: string) => readFileSync(new URL(`../${p}`, import.meta.url), "utf8");
const WORKFLOW = "krx-refetch.yml";
const wf = read(`.github/workflows/${WORKFLOW}`);
const core = read("data-pipeline/common/krx_refetch.py");
const cli = read("data-pipeline/scripts/krx_refetch.py");

type Cron = { path: string; schedule: string };
const crons: Cron[] = JSON.parse(read("vercel.json")).crons;
const mine = crons.filter((c) => resolveJob(c.schedule)?.workflow === WORKFLOW);
const hm = (s: string) => Number(s.slice(0, 2)) * 60 + Number(s.slice(3));
/** "M H * * *" 의 하루 중 분(UTC). */
const fireMin = (schedule: string) => {
  const [m, h] = schedule.split(" ").map(Number);
  return h * 60 + m;
};
/** 하루 중 분(UTC)을 KST 로. */
const kst = (min: number) => (min + 9 * 60) % 1440;

type Step = { name: string; id?: string; if?: string; body: string };
/** 워크플로를 스텝으로 자른다. 들여쓰기 여섯 칸의 `- name:` 이 스텝 머리다. */
function steps(): Step[] {
  const heads = [...wf.matchAll(/\n {6}- name: (.+)\n/g)];
  return heads.map((h, i) => {
    const s = wf.slice(h.index!, i + 1 < heads.length ? heads[i + 1].index! : wf.length);
    return { name: h[1].trim(), id: s.match(/\n {8}id: (\S+)/)?.[1], if: s.match(/\n {8}if: (.+)/)?.[1], body: s };
  });
}
const all = steps();
const at = (id: string) => {
  const i = all.findIndex((s) => s.id === id);
  assert.ok(i >= 0, `id 가 ${id} 인 스텝이 없다`);
  return i;
};
const scriptOf = (s: Step) => s.body.match(/python data-pipeline\/scripts\/(\w+\.py)/)?.[1];
/** 판단부가 고른 스크립트만 도는 스텝 — 조건이 plan 의 scripts 를 본다. */
const fetchSteps = all.filter((s) => s.if?.includes("steps.plan.outputs.scripts"));

/** 판단부 TARGETS 의 (묶음 상수 · 스크립트) — 적힌 순서대로. */
const targets = [...core.matchAll(/^ {4}Target\((?:"\w+"|MOVE_REASON_RATES), "[^"]+", (\w+), "(\w+\.py)"/gm)].map((m) => ({ group: m[1], script: m[2] }));
const groupNames = Object.fromEntries([...core.matchAll(/^(PRICES|INDICATORS|ETF) = "(\w+)"$/gm)].map((m) => [m[1], m[2]]));
/** 판단부 PATHS — 묶음 → 비울 화면. */
const pathsBlock = core.slice(core.indexOf("PATHS: dict"), core.indexOf("\n}\n", core.indexOf("PATHS: dict")));
const groupPaths = Object.fromEntries(
  [...pathsBlock.matchAll(/^ {4}(\w+): \((.+)\),$/gm)].map((m) => [m[1], [...m[2].matchAll(/"([^"]+)"/g)].map((x) => x[1])]),
);

describe("시계 — Vercel 크론이 워크플로를 던진다", () => {
  it("크론이 하나 걸려 있고, 그 잡이 던지는 파일이 있다", () => {
    assert.equal(mine.length, 1, `vercel.json 에 ${WORKFLOW} 를 던지는 크론이 ${mine.length}개`);
    assert.ok(/^on:\n {2}workflow_dispatch:\n/m.test(wf), "workflow_dispatch 로 받지 않는다");
    assert.ok(!/^\s+schedule:/m.test(wf), "깃헙 예약을 쓰지 않는다 — 시계는 lib/cron-schedule.ts 하나다");
  });

  it("시계가 넘기는 입력은 워크플로가 전부 받는다 — 모르는 입력이면 깃헙이 422 로 거절한다", () => {
    const declared = [...wf.slice(wf.indexOf("    inputs:"), wf.indexOf("\nconcurrency:")).matchAll(/^ {6}(\w+):$/gm)].map((m) => m[1]);
    const sent = Object.keys(CRON_TO_JOB[mine[0].schedule].inputs(new Date("2026-12-18T23:45:00Z")));
    assert.deepEqual(sent, ["until"]);
    for (const k of sent) assert.ok(declared.includes(k), `워크플로에 입력 ${k} 가 없다: ${declared.join(", ")}`);
  });

  it("KRX 공표(08:00 KST = 23:00Z) 뒤에 던지고, 경계는 그 공표 시각이다", () => {
    const job = CRON_TO_JOB[mine[0].schedule];
    assert.equal(job.fireUtc, "23:00");
    const gap = fireMin(mine[0].schedule) - hm(job.fireUtc);
    assert.ok(gap >= 30 && gap <= 120, `경계와 발사 사이 ${gap}분`);
  });

  it("아침 파이프라인 발사보다 두 시간 넘게 뒤다 — 그 실행이 KRX 스텝을 돌 틈이 있어야 한다", () => {
    const morning = crons.filter((c) => CRON_TO_JOB[c.schedule]?.inputs(new Date()).slot === "morning").map((c) => fireMin(c.schedule));
    assert.ok(morning.length >= 1);
    for (const m of morning) assert.ok(fireMin(mine[0].schedule) - m >= 120, `아침 발사 ${m}분`);
  });

  it("기다리는 끝(until)은 발사 뒤이고, 잡 제한 시간이 그때까지와 받는 시간을 덮는다", () => {
    const sent = CRON_TO_JOB[mine[0].schedule].inputs(new Date()).until;
    assert.equal(sent, KRX_REFETCH_UNTIL);
    assert.match(sent, /^([01]\d|2[0-3]):[0-5]\d$/);
    const wait = hm(sent) - kst(fireMin(mine[0].schedule));
    assert.ok(wait >= 60, `발사부터 기한까지 ${wait}분`);
    const limit = Number(wf.match(/\n {4}timeout-minutes: (\d+)/)?.[1]);
    assert.ok(limit >= wait + 60, `timeout-minutes ${limit} 이 기다림 ${wait}분 + 받는 시간을 못 덮는다`);
    // 저녁 실행(17:10 KST)이 같은 표를 쓰기 전에 끝나야 한다.
    const evening = crons.filter((c) => CRON_TO_JOB[c.schedule]?.inputs(new Date()).slot === "evening").map((c) => kst(fireMin(c.schedule)));
    assert.ok(kst(fireMin(mine[0].schedule)) + limit <= Math.min(...evening), "제한 시간이 저녁 실행과 겹친다");
  });

  it("만회 크론이 없고, 못 던졌을 때 알림이 '손으로 돌려라'고 하지 않는다 — 저녁 실행이 같은 자료를 받는다", () => {
    const job = CRON_TO_JOB[mine[0].schedule];
    assert.equal(hasCatchUp(job), false);
    assert.ok(job.ifMissed && job.ifMissed.includes("저녁 실행"), job.ifMissed);
    // 라우트가 그 문구를 쓴다.
    assert.ok(read("app/api/cron/pipeline/route.ts").includes("job.ifMissed"), "라우트가 ifMissed 를 안 쓴다");
  });
});

describe("워크플로 스텝 ↔ 판단부 TARGETS", () => {
  it("판단부가 고를 수 있는 스크립트마다 스텝이 하나씩 있고 순서가 같다", () => {
    assert.ok(targets.length >= 12, `TARGETS 를 ${targets.length}줄만 읽었다`);
    assert.deepEqual(fetchSteps.map(scriptOf), [...new Set(targets.map((t) => t.script))]);
  });

  it("스텝의 조건이 보는 이름과 돌리는 스크립트가 같다 — 다르면 그 스텝은 영영 안 돈다", () => {
    for (const s of fetchSteps) {
      assert.equal(s.if?.match(/contains\(fromJSON\(steps\.plan\.outputs\.scripts \|\| '\[\]'\), '(\w+\.py)'\)/)?.[1], scriptOf(s), s.name);
    }
  });

  it("받는 스텝은 KRX 가 답할 때만 돌고, 하나가 죽어도 나머지가 간다", () => {
    for (const s of fetchSteps) {
      assert.ok(s.if?.includes("steps.krx.outputs.up == 'true'"), `${s.name}: KRX 대기 결과를 안 본다`);
      assert.ok(/\n {8}continue-on-error: true\n/.test(s.body), `${s.name}: continue-on-error 가 없다`);
      assert.ok(/\n {8}timeout-minutes: \d+\n/.test(s.body), `${s.name}: 제한 시간이 없다`);
    }
  });

  it("등락 이유는 등락률만 채운다 — --fill-only 가 빠지면 LLM 으로 이유를 다시 만든다", () => {
    const s = fetchSteps.find((x) => scriptOf(x) === "generate_move_reasons.py")!;
    assert.match(s.body, /generate_move_reasons\.py --fill-only\n/);
    // 종가 이력이 먼저다. 등락률은 그 표에서 읽는다.
    assert.ok(fetchSteps.findIndex((x) => scriptOf(x) === "fetch_krx_price_history.py") < fetchSteps.indexOf(s));
  });

  it("차례 — 대기 · 계획 · KRX 대기 · 받기 · 무엇을 받았나 · 점수 · 브리핑 · 비우기", () => {
    const order = ["idle", "plan", "krx", fetchSteps[0].id!, fetchSteps.at(-1)!.id!, "gained", "calculate_score", "generate_daily_summary", "busy", "revalidate"];
    const idx = order.map(at);
    assert.deepEqual(idx, [...idx].sort((a, b) => a - b), order.join(" → "));
    assert.equal(at("revalidate"), all.length - 1, "비우기가 마지막 스텝이 아니다");
  });

  it("밀린 것이 없으면 KRX 대기부터 전부 건너뛴다", () => {
    assert.equal(all[at("plan")].if, "steps.idle.outputs.idle == 'true'");
    assert.equal(all[at("krx")].if, "steps.plan.outputs.any == 'true'");
    assert.ok(all[at("gained")].if?.includes("steps.krx.outputs.up == 'true'"));
    for (const s of all.slice(at("gained") + 1)) assert.ok(s.if?.includes("steps."), `${s.name}: 조건이 없다`);
  });

  it("워크플로가 보는 묶음 출력은 판단부의 묶음 이름과 같다", () => {
    const used = new Set([...wf.matchAll(/steps\.gained\.outputs\.(\w+)/g)].map((m) => m[1]));
    const known = new Set(["any", ...Object.values(groupNames)]);
    assert.equal(Object.keys(groupNames).length, 3);
    for (const u of used) assert.ok(known.has(u), `gained 에 없는 출력: ${u}`);
    assert.ok(used.has(groupNames.INDICATORS) && used.has("any"));
  });

  it("점수는 지표를 받았을 때만 다시 계산하고, 브리핑은 점수가 계산됐을 때만 다시 쓴다", () => {
    assert.ok(all[at("calculate_score")].if?.includes(`steps.gained.outputs.${groupNames.INDICATORS} == 'true'`));
    assert.match(all[at("calculate_score")].body, /python data-pipeline\/scripts\/calculate_score\.py\n/);
    assert.ok(all[at("generate_daily_summary")].if?.includes("steps.calculate_score.outcome == 'success'"));
    assert.match(all[at("generate_daily_summary")].body, /python data-pipeline\/scripts\/generate_daily_summary\.py\n/);
  });

  it("화면은 받은 것이 있고 데일리 파이프라인이 안 돌 때만, 판단부가 적은 파일대로 비운다", () => {
    const rv = all[at("revalidate")];
    assert.ok(rv.if?.includes("steps.gained.outputs.any == 'true'") && rv.if?.includes("steps.busy.outputs.busy != 'true'"), rv.if);
    const file = cli.match(/^PATHS_FILE = "([\w.-]+)"$/m)?.[1];
    assert.ok(file && rv.body.includes(`"$RUNNER_TEMP/${file}"`), `비우기 스텝이 ${file} 을 안 읽는다`);
    assert.ok(rv.body.includes('bash scripts/revalidate.sh "${paths[@]}"'), "경로를 배열로 넘기지 않는다(대괄호가 글롭으로 풀린다)");
    assert.ok(!/revalidate\.sh\s*\n/.test(rv.body.replace('revalidate.sh "${paths[@]}"', "")), "인자 없는 비우기(전부 비우기)가 있다");
  });

  it("알림도 발송도 없다 — 이슈를 열 권한 · 채널 토큰이 없다", () => {
    const perms = wf.slice(wf.indexOf("    permissions:"), wf.indexOf("    env:"));
    assert.deepEqual([...perms.matchAll(/^ {6}([\w-]+): (\w+)/gm)].map((m) => `${m[1]}:${m[2]}`), ["contents:read", "actions:read"]);
    const code = wf.split("\n").filter((l) => !/^\s*#/.test(l)).join("\n");
    assert.ok(!/gh issue|TELEGRAM_|issues: write/.test(code));
  });
});

describe("비울 화면(PATHS)", () => {
  const groups = Object.keys(groupNames);

  it("묶음마다 화면이 적혀 있고, 비우기 라우트가 받는 꼴이다", () => {
    assert.deepEqual(Object.keys(groupPaths).sort(), [...groups].sort());
    for (const [g, list] of Object.entries(groupPaths)) {
      assert.ok(list.length >= 1, g);
      const parsed = parseRevalidatePaths({ paths: list.filter((p) => !p.includes("[")), routes: list.filter((p) => p.includes("[")) });
      assert.ok(!("reason" in parsed), `${g}: ${"reason" in parsed ? parsed.reason : ""}`);
    }
  });

  it("적힌 화면이 실제로 있다", () => {
    for (const p of Object.values(groupPaths).flat()) {
      const top = p === "/" ? "/" : `/${p.split("/")[1]}`;
      assert.ok((TOP_SEGMENTS as readonly string[]).includes(top), `최상위 자리가 아니다: ${p}`);
      const dir = p === "/" ? "app" : `app${p}`;
      assert.ok(existsSync(new URL(`../${dir}/page.tsx`, import.meta.url)), `${dir}/page.tsx 가 없다`);
    }
  });

  it("아침에 한 번만 바뀌는 화면은 건드리지 않는다 — 미리보기(06:31) · 데일리 노트", () => {
    const flat = Object.values(groupPaths).flat();
    for (const p of ["/preview", "/daily"]) assert.ok(!flat.some((x) => x === p || x.startsWith(`${p}/`)), p);
  });

  it("지표 묶음은 홈만 비운다 — 점수 · 지표 값을 읽는 화면이 홈뿐이다(lib/data.ts)", () => {
    assert.deepEqual(groupPaths.INDICATORS, ["/"]);
  });
});

describe("scripts/wait-pipeline-idle.sh — 데일리 파이프라인이 끝날 때까지", () => {
  const SCRIPT = fileURLToPath(new URL("../scripts/wait-pipeline-idle.sh", import.meta.url));

  /**
   * `gh` 를 흉내 낸다. 실행 목록을 busyPolls 번째까지는 '도는 실행 하나(finalize 전)'로, 그 뒤로는 '없음'으로 답한다.
   * fail 이면 깃헙을 못 읽는 것으로 답한다.
   */
  function run(untilHm: string, opts: { busyPolls: number; fail?: boolean }) {
    const dir = mkdtempSync(join(tmpdir(), "idle-"));
    const count = join(dir, "count");
    writeFileSync(count, "0");
    const gh = join(dir, "gh");
    writeFileSync(
      gh,
      `#!/usr/bin/env bash
[ -n "\${GH_FAIL:-}" ] && exit 1
case "$2" in
  */workflows/daily-update.yml/runs*)
    n=$(cat "$GH_COUNT"); echo $((n + 1)) > "$GH_COUNT"
    [ "$n" -lt "$GH_BUSY_POLLS" ] && echo 111
    exit 0 ;;
  */runs/111/jobs*) echo in_progress ;;
esac
`,
    );
    chmodSync(gh, 0o755);
    const r = spawnSync("bash", untilHm ? [SCRIPT, untilHm] : [SCRIPT], {
      env: {
        NODE_ENV: "test",
        PATH: `${dir}:${process.env.PATH ?? "/usr/bin:/bin"}`,
        GITHUB_REPOSITORY: "o/r",
        GH_COUNT: count,
        GH_BUSY_POLLS: String(opts.busyPolls),
        POLL_SEC: "0",
        ...(opts.fail ? { GH_FAIL: "1" } : {}),
      },
      encoding: "utf8",
    });
    return { status: r.status, polls: Number(readFileSync(count, "utf8")), out: r.stdout + r.stderr };
  }

  /** 지금부터 5분 뒤의 KST HH:MM. 자정을 넘기면 null(그 5분 동안은 그 경우를 건너뛴다). */
  function soon(): string | null {
    const t = new Date(Date.now() + 9 * 3600_000);
    const min = t.getUTCHours() * 60 + t.getUTCMinutes() + 5;
    return min >= 1440 ? null : `${String(Math.floor(min / 60)).padStart(2, "0")}:${String(min % 60).padStart(2, "0")}`;
  }

  it("도는 실행이 없으면 바로 0", () => {
    const r = run("", { busyPolls: 0 });
    assert.equal(r.status, 0, r.out);
    assert.equal(r.polls, 1);
  });

  it("돌고 있으면 끝날 때까지 다시 보고 0", (t) => {
    const until = soon();
    if (!until) return t.skip("KST 자정 직전");
    const r = run(until, { busyPolls: 3 });
    assert.equal(r.status, 0, r.out);
    assert.equal(r.polls, 4);
  });

  it("기한 없이 불렀는데 돌고 있으면 기다리지 않고 1", () => {
    const r = run("", { busyPolls: 99 });
    assert.equal(r.status, 1, r.out);
    assert.equal(r.polls, 1);
  });

  it("기한이 이미 지났으면 기다리지 않고 1", () => {
    const r = run("00:00", { busyPolls: 99 });
    assert.equal(r.status, 1, r.out);
    assert.equal(r.polls, 1);
  });

  it("깃헙을 못 읽으면 안 도는 것으로 보고 0 — scripts/pipeline-busy.sh 와 같은 쪽", () => {
    assert.equal(run("", { busyPolls: 99, fail: true }).status, 0);
  });

  it("기한을 못 읽으면 2", () => {
    assert.equal(run("25:99", { busyPolls: 0 }).status, 2);
  });

  it("워크플로는 입력을 그대로 넘기고, 끝난 쪽만 계획으로 간다", () => {
    const idle = all[at("idle")];
    assert.ok(idle.body.includes('bash scripts/wait-pipeline-idle.sh "$UNTIL"'));
    assert.ok(idle.body.includes("GH_TOKEN: ${{ secrets.GITHUB_TOKEN }}"), "GH_TOKEN 이 없으면 늘 '안 도는 것'으로 읽는다");
    assert.match(wf, /\n {6}UNTIL: \$\{\{ github\.event\.inputs\.until \}\}\n/);
  });
});
