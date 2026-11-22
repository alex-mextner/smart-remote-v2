# Focused integration re-review

## Verdict

**Specification verdict: passed within the reviewed prototype integration scope.** The nine findings in the initial review are closed by the repaired source and behavioral evidence below. Selection stays pending until the handset confirms it; relative gestures accumulate while device feedback is delayed; plants have a complete read-only snapshot on entry and on sensor changes; binding changes require a new scene revision; stale pointer work is bounded and click barriers remain ordered.

**Code quality/correctness verdict: approved within this scope.** No remaining blocking or important defect was found in the repaired paths exercised here. This approves the offline gateway/protocol changes for continued prototype integration. It does not certify a deployed room, a physical Zigbee pairing, handset timing, enclosure fit, battery runtime or exact pointing accuracy.

This report supersedes the initial report's verdict for the source hashes captured in `docs/validation/integration-evidence.json`. It does not erase the initial reproduction evidence.

## Executed verification

| Suite | Result | What was actually used |
| --- | --- | --- |
| `tests/test_runtime.py` | **19 passed**, 1.205 s | Actual Home Assistant event bus, service registry, state machine, Runtime workers, real atomic files, actual Zigpy schemas/Device/Endpoint/Cluster, real loopback HTTP |
| `tests/test_core.py` | **22 passed**, 0.004 s | Packet literals, manifest integrity, direction/session rules, pure routing, scene CAS/geometry |
| `tests/test_scene_contract.py` | **2 passed**, 0.011 s, no skips | Actual public `spatial_fusion.scene.Scene` parser and roundtrip serialization |
| `firmware/tests/run.sh` | **2 compiled host binaries passed** | C gesture/protocol assertions plus deferred-selection, manifest and full-text-join assertions, compiled with warnings as errors |

Total: **43 Python tests passed and 2 C host test binaries passed**. No owner Home Assistant, physical radio, television, air conditioner, lamp, vacuum, speaker or remote was contacted.

The runtime suite used Python **3.14.10**, Home Assistant **2026.11.2**, Zigpy **2.4.1**, ZHA **2.4.3**, ZHA Quirks **2.4.1**, Probatio **0.13.0**, aiohttp **3.14.5** and cryptography **50.0.2**. `FrameworkContract` checks the exact framework pins so a different installation cannot silently count as the same compatibility test. The complete 129-package environment is frozen in `docs/validation/python-freeze.txt`.

The public-scene compatibility suite used the sibling public library source with Python **3.12.14** and NumPy **2.3.5**. Its `scene.py` and `geometry.py` hashes are recorded in the evidence. CI should install the pinned public commit before running that suite; a standalone gateway checkout skips those two tests only when `spatial_fusion` itself is absent. Missing dependencies inside an installed library are errors, not skips.

The test doubles are narrow external boundaries: radio transmission is captured instead of actuated; real registered HA services represent device I/O while deliberately withholding state feedback; Zigpy's radio controller is mocked while its Device, Endpoint, Cluster and ZCL machinery are real. File failure/barrier injection occurs at the physical `_write` operation. For the HTTP test, an actual aiohttp client is supplied at the outbound device-I/O boundary because this cloud kernel rejects host-interface enumeration used by HA's DNS setup. Actual HTTP requests, JSON, authentication headers, server responses and expiration values are exercised on loopback. HA's production shared-resolver bootstrap is not claimed tested by that case.

## Closure of the original findings

| Finding | Repair and verification |
| --- | --- |
| **R1: quirk parse failure** | The quirk imports on the pinned frameworks. The real Zigpy LVBytes schema serializes the independent 28-byte golden vector with the correct length prefix, deserializes an actual ZCL frame and forwards it through the real HA event bus to a registered service. The deprecated builder import was replaced with `zhaquirks.builder.QuirkBuilder` as explicitly authorized. |
| **R2: host restart counter reset** | `Runtime.control` reserves durable counter blocks per handset session. The reload test consumes more than one block, reloads the actual saved file and verifies every subsequent host control and plant text serial is higher. An additional held-write/new-HELLO regression verifies that an old boot counter is never stamped with the new boot session. |
| **R3: prematurely committed selection** | Host pending/confirmed target state is distinct. The runtime test verifies a repeated request while confirmation is missing and no host target change before selection telemetry. C tests verify a busy handset defers selection, accepts it after release and rejects a request from the wrong scene revision. A held-radio regression also confirms old target values are not relabeled with the new target slot. |
| **R4: swallowed storage errors** | `DurableState` reports write failures instead of relying on HA Store's logging-only behavior. Tests verify that a failed pre-effect save produces no service call and that a failed scene save does not publish its revision. A post-rename error test intentionally leaves disk and memory different, then verifies the poisoned writer blocks subsequent device effects until reload. |
| **R5: scene/session persistence race** | Scene publication and all combined snapshots share `persist_lock`. A real file write is held while an actual queued intent advances session state. After release, both memory and disk retain the new scene revision and the accepted sequence. Old-revision CAS still fails. |
| **R6: collapsed rapid setpoints** | Real service handlers deliberately leave HA feedback unchanged. Volume emits 0.48 then 0.46; brightness emits 55 then 60 percent; light temperature emits 3500 then 4000 K; climate emits 24.5 then 25.0 degrees. The additional off-to-on case emits 5 then 10 percent before physical turn-on feedback. An unexpected external volume report wins over pending values. Display packets continue to carry actual HA-reported values, rather than the pending accumulator. |
| **R7: reused binding revision** | The persisted binding digest advances the manifest/scene revision on configuration change before event handling. A reload with a changed label rejects an old-revision power packet and accepts a current-revision one. |
| **R8: transport fragments shown as plant pages** | Firmware now joins complete UTF-8 transport fragments into one document and assigns it to a wrapped LVGL label. The C assertion covers a word split across fragments. Actual HA runtime tests cover complete multi-fragment Cyrillic labels, all nearby plant readings on target entry, sensor-change refresh and read-only rejection. Physical text readability and scrolling remain hardware UI acceptance items. |
| **R9: capabilities bypassed by overrides** | The host checks capability bits before applying an actuator override. Both pure and actual-runtime tests reject a disabled power operation even when a configured override points to a valid service. |

