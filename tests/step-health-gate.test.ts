/**
 * .github/workflows/daily-update.yml — 배당 잡의 알림 둘은 한 번 실패로 이슈를 열지 않는다(2026-12-13 #858).
 *
 * 요약 스텝(Summarize 배당주 수집 · Summarize ETF 수집)이 data-pipeline/scripts/step_health.py 에 스텝 결과를 넘기고,
 * 그 판정(마지막 성공이 이틀 넘게 전인 스텝만)으로 알림 스텝을 켠다. 판정을 못 하면 예전처럼 실패를 전부 알린다.
 * 여기서는 요약 스텝 본문을 그대로 bash 로 돌려 그 배선을 본다 — python 과 timeout 은 흉내 낸다(판정 자체는 pytest 가 본다).
 * 돌리는 법: `npm test`.
 */
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { chmodSync, existsSync, mkdirSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, it } from "node:test";

const read = (p: string) => readFileSync(new URL(`../${p}`, import.meta.url), "utf8");
const wf = read(".github/workflows/daily-update.yml");

/** 잡 하나의 본문(다음 잡 머리 앞까지). */
function job(name: string): string {
  const start = wf.indexOf(`\n  ${name}:\n`);
  assert.ok(start >= 0, `잡 ${name} 이 없다`);
  const next = wf.slice(start + 1).search(/\n {2}[a-z_]+:\n/);
  return next < 0 ? wf.slice(start) : wf.slice(start, start + 1 + next);
}

/** 그 이름으로 시작하는 스텝의 본문(다음 스텝 머리 앞까지). */
function step(body: string, name: string): string {
  const start = body.indexOf(`\n      - name: ${name}`);
  assert.ok(start >= 0, `스텝 ${name} 이 없다`);
  const next = body.slice(start + 1).search(/\n {6}- name: /);
  return next < 0 ? body.slice(start) : body.slice(start, start + 1 + next);
}

const dividend = job("dividend");

const GROUPS = [
  { summarize: "Summarize 배당주 수집", alert: "Alert on 배당주 failure", id: "dividend_health", group: "dividend", label: "배당주", env: "DIVIDEND_FAILED_SCRIPTS", count: 10 },
  { summarize: "Summarize ETF 수집", alert: "Alert on ETF 수집 failure", id: "etf_health", group: "etf", label: "ETF 자금 흐름", env: "ETF_FAILED_SCRIPTS", count: 3 },
];

const quoted = (body: string, name: string) => body.match(new RegExp(`\\n {10}${name}=\\((.+)\\)\\n`))![1].match(/"[^"]*"/g)!.map((s) => s.slice(1, -1));

type Run = { status: number | null; output: string; env: string; args: string[]; stdout: string };

/** 요약 스텝 본문을 돌린다. fail 에 적은 스텝 id 만 failure 다. python 은 verdict 를 --out 파일에 쓰고 exit 로 끝난다. */
function summarize(g: (typeof GROUPS)[number], fail: string[], py: { verdict?: string; exit?: number; timeoutMissing?: boolean }): Run {
  const script = step(dividend, g.summarize)
    .split("run: |\n")[1]
    .replace(/^ {10}/gm, "")
    .replace(/\$\{\{ steps\.(\w+)\.outcome \}\}/g, (_, id: string) => (fail.includes(id) ? "failure" : "success"));
  const dir = mkdtempSync(join(tmpdir(), "step-health-"));
  const bin = join(dir, "bin");
  mkdirSync(bin);
  const files = { output: join(dir, "output"), env: join(dir, "env"), summary: join(dir, "summary"), args: join(dir, "args") };
  for (const f of [files.output, files.env, files.summary]) writeFileSync(f, "");
  writeFileSync(
    join(bin, "python"),
    `#!/bin/bash\nprintf '%s\\n' "$@" > "$STUB_ARGS"\nout=""\nwhile [ $# -gt 0 ]; do [ "$1" = "--out" ] && out="$2"; shift; done\n` +
      `[ -n "\${STUB_VERDICT+x}" ] && printf '%b' "$STUB_VERDICT" > "$out"\nexit "\${STUB_EXIT:-0}"\n`,
  );
  chmodSync(join(bin, "python"), 0o755);
  // timeout 이 없는 러너는 127 로 끝나는 것으로 흉내 낸다(리눅스 CI 에는 진짜 timeout 이 있어 PATH 에서 빼는 것으로는 못 만든다).
  writeFileSync(join(bin, "timeout"), py.timeoutMissing ? `#!/bin/bash\nexit 127\n` : `#!/bin/bash\nshift\nexec "$@"\n`);
  chmodSync(join(bin, "timeout"), 0o755);
  const env: NodeJS.ProcessEnv = {
    NODE_ENV: "test",
    // 흉내 낸 python · timeout 이 먼저 잡히게 한다.
    PATH: `${bin}:/usr/bin:/bin`,
    GITHUB_OUTPUT: files.output,
    GITHUB_ENV: files.env,
    GITHUB_STEP_SUMMARY: files.summary,
    RUNNER_TEMP: dir,
    STUB_ARGS: files.args,
    STUB_EXIT: String(py.exit ?? 0),
  };
  if (py.verdict !== undefined) env.STUB_VERDICT = py.verdict;
  // 깃헙의 기본 셸(`bash -e`)과 같게 돌린다.
  const r = spawnSync("bash", ["--noprofile", "--norc", "-e", "-c", script], { env, encoding: "utf8" });
  return {
    status: r.status,
    output: readFileSync(files.output, "utf8"),
    env: readFileSync(files.env, "utf8"),
    args: existsSync(files.args) ? readFileSync(files.args, "utf8").trimEnd().split("\n") : [],
    stdout: r.stdout + r.stderr,
  };
}

