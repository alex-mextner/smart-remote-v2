# Independent review of revision B / v0.2.0-alpha.1

Review baseline: `cbb0fef01481306c8b5ce945157141fe83954dca` (alpha.1). Scope: new fusion bridge and HA expiry, universal scene client, background plant paging, firmware attitude/text changes, and the new Android pointer transport. Source owners edited concurrently. The original observations below are retained alongside the fix review so their disposition is explicit.

No owner device, home actuation, deployment, or publication was used. Reproductions used the actual Home Assistant runtime in `.work/ha-venv`, temporary durable files, synthetic estimator inputs, and the local JavaScript client. A source review or synthetic test does not establish physical fit, touch/IMU axes, pointing accuracy, charging, radio latency, battery life, or real Android TV compatibility.

## Findings

### R1 — P1: cancelled plant jobs can roll durable state backwards

Original locations: `runtime.py`, `schedule_plants()` cancellation and `control()` reservation; `durable.py`, `DurableState.async_save()` executor await.

The new plant scheduling path cancels the previous task. That task may be reserving a host control/text serial inside `control()`. Cancelling the await of `hass.async_add_executor_job()` does not stop its running `_write()` thread. The cancellation released both async locks, permitting a newer save to finish before the older thread performed its final atomic replace. The old snapshot then overwrote the newer one. This can roll back admission sequences, host sequence reservations, or scene state. `control()` also caught `Exception`, not `CancelledError`, leaving an optimistic reservation after cancellation.

Reproduction against real HA `DurableState`:

1. Hold `_write()` for `{"revision":1}` in a thread before calling the original writer.
2. Cancel and await the first `async_save()` task.
3. Complete `async_save({"revision":2})`; `async_load()` returns revision 2.
4. Release the older writer; `async_load()` returns revision 1.

Observed output:

```text
After completed later save: {'revision': 2}
After cancelled earlier write completes: {'revision': 1}
```

**Resolved.** `DurableState.async_save()` now shields/drains the executor write while holding the storage lock, including repeated cancellation. It surfaces late write failures and faults persistence. `control()` rolls back an uncommitted reservation on `BaseException`. The independent repeated-cancellation reproduction now leaves revision 2 durable; both permanent cancellation regressions pass.

### R2 — P1: lost orientation-continuity reports leave old calibration usable

Original locations: `firmware/main/app.c`, `motion()` three-report `continuity_reports` logic; `firmware/main/radio.c`, `transmit()`; `runtime.py`, `pose()` and `calibrate()`.

A failed/saturated sample or long integration interval marks only the next three queued poses quality 0. `radio_pose()` success means the request was queued, without an application delivery acknowledgment. If those reports are lost, subsequent quality-1 reports reuse the old heading calibration even though the yaw history was interrupted.

Reproduction using the actual HA Runtime fixture: receive quality-1 sequence 1, calibrate, drop quality-0 sequences 2/3/4, receive quality-1 sequence 5. The calibration remains present.

```text
Calibrated before dropped continuity reports: True
Old calibration after losing quality-0 poses 2/3/4: True
```

**Resolved.** A version-2, 35-byte pose envelope carries a nonzero orientation epoch in every report. A new fault episode advances it; HA rejects epoch rollback and binds calibration to the current epoch. The intent protocol remains version 1. The dropped-report regression and cross-language packet contract pass. Pose uptime now comes from `sample_us`, so delayed USB diagnostic output cannot make an older sample appear newly acquired.

### R3 — P1: an already queued automatic selection survives calibration invalidation

Original locations: `runtime.py`, `pose()` invalidation and `_select_remote()`.

Clearing `calibrations`, `candidates`, and `pending_selection` does not cancel or invalidate the task already spawned to send SELECT. That task can be waiting for `control_locks`, persistence, or radio and send after orientation has been declared invalid.

Reproduction using the actual HA Runtime fixture:

1. Hold `rt.control_locks[IEEE]`.
2. Provide a valid pose with a stable alternative target; `_select_remote()` is spawned.
3. Receive quality 0 and observe both calibration and pending selection cleared.
4. Release the lock.

```text
Calibration cleared: True
Pending selection cleared: True
SELECT sent after invalidation: [(2, 1)]
```

