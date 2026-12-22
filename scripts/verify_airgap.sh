#!/usr/bin/env bash
# Runs the probe inside every JARVIS container's own network namespace.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
probe() { docker run --rm --pull never --network "$1" jarvis/app:2.0.0 python -m common.netprobe 2>&1; }

want=$(docker compose config --services 2>/dev/null | wc -l)
mapfile -t ids < <(docker compose ps -q 2>/dev/null)
fail=0
# Nothing running, or only some containers, must never count as a pass.
if [ "$want" -eq 0 ] || [ "${#ids[@]}" -ne "$want" ]; then
  echo "FAIL  ${#ids[@]} of $want containers are running"; fail=1
fi
for id in "${ids[@]}"; do
  name=$(docker inspect -f '{{.Name}}' "$id" | tr -d /)
  if out=$(probe "container:$id"); then
    echo "ok    $name  $out"
  else
    echo "FAIL  $name  $out"; fail=1
  fi
done
# A container on Docker's normal network has a way out, unless the firewall stops it. So this line tests wall 3,
# and with the firewall rule off it shows that the probe does notice a leak.
if out=$(probe bridge); then
  echo "ok    Windows Firewall  $out"
else
  echo "note  Windows Firewall  $out. JARVIS itself is not affected, but run scripts/firewall.ps1 for the second wall"
fi
exit "$fail"