describe("배당 잡 알림 문턱", () => {
  for (const g of GROUPS) {
    const body = step(dividend, g.summarize);
    const names = quoted(body, "names");
    const ids = [...body.match(/\n {10}outcomes=\((.+)\)\n/)![1].matchAll(/steps\.(\w+)\.outcome/g)].map((m) => m[1]);

    it(`${g.summarize}: 이름과 결과 배열이 짝이 맞고 스크립트가 실제로 있다`, () => {
      assert.equal(names.length, g.count);
      assert.equal(ids.length, names.length);
      for (const n of names) assert.ok(existsSync(new URL(`../data-pipeline/scripts/${n}`, import.meta.url)), n);
      for (const id of ids) assert.match(dividend, new RegExp(`\\n {8}id: ${id}\\n`), `스텝 id ${id} 가 배당 잡에 없다`);
    });

    it(`${g.summarize}: 알림 스텝은 요약의 failed 출력으로만 켜진다`, () => {
      assert.match(body, new RegExp(`\\n {8}id: ${g.id}\\n {8}if: always\\(\\)\\n`));
      assert.match(step(dividend, g.alert), new RegExp(`\\n {8}if: \\$\\{\\{ !cancelled\\(\\) && steps\\.${g.id}\\.outputs\\.failed == '1' \\}\\}\\n`));
    });

    it(`${g.summarize}: 스텝 결과를 전부 이름=결과로 판정에 넘긴다 — 실패가 없어도 부른다(성공 기록)`, () => {
      const r = summarize(g, [], { verdict: "0\\n\\n" });
      assert.equal(r.status, 0, r.stdout);
      assert.deepEqual(r.args.slice(0, 7), ["data-pipeline/scripts/step_health.py", "--group", g.group, "--label", g.label, "--out", r.args[6]]);
      assert.deepEqual(r.args.slice(7), names.map((n) => `${n}=success`));
      assert.equal(r.output, "failed=0\n");
      assert.equal(r.env, `${g.env}=\n`);
    });

    it(`${g.summarize}: 실패했어도 판정이 0 이면 알리지 않는다`, () => {
      const r = summarize(g, [ids[0], ids[1]], { verdict: "0\\n\\n" });
      assert.equal(r.status, 0, r.stdout);
      assert.deepEqual(r.args.slice(7, 9), [`${names[0]}=failure`, `${names[1]}=failure`]);
      assert.equal(r.output, "failed=0\n");
      assert.equal(r.env, `${g.env}=\n`);
    });

    it(`${g.summarize}: 판정이 1 이면 판정이 고른 스텝만 싣는다`, () => {
      const picked = `${names[1]}(마지막 성공 12-09 17:33 KST · 3일 전)`;
      const r = summarize(g, [ids[0], ids[1]], { verdict: `1\\n${picked}\\n` });
      assert.equal(r.status, 0, r.stdout);
      assert.equal(r.output, "failed=1\n");
      assert.equal(r.env, `${g.env}=${picked}\n`);
    });

    it(`${g.summarize}: 판정을 못 하면 예전처럼 실패를 전부 알린다`, () => {
      const all = `${g.env}=${names[0]}, ${names[1]}\n`;
      const cases: [string, Parameters<typeof summarize>[2]][] = [
        ["표가 없다 · DB 를 못 읽었다(끝나는 코드 2 · 파일 없음)", { exit: 2 }],
        ["파이썬이 죽었다(끝나는 코드 1 · 파일 없음)", { exit: 1 }],
        ["끝나는 코드가 0 인데 파일이 없다", {}],
        ["파일 첫 줄이 0 · 1 이 아니다", { verdict: "\\n" }],
        ["끝나는 코드가 0 이 아닌데 파일이 남았다", { verdict: "0\\n\\n", exit: 1 }],
        ["러너에 timeout 이 없다", { verdict: "0\\n\\n", timeoutMissing: true }],
      ];
      for (const [what, py] of cases) {
        const r = summarize(g, [ids[0], ids[1]], py);
        assert.equal(r.status, 0, `${what}: ${r.stdout}`);
        assert.equal(r.output, "failed=1\n", what);
        assert.equal(r.env, all, what);
        assert.match(r.stdout, /판정하지 못했습니다/, what);
      }
    });

    it(`${g.summarize}: 판정을 못 했고 실패도 없으면 알리지 않는다`, () => {
      const r = summarize(g, [], { exit: 2 });
      assert.equal(r.status, 0, r.stdout);
      assert.equal(r.output, "failed=0\n");
    });
  }

  it("판정 스크립트와 표 이름이 워크플로 · 마이그레이션 · 코드에서 같다", () => {
    assert.ok(existsSync(new URL("../data-pipeline/scripts/step_health.py", import.meta.url)));
    assert.match(read("data-pipeline/common/step_health.py"), /\nTABLE = "pipeline_step_health"\n/);
    assert.match(read("supabase/migration_108_pipeline_step_health.sql"), /create table if not exists public\.pipeline_step_health \(/);
    assert.match(read("supabase/migration_108_pipeline_step_health.sql"), /primary key \(group_key, step\)/);
    assert.match(read("data-pipeline/common/step_health.py"), /on_conflict="group_key,step"/);
  });
});