**Resolved.** Automatic selection captures the exact calibration, pose, independent position and pending request. It rechecks these identities and deadlines after persistence/control waits and again inside the actual radio lock. A changed position also invalidates the old choice. The wire request carries the epoch, source sample uptime, and a lifetime capped by the captured position, calibration and 100 ms pose limit. The handset validates epoch and age both on receipt and when applying a deferred selection; motion is processed before that deferred application. The five focused selection regressions pass, including a 40 ms position lifetime and invalidation while waiting for the real radio boundary.

### R4 — P2: metric helper reinterprets dependent geometry when frame/dimension changes

Original location: `clients/spatial-scene-client.mjs`, `withMetricPosition()` assignment of `row.metric`.

The helper preserves `dimensions_m`, `aim_points`, and `quaternion_wxyz` while replacing `position_m` and `frame_id`. With the actual example fern, changing to a two-component position leaves three-component dimensions and aim points; the resulting candidate is invalid according to the server contract. Changing to a different frame with three-component position silently reinterprets existing aim points and orientation in that new frame.

Actual helper output for `examples/scene.json`, fern, two-dimensional measurement:

```json
{"frame_id":"sensor:demo","position_m":[1.2,2.4],"dimensions_m":[0.4,0.4,1.3],"accuracy_m":0.05,"provenance":{"method":"survey","source_id":"ruler","timestamp":1,"clock_id":"survey"},"aim_points":[{"id":"pot","position_m":[1.4,1.1,0.2]}]}
```

**Resolved.** The helper rejects partial frame changes and incompatible dimension changes with dependent geometry. A same-frame physical move translates the object's aim points together; dimensions/orientation and unknown extensions remain. The fern example now uses three coordinates and documents whole-metric replacement for frame changes. Seven client tests pass, including the full repository fixture.

### R5 — P1: arbitrarily weak observations unlock an optimistic prior

Original location: `tools/fusion_bridge/stream.py`, `_position_time` gate and publication accuracy.

The existence of an accepted independent measurement was used as the observability gate, while published accuracy came solely from the posterior covariance. A high-noise measurement can be accepted without constraining a tiny initial prior and still refresh the gate.

Reproduction: initial point `[1,2,0.8]`, prior covariance `1e-4 * I`; accept a same-time IMU and a position observation `[100,100,100]` with covariance `1e12 * I`. The position update is admitted and publication is eligible at essentially the original prior, declaring `accuracy_m=0.246045`, `valid_for_s=0.1`.

The first fix's direct inverse of the weighted information matrix had a numerical edge: range variances `[1e-300,1e12,1e12,1e12]` could produce an optimistic estimate from only one useful direction; `[1e-12,1e12,1e12,1e12]` raised a singular-matrix exception. Both cases were reproduced and reported before acceptance.

**Resolved.** Publication now applies an independent measurement uncertainty floor in addition to posterior covariance. Range/RSSI evidence uses singular values of the variance-whitened Jacobian, with finite, rank and conditioning checks. It no longer forms/inverts the information matrix. All 16 fusion-bridge regressions pass, including weak independent position, weak ranges, the two extreme anisotropic cases, future movement bounds, and evidence expiry.

## Other reviewed boundaries

- Position publication already accounts for movement through its future lifetime and subtracts the remaining evidence/IMU freshness budgets; HA's absolute expiry prevents a network queue from granting a fresh full relative TTL.
- Text snapshots bound UTF-8 fragments, commit only complete serials, reject conflicting duplicate fragments, and keep old visible content during incomplete transfers.
- Plant actions remain read-only; speech and display use the full nearby group, with speech dispatched independently of text transfer failure.
- The scene client's schematic helper preserves metric geometry and exposes CAS conflicts without automatic overwrite.
- The scrcpy pointer hot path keeps one persistent explicitly selected transport and fails closed on partial/disconnected writes. No additional important defect was confirmed in that path.

## Additional narrow reviews

