#!/bin/sh
set -eu
cd "$(dirname "$0")"
export PYTHONDONTWRITEBYTECODE=1
for suite in . products/unitree products/x2; do
    printf '\nTesting %s\n' "$suite"
    (cd "$suite" && python3 -m unittest discover -b -s tests)
done