## Additional focused repairs verified

- Consecutive same-stream pointer/scroll messages retain the latest value while click/context barriers stay in order. An actual loopback request carries a deadline derived from the remaining queue lifetime. An already expired motion creates no HTTP request.
- Plant text shares the durable monotonic host serial allocator. A blocked state send followed by a new handset boot cannot retag old plant fragments with the new session.
- The public scene projection recursively removes private editor extensions from frame/object provenance, aim points and schematic entries. The actual strict public parser accepts both the baseline and the adversarial nested-extension projection. The private source snapshot remains equal as a Python data structure. Saving the normalized projection back through compare-and-swap preserves omitted nested editor extensions in frame provenance, metric provenance, aim points matched by ID and schematic entries, and increments the revision exactly once.

## Remaining limits and interpretation

**Physical pointing and air-mouse quality are not established by these tests.** Firmware pose remains relative to startup; its mounted sensor-to-handset axes still need physical verification. Gyro integration drifts. Automatic pointing additionally requires an independently supplied fresh position and explicit orientation calibration. Those requirements are not evidence that Wi-Fi/BLE/Zigbee RSSI can deliver accurate room position. The tested synthetic geometry does not measure accuracy in a furnished room, occlusion, magnetic distortion or click compensation on the actual panel.

**Timing and freshness have specific boundaries.** Packet TTL measures local queue age, not a synchronized handset-to-appliance deadline. The pointer adapter's absolute expiration timestamp assumes host/adapter clocks agree within the short remaining lifetime. HA service completion and ACK success mean gateway acceptance, not proof that an appliance physically changed state. HA state timestamps are ingestion/unchanged-value timestamps; a plant sensor's own sample time is not established when it is absent from the sensor data.

**Durable deduplication favors at-most-once effects.** A crash after persisting a discrete sequence and before the external device acts can lose that command. Automatically replaying a power toggle would violate the no-duplicate contract. The regression suite verifies duplicate suppression and storage failure barriers; it does not promise exactly-once physical actuation across process/device crashes.

**Body, power and radio evidence are separate.** The CAD/BOM package still needs physical measurement of the selected display/module, assembly clearances and sensor orientation. The hardware document's 80% usable-battery factor is illustrative arithmetic, not an observed charge limit or measured endurance. Host tests do not measure wake latency, coordinator polling, packet loss, amplifier/haptic interference, battery charging behavior or real TV/browser pointer injection. No firmware flash, local HA installation or owner-device deployment occurred in this review.

## Final scene follow-up and checkpoint

The final nested-extension retention patch was verified by extending the existing public-schema test to call `replace(store.projection(), revision)` and assert that the entire private document, including all injected nested extensions, is unchanged apart from revision +1. Only the affected two public-scene tests and 22 core tests were rerun; all 24 passed. The earlier 19 runtime tests and two C binaries remain the baseline evidence.

Source hashes identify this **pre-format review checkpoint**. Later formatting can change byte hashes without changing behavior. The formatted release should use its own final CI output; this report does not claim that future run has already happened.

## Reproduction

```sh
python -m unittest discover -s tests -p test_runtime.py -v
python -m unittest discover -s tests -p test_core.py -v
PYTHONPATH=../spatial-fusion/src python -m unittest discover -s tests -p test_scene_contract.py -v
sh firmware/tests/run.sh
```

Full outputs, environment versions, boundaries and reviewed source hashes are in `docs/validation/integration-evidence.json`. Optional verification stopped after these focused risks passed.
