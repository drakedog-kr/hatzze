-- Hatzze — 마이그레이션 108: 수집 스텝이 마지막으로 성공한 때(pipeline_step_health)
--
-- ## 무엇을 받치나
--
-- 배당 잡의 알림 둘('⚠️ 배당주 수집 중단' · '⚠️ ETF 자금 흐름 수집 중단')은 스텝이 한 번만 실패해도 이슈를 열었다.
-- 그런데 그 스텝들은 전부 다음 실행이 빈 날을 메운다(전량을 다시 받거나 이레~45일을 되돌아본다). '배당주 수집 중단'은
-- 2026-09-25 ~ 12-12 에 여덟 번 열렸고 그중 일곱이 원천(KIND · KRX Open API · 예탁원)이 한 번 답하지 않은 것이라
-- 다음 실행에서 스스로 돌아왔다. 실패 꼴은 매번 달랐다(403 · 타임아웃 · 404 · 307) — 스크립트마다 꼴을 하나씩 받아
-- 주는 방식으로는 새 꼴이 올 때마다 샌다.
--
-- 그래서 알림 스텝이 꼴을 안 보고 **그 스텝이 마지막으로 성공한 때**로 가른다. 이 표가 그 시각을 든다.
-- 쓰는 쪽 · 읽는 쪽은 data-pipeline/common/step_health.py 하나다(워크플로의 Summarize 스텝이 부른다).
--   성공한 스텝      → last_ok_at 을 지금으로 덮는다
--   실패한 스텝      → 오늘(KST) − last_ok_at 의 날짜(KST) 가 2일을 넘으면 이슈를 연다. 안쪽이면 경고만 남긴다
--   행이 없는 스텝   → 성공한 적이 적혀 있지 않다 — 이슈를 연다
--
-- ## 실행
--
-- 순서는 상관없다. 이 표가 없으면 판정을 못 해 **예전처럼 한 번 실패에도 이슈를 연다**(알림을 놓치는 쪽으로는 안 간다).
-- 표를 만든 뒤 첫 실행이 성공한 스텝의 행을 채우고, 그다음 실행부터 문턱이 선다.
-- 다시 돌려도 된다(if not exists).
--
-- 실행 뒤 확인(다음 파이프라인 실행이 끝난 뒤 — 배당 10줄 + ETF 3줄):
--   select group_key, step, last_ok_at at time zone 'Asia/Seoul' as last_ok_kst
--   from public.pipeline_step_health order by group_key, step;

create table if not exists public.pipeline_step_health (
  group_key text not null,
  step text not null,
  last_ok_at timestamptz not null,
  primary key (group_key, step)
);

comment on table public.pipeline_step_health is
  '수집 스텝이 마지막으로 성공한 때 — 알림 스텝이 한 번 실패로 이슈를 열지 않고 이틀 넘게 성공이 없을 때만 열게 한다(data-pipeline/common/step_health.py)';
comment on column public.pipeline_step_health.group_key is
  '알림 묶음: dividend(배당주 수집 중단) · etf(ETF 자금 흐름 수집 중단)';
comment on column public.pipeline_step_health.step is
  '스텝 이름 — 워크플로 Summarize 스텝의 names 배열과 같은 글자(스크립트 파일 이름)';
comment on column public.pipeline_step_health.last_ok_at is
  '그 스텝이 성공으로 끝난 실행의 요약 스텝이 돈 시각';

-- 파이프라인(서비스 키)만 읽고 쓴다. 정책을 두지 않아 화면 쪽 키로는 안 보인다.
alter table public.pipeline_step_health enable row level security;
