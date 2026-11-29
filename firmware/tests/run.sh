#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
testbin=$(mktemp)
trap 'rm -f "$testbin"' EXIT
cc -std=c11 -Wall -Wextra -Werror -pedantic -I main main/gesture.c tests/core.c -lm -o "$testbin"
"$testbin"
cc -std=c11 -Wall -Wextra -Werror -pedantic -I main tests/scene.c -o "$testbin"
"$testbin"
cc -std=c11 -Wall -Wextra -Werror -pedantic -I main main/attitude.c tests/attitude.c -lm -o "$testbin"
"$testbin"
cc -std=c11 -Wall -Wextra -Werror -pedantic -I main tests/text_snapshot.c -o "$testbin"
"$testbin"
cc -std=c11 -Wall -Wextra -Werror -pedantic -DBMM150_USE_FLOATING_POINT -I main main/vendor/bmm150/bmm150.c tests/bmm150_transport.c -o "$testbin"
"$testbin"
cc -std=c11 -Wall -Wextra -Werror -pedantic -I main tests/pose.c -o "$testbin"
"$testbin"
cc -std=c11 -Wall -Wextra -Werror -pedantic -I main tests/link.c -o "$testbin"
"$testbin"
cc -std=c11 -Wall -Wextra -Werror -pedantic -I tests/platform -I main tests/app_lifecycle.c main/gesture.c main/attitude.c -lm -o "$testbin"
for scenario in voice-scene voice-busy voice-rejected voice-reconnect rollback same-revision recovery-cancel recovery-hold recovery-io recovery-wrap ready fresh-boot find-link; do
    "$testbin" "$scenario"
done
cc -std=c11 -Wall -Wextra -Werror -pedantic -ffunction-sections -fdata-sections -Wl,--gc-sections -I tests/platform -I main tests/radio_lifecycle.c -o "$testbin"
for scenario in tc-retry tc-success steering-success reboot-success explicit-leave steering-failure; do
    "$testbin" "$scenario"
done
