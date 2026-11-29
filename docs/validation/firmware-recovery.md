# Firmware recovery checks

The starting application was commit `4865abd9378e95a2bbe87540ac069db826ecf253`. These changes address three reproduced lifecycle failures. The wire layouts, Zigbee network identity, component versions and target-selection rules remain unchanged.

## Scene rollback and changed target tables

After rejoin, the application kept its active scene in RAM while requiring a new manifest. A restored gateway could supply a smaller revision, or a different table with the same revision, which the existing monotonic acceptance rule correctly rejected. The application then remained in synchronization without explaining how to recover.

The acceptance rule is retained. A valid but conflicting manifest disarms control even when the handset was already ready: the gateway may have remapped its slots. The only permitted command while blocked is completion of the original saved voice press, retried if the local radio was busy. The conflict exposes an explicit Back + Voice recovery chord. It requires three continuous seconds with no extra key or active touch, followed by raw and debounced all-up readings. The ordinary application restart obtains a new random session and clears the RAM scene; it preserves pairing and the NVS gyroscope/LRA profiles. Room-heading calibration belongs to the old boot and must be taught again. A valid manifest, link-generation change or button-bus failure cancels an outstanding request.

During a conflict, periodic HELLO requests stop; duplicate conflicting manifests do not redraw or overwrite an armed recovery prompt. The existing receive path still accepts a valid gateway push. A new radio generation clears the conflict and immediately resumes the handshake. The follow-up production-app regression reproduced the prior HELLO loop and prompt overwrite separately, and verifies these resolution paths through real polling and key events. Three more cases reproduce ready-state rollback/remapping, verify blocked Power/pointer input and original Voice Stop (including a busy radio), and require key release before using a repaired scene.

The app test feeds independent, valid wire fixtures into `controls()` through the radio boundary. It checks both lower revision and equal revision with changed CRC, verifies that the previous table is retained and actions stay blocked, and then exercises the actual polling/key path through restart. Early release, extra keys, I2C failure, successful synchronization and the 32-bit clock rollover have separate cases. A fresh boot still rejects an old session's complete manifest.

## Voice cancellation

A scene commit previously replaced the gesture and held-target state, disarmed the keys and swallowed their later release. An active Voice Start therefore had no matching Stop.

The handset now retains the original successfully queued Voice Start target. Before replacing a scene it queues Stop with that original revision and slot. Local radio contention retains only this unsent cleanup request for a 50 ms retry; it does not replay an already queued Stop. A new Start cannot overtake that cleanup. The old key-up is still swallowed, so there is no second Stop. An identical manifest does not cancel a live press, and a rejected Start creates no cleanup request.

Radio-generation changes discard the local press rather than transmitting through a stale link. The matching host change closes the original capture on a newly admitted boot or a genuinely newer same-boot HELLO. The host compares the HELLO uptime to the saved Start; delayed/duplicate HELLO packets cannot stop a later press. When the link cannot carry either Stop or HELLO, the existing host capture timeout remains the bound.

## Trust Center rejoin

The pinned `esp-zboss-lib` 1.6.4 component points to upstream commit `f83438b470d9b5af4f92b6dc0aab6cff6f30d824`. Its public `zboss_api_zdo.h` declares `zb_bdb_initiate_tc_rejoin(uint8_t)` and documents the terminal TC-rejoin result. The upstream ZBOSS signal example schedules another attempt after an error. The previous handset handler only marked the application detached.

The handler coalesces failures into one alarm. Its delay progresses through 3, 6, 12, 24, 48 and 60 seconds, then remains at 60 seconds. It advances only for an actual scheduled attempt; duplicate failure notifications leave the existing deadline intact. Only its Zigbee-scheduler callback invokes `zb_bdb_initiate_tc_rejoin(0)`; zero requests automatic buffer allocation. Success, leave and a transition to steering recovery cancel the alarm and reset the delay. A stale callback cannot restart recovery after cancellation. The next attempt after coordinator recovery may wait up to 60 seconds, followed by stack joining time. No security-policy setter or factory-reset API is involved. This API remains tied to the pinned 1.x/ZBOSS stack; the change is not an SDK 2.x migration.

The separate `NO_ACTIVE_LINKS_LEFT` review does not establish a missing end-device retry. The exact pinned header (`zboss_api_zdo.h`, lines 552–567) defines it as neighbor-table expiration after missing router Link Status messages: “All routes expired” and “All routers expired.” The [ZBOSS supplier's explanation](https://devzone.nordicsemi.com/f/nordic-q-a/68921/zigbee-the-timeout-behavior-with-zr-and-zc) explicitly restricts it to routers. An [Espressif report using ZBOSS 1.6.4](https://github.com/espressif/esp-zigbee-sdk/issues/700) initially calls its node an end device, but its supplied log identifies `Zigbee device role: Router` and the author confirms a coordinator with two routers. This firmware selects `ESP_ZB_DEVICE_TYPE_ED` and `CONFIG_ZB_ZED=y`; no speculative rejoin or security change was added for that router signal. Its defensive detached-state handler remains unchanged.

Primary references:

- [Exact Espressif component version](https://components.espressif.com/components/espressif/esp-zboss-lib/versions/1.6.4).
- [Pinned public ZBOSS header](https://github.com/espressif/esp-zboss-lib/blob/f83438b470d9b5af4f92b6dc0aab6cff6f30d824/include/zboss_api_zdo.h).
- [Espressif 1.x signal contract](https://docs.espressif.com/projects/esp-zigbee-sdk/en/release-v1.0/esp32c5/api-reference/zdo/esp_zigbee_zdo_common.html).
- [ZBOSS signal-handler example in Nordic documentation](https://docs.nordicsemi.com/r/bundle/nrf5_sdk_thread_zigbee/page/group_zb_comm_signals.html?contentId=ZCgyMywjYBJeLL7OXkAwEQ).

## Finder policy

An observed link-generation change cancels the local Find timer. This is an intentional fail-stop policy for a bounded 1–30 second request. The firmware does not resume an old alert after reconnecting. The application harness verifies this existing behavior; no change to its control policy was needed.

## Reproduction and limits

Run `sh firmware/tests/run.sh`. The application test compiles production `app.c`, `gesture.c` and `attitude.c`; the radio test compiles production `radio.c`. Only external drawing, hardware, clock, radio mailbox and SDK scheduling boundaries are supplied by the test platform. Assertions inspect outgoing packets, visible recovery controls, restart requests and scheduling/cancellation effects. No second scene, gesture or signal-handler implementation is used as the expected behavior.

Before the original fixes, the application cases failed on missing original Voice Stop and absent recovery controls; the radio cases failed because no retry was scheduled. That pass ran all nine native executables, including 13 application and six radio cases. The follow-up adds four application cases (17 total) and strengthens the six radio cases with delay progression, cap, duplicate-deadline preservation and reset checks. The four added app cases and six changed radio cases were compiled and passed as focused local regressions after reproducing failures on the old code. The full suite retains the existing gesture, scene, attitude, text, magnetometer transport, pose and link checks and is left to CI for this follow-up.

Default and commissioning ESP-IDF builds against the real pinned components remain required release gates. Host stubs do not establish SDK ABI compatibility, on-air recovery, physical delivery, button ergonomics or measured latency. Those remain covered by the cross-build and the physical acceptance procedure, respectively.
