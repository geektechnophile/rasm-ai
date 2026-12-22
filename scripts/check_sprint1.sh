#!/usr/bin/env bash
# The exit gate of Sprint 1, as one command. Turn on airplane mode in Windows first, and run this while JARVIS is up.
# It takes about 10 minutes and writes a report to data/reports/. The report holds numbers only, none of your words.
#   scripts/check_sprint1.sh [number of prompts, normally 100]
set -uo pipefail
cd "$(dirname "$(readlink -f "$0")")/.." || exit 1
. scripts/lib.sh
mkdir -p data/reports
report=data/reports/sprint1-$(date +%Y%m%d-%H%M).md
failed=0
result() {                                    # result <exit code> <what was checked> <details>
  if [ "$1" -eq 0 ]; then echo "| $2 | pass | $3 |"; else echo "| $2 | **FAIL** | $3 |"; fi
}

scripts/jarvis status >/dev/null || die "Start JARVIS and unlock it first: docker compose up -d, then scripts/jarvis"
{
  echo "# Sprint 1 exit gate, $(date '+%-d %B %Y, %H:%M')"
  echo
  nvidia-smi --query-gpu=name,driver_version,memory.used,memory.total --format=csv,noheader 2>/dev/null
  echo
  echo "| Check | Result | Details |"
  echo "| :-- | :-- | :-- |"

  online=
  for site in https://github.com https://www.wikipedia.org https://1.1.1.1; do
    if curl -s -m 4 -o /dev/null "$site"; then online=$site; fi
  done
  if [ -z "$online" ]; then result 0 "Laptop is offline" "none of 3 websites answers"
  else failed=1; result 1 "Laptop is offline" "$online answers. Turn on airplane mode and run this again"; fi

  out=$(scripts/verify_airgap.sh); code=$?
  [ $code -eq 0 ] || failed=1
  result $code "Every container is sealed" "$(grep -c '^ok .*jarvis.*SEALED' <<<"$out") of $(docker compose config --services | wc -l)$(grep '^FAIL' <<<"$out" | sed 's/^/; /' | tr -d '\n')"

  hits=
  for service in memory brain agent voice sync; do
    out=$(docker compose exec -T "$service" python -m common.secretscan 2>&1) || hits+="$service: $out; "
  done
  if [ -z "$hits" ]; then result 0 "Secret scan" "CLEAN in all 5 services"; else failed=1; result 1 "Secret scan" "$hits"; fi

  made=$(scripts/jarvis backup 2>&1) && out=$(scripts/restore.sh 2>&1); code=$?
  [ $code -eq 0 ] || failed=1
  result $code "Backup restores into an empty folder" "$(tail -1 <<<"${out:-$made}")"

  echo
  echo "## Speed"
  echo
  scripts/jarvis measure "${1:-100}" || failed=1
  echo
  echo "## Memory use"
  echo
  echo "| Container | RAM |"
  echo "| :-- | :-- |"
  docker stats --no-stream --format '| {{.Name}} | {{.MemUsage}} |' | grep jarvis | sort
  echo
  if [ "$failed" -eq 0 ]; then echo "**Sprint 1 has passed its exit gate.**"; else echo "**Not passed yet.** Look at the lines marked FAIL."; fi
} | tee "$report"
echo
echo "Saved to $report"
grep -q '^\*\*Sprint 1 has passed' "$report"
