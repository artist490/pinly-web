#!/usr/bin/env bash
# storm-test.sh — нагрузочный тест endpoint CrowLLM для crow-roleplay:free
# Замеряет latency (вкл. time-to-first-byte), success rate, ошибки 429/500.
#
# Usage:
#   API_KEY=sk-токен bash storm-test.sh [число_запросов] [параллелизм]
#   пример: API_KEY=sk-xxx bash storm-test.sh 50 10
#
# Пmode PACE=1 вставляет паузу между запросами,
# чтобы уложиться в лимит free tier (10 req/мин):
#   API_KEY=sk-xxx PACE=1 bash storm-test.sh 50 1
#
# Требует: curl, xargs (есть в Git Bash / any POSIX shell).

set -u

MODEL="crow-roleplay:free"
URL="https://crowllm.com/v1/chat/completions"
TOTAL="${1:-50}"
PARALLEL="${2:-10}"
API_KEY="${API_KEY:-}"

if [[ -z "$API_KEY" ]]; then
  echo "Ошибка: укажите API_KEY, например:" >&2
  echo "  API_KEY=sk-токен bash storm-test.sh 50 10" >&2
  exit 1
fi

TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT

# Один запрос: записывает в отдельный файл вида "<code> <ttfb_ms> <total_ms>".
single_request() {
  local i=$1
  local out
  [[ "${PACE:-0}" == "1" && "$PARALLEL" == "1" ]] && sleep 6
  out=$(
    curl -sS -o /dev/null \
      --max-time 60 \
      --ssl-no-revoke \
      -w "%{http_code} %{time_starttransfer} %{time_total}" \
      -H "Content-Type: application/json" \
      -H "Authorization: Bearer $API_KEY" \
      -d "{\"model\":\"$MODEL\",\"messages\":[{\"role\":\"user\",\"content\":\"Привет, представься одним предложением\"}],\"temperature\":0.2}" \
      "$URL" 2>/dev/null
  )
  # При сетевой ошибке curl пишет "000 0.000000 0.000000"
  printf '%s\n' "$out" | awk '{ printf "%s %d %d\n", $1, $2*1000, $3*1000 }' > "$TMP/result_$i.txt"
}

export -f single_request
export URL API_KEY MODEL TMP

echo "Запуск: $TOTAL запросов, параллелизм $PARALLEL..."
seq 1 "$TOTAL" | xargs -P "$PARALLEL" -I{} bash -c 'single_request "$@"' _ {}

# Сводка
awk '
{
  total++
  code = $1; ms = $3
  if (code >= 200 && code < 300) {
    ok++
    ttfb_sum += $2
    if (ttfb_min == "" || $2 < ttfb_min) ttfb_min = $2
    total_sum += ms
    if (min == "" || ms < min) min = ms
    if (ms > max) max = ms
  } else {
    errs[code]++
  }
}
END {
  printf "\n=== Результаты ===\n"
  printf "Всего запросов:      %d\n", total
  printf "Успешно (2xx):       %d (%.1f%%)\n", ok, (total ? ok/total*100 : 0)
  if (ok > 0)
    printf "TTFB  мс:            min=%d avg=%.0f\n", ttfb_min == "" ? 0 : ttfb_min, ttfb_sum/ok
  if (ok > 0)
    printf "Total мс:            min=%d avg=%.0f max=%d\n", min, total_sum/ok, max
  n = 0
  for (c in errs) { printf "Ошибка HTTP %s:        %d\n", c, errs[c]; n++ }
  if (n == 0) print "Ошибки:              нет"
}
' "$TMP"/result_*.txt
