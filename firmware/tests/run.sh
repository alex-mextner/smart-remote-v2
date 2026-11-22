#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
testbin=$(mktemp)
trap 'rm -f "$testbin"' EXIT
cc -std=c11 -Wall -Wextra -Werror -pedantic -I main main/gesture.c tests/core.c -lm -o "$testbin"
"$testbin"
cc -std=c11 -Wall -Wextra -Werror -pedantic -I main tests/scene.c -o "$testbin"
"$testbin"
