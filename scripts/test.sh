#!/usr/bin/env bash
# Runs the automated tests in a container without any network, with the same packages as the real services. No GPU needed.
#   scripts/test.sh            all tests
#   scripts/test.sh -k queue   only the tests about the queue
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")/.."
docker build -q --target test -t jarvis/test:2.0.0 services >/dev/null
docker run --rm --pull never --network none --read-only --tmpfs /tmp -v "$PWD:/repo:ro" -w /repo jarvis/test:2.0.0 \
  python -m pytest -q -p no:cacheprovider tests "$@"