- The yaw-only calibration preserves the gravity vertical and rejects incompatible pitch, a near-vertical ray, and a position frame whose vertical disagrees with root Z. Both initial actual-HA regressions passed. The subsequent narrow calibration-budget change requires a common root Z-up frame, retains the angular error from the calibration position and target survey, rejects a calibration bound above 3 degrees, and includes that retained bound in later candidate uncertainty. An independent actual-HA check using explicitly root-transformed fixture targets verified gravity preservation, a retained 2.964898-degree bound, and rejection of a 1 m target survey error. The permanent fixture must use those explicit root coordinates for the new common-frame gate; root owns the final full regression run.
- Explicit still gyro-zero commissioning has bounded fresh-sample acquisition, minimum count, variance checks and NVS commit. Restored bias is used in the automatic residual-rate gate. Boot-held commissioning chords are latched before radio startup and suppressed until release. No additional important defect was found in this code review; stillness, thermal behavior and sensor axes remain physical commissioning assumptions.

## Verification status

R1–R5 are **closed after fix review and focused verification**.

| Focused verification | Result |
| --- | --- |
| Actual HA durable cancellation and late write failure | 2 passed |
| Actual HA continuity loss / dropped invalid reports and Python pose-v2 contract | 3 passed |
| Automatic selection context, radio lock and lifetime guards | 5 passed |
| Incremental fusion and independent-information boundaries | 16 passed |
| Yaw-only calibration / frame and pitch rejection | 2 passed |
| Final common-root calibration error bound | Independent actual-HA reproduction passed: vertical preserved, uncertainty retained after a more accurate position, bad target survey rejected |
| Universal JavaScript scene client | 7 passed |
| C scene expiry/epoch, attitude/commissioning, and pose golden packet executables | 3 passed |

Python verification used `.work/ha-venv/bin/python` (3.14) with the existing sibling `spatial-fusion/src` path. The initial isolated radio-lock test encountered a missing transitive ZHA import. Root installed/pinned the actual HA manifest dependencies; the same isolated test then passed. No test was skipped or silently treated as passing. The original broad/unchanged suites were not rerun merely to repeat known results.

**Final verdict:** no remaining confirmed important defect in the reviewed changes after R1–R5 fixes and the narrow calibration-budget follow-up. The software fixes are accepted for the stated prototype scope. Automatic pointing still requires physical validation of sensor axes, grip repeatability, yaw drift and the declared measurement/error envelopes; those properties have not been established by this review. The common root Z-up restriction is intentional until frame-transform uncertainty is propagated through the pointing path. The final source/build/release gate belongs to the root task; no device or home deployment was performed here.

## Narrow release follow-up: independent scene provider

Baseline for this follow-up: `2e3919b`. Scope was limited to the explicit `scene_only: true` mode, setup flow, dependency declaration, example and new regression.

**Verdict: accepted; no important finding remains in this diff.**

- Both the configuration flow and Runtime require an actual boolean mode. Scene-only mode permits empty/omitted remote and target lists and rejects populated or mistyped lists. Normal handset mode retains the existing nonempty validation.
- The empty runtime has no workers, radio/state listeners, active sessions, initial synchronization jobs or selected targets. Restored sessions are filtered against the empty paired set. Scene replacement cannot enter the radio synchronization loop.
- `websocket_api` is the hard dependency, which supplies the actual endpoint. `zha` is only an ordering dependency when present; this mode does not require a coordinator.
- The actual setup function still registers all four scene commands. Registered find/sync services reject an absent remote before entering radio code; position/calibration paths likewise have no configured remote to operate.

Independent verification: all **3 new scene-only tests passed**, covering entry startup, get/subscription, CAS conflict, nearby queries, durable reload, normal/mixed mode validation and the ConfigFlow path. An additional actual-HA setup/service check replaced `Runtime.send` with a failing mock: setup and unload completed, all four scene commands registered, find/sync rejected, the mock was never called, and no ZHA runtime was created. `git diff --check` passed. No unrelated suite, physical device or home action was rerun for this follow-up.

## Final integration gate

The permanent runtime fixture explicitly transforms the exact identity room frame into root. The final complete main Python suite passed 90 cases, including the three scene-only regressions; adapters passed 11 and FTM passed 4. JavaScript client passed 7 cases and all six native C executables passed. See final-tests.json for source hashes and the independent firmware/geometry records.
