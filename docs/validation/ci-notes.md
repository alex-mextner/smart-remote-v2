# Clean-run scheduler regression

The first revision-B GitHub run, [45066039473](https://github.com/alex-mextner/smart-remote-v2/actions/runs/45066039473), found a test synchronization error in `test_large_plant_list_pages_reset_and_speech_survives_radio_failure`. Its helper waited for the target-selection ACK, then immediately read the asynchronously populated plant view. ACK intentionally precedes the lower-priority text transfer.

The same `KeyError` was reproduced locally by delaying entry into `Runtime.send_plants` by 20 ms in a temporary test-only wrapper. The production runtime was unchanged. The regression now waits for a strictly newer complete text snapshot after returning to the plants target, then asserts that the page reset to zero. It uses a bounded condition wait, not a fixed sleep. Both the delayed reproduction and all 90 main Python cases passed after this change. Adapter/FTM counts remain 11/4, giving 105 Python scenarios overall.

The release is gated on a new full workflow for its final commit. This fixes the test's mistaken completion boundary and retains the intended behavior: text transmission never blocks physical key handling.
