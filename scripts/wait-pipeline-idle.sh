#!/usr/bin/env bash
#
# 데일리 파이프라인(daily-update.yml)이 화면을 다 비울 때까지 기다린다. 끝났으면 0, 기한을 넘겨도 돌고 있으면 1.
#   bash scripts/wait-pipeline-idle.sh 11:30    오늘 KST 11:30 까지 1분마다 다시 본다
#   bash scripts/wait-pipeline-idle.sh          기다리지 않고 한 번만 본다
#
# KRX 아침 자료 다시 받기(krx-refetch.yml)가 맨 앞에서 부른다. 아침 실행이 아직 도는데 같은 표(지표 · 점수 · 종가)를
# 같이 쓰면 안 되고, 그 실행이 KRX 를 늦게라도 받아 내면 다시 받을 것이 없다 — 2026-11-17~19 아침은 KRX 스텝이
# 08:55~09:07 에야 돌았다. '도는 중'의 뜻은 scripts/pipeline-busy.sh 와 같다(finalize 잡이 안 끝났다).
#
# ⚠️ 실행 목록을 못 읽으면 pipeline-busy.sh 가 '안 바쁨'으로 본다 — 여기도 그대로 0 으로 끝난다.
#    잡에 `actions: read` 권한과 GH_TOKEN 이 있어야 한다.
# POLL_SEC 는 테스트가 줄인다(tests/krx-refetch.test.ts).
set -uo pipefail

until_hm="${1:-}"
here="$(cd "$(dirname "$0")" && pwd)"
deadline=0
if [ -n "$until_hm" ]; then
  today=$(TZ=Asia/Seoul date +%Y-%m-%d)
  deadline=$(TZ=Asia/Seoul date -d "$today $until_hm" +%s 2>/dev/null || TZ=Asia/Seoul date -j -f '%Y-%m-%d %H:%M' "$today $until_hm" +%s) || {
    echo "기한을 못 읽었습니다: '$until_hm' (KST HH:MM)" >&2
    exit 2
  }
fi

while bash "$here/pipeline-busy.sh"; do
  if [ "$(date +%s)" -ge "$deadline" ]; then
    echo "데일리 파이프라인이 ${until_hm:-지금}까지 안 끝났습니다 — 더 기다리지 않습니다"
    exit 1
  fi
  sleep "${POLL_SEC:-60}"
done
exit 0
