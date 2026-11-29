#!/bin/sh
set -eu
umask 077
run_log=$(mktemp /tmp/smart-remote-firmware-tests.XXXXXXXX.log)
started=$(date +%s)
scratch=

report() {
    message="$(date -u +%Y-%m-%dT%H:%M:%SZ) $*"
    printf "%s\n" "$message" >&2
    printf "%s\n" "$message" >> "$run_log"
}

finish() {
    result=$?
    trap - 0
    if [ -n "$scratch" ]; then rm -rf -- "$scratch" || :; fi
    report "Firmware tests finished rc=$result elapsed=$(($(date +%s) - started))s. Log: $run_log" || :
    exit "$result"
}

run_step() {
    label=$1
    shift
    step_started=$(date +%s)
    report "$label started"
    result=0
    "$@" > "$scratch/stdout" 2> "$scratch/stderr" || result=$?
    cat "$scratch/stdout" || :
    cat "$scratch/stderr" >&2 || :
    cat "$scratch/stdout" "$scratch/stderr" >> "$run_log" || :
    report "$label finished rc=$result elapsed=$(($(date +%s) - step_started))s" || :
    return "$result"
}

trap finish 0
report "Firmware tests started. Log: $run_log"
scratch=$(mktemp -d /tmp/smart-remote-firmware-work.XXXXXXXX)
testbin=$scratch/testbin
cd "$(dirname "$0")/.."

run_step "Build gesture and framing" cc -std=c11 -Wall -Wextra -Werror -pedantic -I main main/gesture.c tests/core.c -lm -o "$testbin"
run_step "Run gesture and framing" "$testbin"
run_step "Build scene validation" cc -std=c11 -Wall -Wextra -Werror -pedantic -I main tests/scene.c -o "$testbin"
run_step "Run scene validation" "$testbin"
run_step "Build attitude" cc -std=c11 -Wall -Wextra -Werror -pedantic -I main main/attitude.c tests/attitude.c -lm -o "$testbin"
run_step "Run attitude" "$testbin"
run_step "Build text snapshot" cc -std=c11 -Wall -Wextra -Werror -pedantic -I main tests/text_snapshot.c -o "$testbin"
run_step "Run text snapshot" "$testbin"
run_step "Build BMM150 transport" cc -std=c11 -Wall -Wextra -Werror -pedantic -DBMM150_USE_FLOATING_POINT -I main main/vendor/bmm150/bmm150.c tests/bmm150_transport.c -o "$testbin"
run_step "Run BMM150 transport" "$testbin"
run_step "Build pose packet" cc -std=c11 -Wall -Wextra -Werror -pedantic -I main tests/pose.c -o "$testbin"
run_step "Run pose packet" "$testbin"
run_step "Build link lifecycle" cc -std=c11 -Wall -Wextra -Werror -pedantic -I main tests/link.c -o "$testbin"
run_step "Run link lifecycle" "$testbin"
run_step "Build application lifecycle" cc -std=c11 -Wall -Wextra -Werror -pedantic -I tests/platform -I main tests/app_lifecycle.c main/gesture.c main/attitude.c -lm -o "$testbin"
for scenario in voice-scene voice-busy voice-rejected voice-reconnect rollback same-revision conflict-quiet ready-rollback ready-same-revision ready-stop-busy recovery-cancel recovery-hold recovery-io recovery-wrap ready fresh-boot find-link; do
    run_step "Run application lifecycle: $scenario" "$testbin" "$scenario"
done
run_step "Build radio lifecycle" cc -std=c11 -Wall -Wextra -Werror -pedantic -ffunction-sections -fdata-sections -Wl,--gc-sections -I tests/platform -I main tests/radio_lifecycle.c -o "$testbin"
for scenario in tc-retry tc-success steering-success reboot-success explicit-leave steering-failure; do
    run_step "Run radio lifecycle: $scenario" "$testbin" "$scenario"
done
