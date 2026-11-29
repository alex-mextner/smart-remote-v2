# Smart Remote v2 handset

Revision B, version **0.2.0-alpha.2**. The Waveshare ESP32-C6-Touch-AMOLED-2.06 runs an ESP-IDF end device. The touchscreen, keys, relative pointing and haptic feedback run locally. Zigbee endpoint 1 sends every device-control intent to the coordinator. The handset can start without an expansion PCB for a display and pairing check.

## Build

Use Espressif ESP-IDF **v5.5.5** on Linux. With the Espressif environment active, run these commands from this directory.

```sh
./tests/run.sh
idf.py set-target esp32c6
idf.py build
idf.py size
```

The app image is `build/smart_remote_v2.bin`. The optional commissioning configuration is compiled separately with `idf.py -B build-commissioning -DIDF_TARGET=esp32c6 -DSDKCONFIG=sdkconfig-commissioning -DSDKCONFIG_DEFAULTS="sdkconfig.defaults;sdkconfig.commissioning" build`. It enables magnetic sampling and USB telemetry without changing the normal build. A blank board also needs the bootloader and partition table. Use the exact addresses in `build/flasher_args.json` or ESP-IDF’s generated flash command. Install the host integration and ZHA quirk before pairing. Enable joining on the intended coordinator and power on the handset. It sends a boot HELLO until configured target metadata arrives. Each reboot invalidates the local target map and outstanding control state. Persistent Zigbee network credentials reside in the device’s Zigbee partitions. Erasing flash removes the pairing.

After a successful network join or rejoin the handset requests a fresh target manifest. Local network-loss signals invalidate queued radio frames, staged pages, pending selections and held gestures. Input resumes after a complete manifest and release of controls held across synchronization. The existing boot session and sequence history continue across a radio interruption. Commissioning follows the Zigbee SDK signal handler.

If a restored or reconfigured gateway supplies an older scene revision, or changes the target table without advancing its revision, control is blocked and the screen shows **Scene revision conflict**, including when the handset was already ready. An existing voice press is ended using its original target; this cleanup is the only command allowed while blocked. Repeated HELLO requests pause during the conflict. A valid gateway-pushed manifest can still resolve it, and a new radio generation starts a new handshake. Hold **Back + Voice for three seconds**, wait for **Release all buttons to resync**, then release every key and the touchscreen. The handset performs an ordinary restart and requests the current scene with a fresh random boot session. Zigbee pairing and stored gyroscope/LRA calibration remain in NVS. Teach room heading again for the new boot session. An early release, an extra key before the three seconds, or a button-bus fault cancels the request; receiving a valid scene also cancels it. This recovery chord is available only while the conflict is visible. Older manifests remain rejected throughout the existing session.

A terminal Trust Center rejoin failure schedules one retry on the Zigbee scheduler, using the public API in the pinned ZBOSS library. Successive failed attempts use delays of **3, 6, 12, 24, 48 and then 60 seconds**, capped at 60 seconds. Duplicate failure notifications neither add nor postpone the pending alarm. A successful join/rejoin, a successful leave, or a switch to the SDK steering recovery path cancels it and resets the delay. After the coordinator returns, this failure-recovery mode can wait up to 60 seconds before the next attempt, plus the stack's joining time. Normal joined control does not use this backoff. The existing Trust Center security policy remains in force; a coordinator that has lost its keys may still require owner-led pairing recovery.

## Controls

| Input | Behavior |
| --- | --- |
| Target title or Back hold | Open manual selection. Tap left/right to choose the previous/next slot. |
| Media circle | Tap a sector for navigation or the center for OK. Move around its rim for volume. A rapid initial counterclockwise arc mutes. Explicit Unmute is below the circle. |
| Side | Hold and rotate the handset for relative movement. Release stops motion. Two short stationary presses click. A stationary hold opens the target context menu. A net displacement of four pointer counts starts pointer movement and cancels pending clicks. The 650 ms context timer runs on the key poll even when no fresh IMU sample arrives. |
| Pointer / Scroll | The gateway marks the current app as a configured browser. The handset emits pointer movement only for this case with the pointer capability. Otherwise side movement produces scroll ticks for a capable target. Each hold locks the mode until release. Gravity defines screen axes at any grip roll. Twisting about the nose produces no cursor motion. Pointing within about six degrees of straight up or down suspends movement until the axes are well defined again. |
| Light | Vertical swipe changes brightness by five percentage points. Horizontal swipe changes color temperature by 100 K. Four colored pads address host-defined presets. Center sends the power command. |
| Plants | Info narrates all nearby plants. The host sends complete list pages, each up to3,072 UTF-8 bytes, assembled atomically from at most 64 chunks. A page header shows page/total and nearby count. The footer previous/Info/next zones browse the read-only group list; they never select an individually controllable pot. The previous page stays visible while a replacement arrives. |
| Front keys | Back on release, Power on press, Voice press/release, Play/Pause on press. The receiver owns voice capture and its timeout. |

A selection confirmation is a kind 4, action 24 packet with x=2, y=0 and a fresh sequence from the intent stream. It includes the selected slot and current scene revision. The handset emits it after a local choice, after a valid scene commit (including an identical re-send) and after applying host SELECT. The most recent valid host selection waits until touch and physical controls are released.

Target metadata replaces the active table only after count, revision, UTF-8, capability and CRC checks. A scene commit cancels in-progress gestures and requests Voice Stop for the original accepted press, carrying its original target slot and revision. If the local radio API is busy, the handset retries the unsent Stop after 50 ms. It ignores new Voice presses while that Stop is pending. After the Stop is queued, release Voice and press it again to start a new capture. The later release of the cancelled key sends no duplicate Stop. A link-generation change discards this local press; the host closes its saved capture on an accepted newer reconnect HELLO or a new boot. The host voice timeout remains the fallback when packets cannot reach it.

Scene and status-page staging is RAM-only. Hardware and touchscreen gestures share one UI task. Radio callbacks place only bounded records into a mailbox. Other actuation has no application retransmission queue. Transport contention drops the current sample. Zigbee link-layer delivery may still incur delay. A matching positive ACK means gateway acceptance. The screen renders host measurements when available.

## Hardware configuration

The pinned Waveshare 2.06 BSP 2.0.0 drives a 410 × 502 panel and FT3168 through its FT5x06-compatible touch driver. The public board description names CO5300; the vendor BSP uses its SH8601-compatible QSPI implementation and the 2.06-specific initialization table/column offset. Do not substitute a 1.8 or 2.16 BSP. The new board exposes shared I²C on GPIO8 (SDA) / GPIO7 (SCL), display reset GPIO11, touch reset GPIO10 and touch IRQ GPIO15. It has no legacy onboard TCA9554. The external carrier expander remains 0x27. The app derives rendered dimensions and touch coordinates from the actual LVGL display resolution. The central ring stays circular; the palette is neutral black/white with colored light presets. The app does not initialize either audio codec direction, SD or Wi-Fi. Nonconnectable BLE advertising broadcasts the name SmartRemoteV2 roughly twice per second after Zigbee joins; receiver enrollment should also use the individual broadcaster address. It pauses on side-button press. There is no phone pairing or HID service.

| Peripheral | Seven-bit address and behavior |
| --- | --- |
| QMI8658 | 0x6B. WHO_AM_I must be 0x05. Gyro ±512°/s and accelerometer ±4 g. Synchronous sample mode freezes outputs after STATUS0 until the final gyro byte is read; adjacent acceleration/gyro vectors are read together. Factory scale factors 8,192 LSB/g and 64 LSB/(°/s) match the configured ranges. Acceleration levels roll/pitch and gyro rates drive the quaternion and relative pointer. |
| External TCA9554 | 0x27. P0–4 active-low Back, Power, Voice, Play/Pause, Side. P5 drives the gated active beeper. P6–7 drive the two button-light channels. |
| Optional BMM150 | 0x13, factory-trim compensation using the pinned Bosch driver. Disabled by default; no uncalibrated compass corrections enter the attitude filter. |
| DRV2605L | 0x5A. Library 6, closed-loop LRA mode, internal trigger and standby between effects. Check the fitted C10-100 across its differential terminals and measure current before increasing drive. |

The hardware interface document controls connector orientation and pin ownership. Leave the external expander interrupt unconnected. GPIO17 is shared with the IMU interrupt. Firmware polls buttons and requests automatic light sleep through the Zigbee scheduler. The UI timer and BLE advertising affect achieved sleep residency. The screen dims on idle and brightens on movement or input. Board PWR handles physical shutdown and restart. Device Finder requires a powered, joined handset. Its timer can clear the latched beeper output only while the expander is reachable. A harness fault with P5 already high can leave the beeper on until the bus recovers or board power is removed. On USB-only first boot, firmware verifies AXP2101 chip ID 0x4A, temporarily disables charging, sets and reads back 25 mA precharge, 100 mA fast charge, 25 mA termination and 4.20 V, then restores the previous enable state. It also explicitly sets/reads back ALDO2 at 3.3 V and enables it for DSI_PWR_EN through R10 while preserving every other rail. Failure leaves a persistent screen warning and attempts to disable charging. A lost I²C connection prevents software from guaranteeing charger state. Keep the battery disconnected until verifying the log and measuring the physical charge path.

Finder is intentionally bounded to the requested 1–30 seconds and stops when the application observes a link-generation change. It does not resume the old alarm after reconnecting; issue a new Find request once synchronization completes.

## Calibration and checks on the first build

- For a new or remounted IMU board, hold Back + Power while connecting USB, release the keys, then leave the handset completely still on a table for about 4 seconds. The button LEDs first stay on for a 1 second settling interval, then blink during collection. At least 200 fresh samples must pass acceleration-norm and per-axis variance checks; the resulting gyroscope zero offsets (up to ±5°/s per axis) are stored in NVS. UART reports successful storage or failure. An unsuccessful recalibration removes the prior profile. Any keys still held at the end of startup remain suppressed until released. Repeat near normal operating temperature if drift is unacceptable. Slow constant rotation around gravity cannot be distinguished from bias by this test: stillness is an explicit commissioning requirement.
- With the C10-100 mounted in its final housing, hold Back and Play/Pause together across startup to commission haptics. Release both after the display starts. A bounded DRV2605L auto-calibration checks diagnostic status and stores the resulting feedback parameters in NVS. The controls still work when haptics are uncommissioned. Repeat after replacing the actuator or changing its mounting.
- Validate the exact 2.06 bare board. Check rim taps, both touch axes, swipe direction, list/footer hit regions and clipping of all four swatches. Firmware for the old 1.8 prototype remains in release v0.1.0-alpha.1; the new image targets 2.06.
- Handset-frame convention for pose is X right, Y toward the nose/top and Z outward from the display. The initial transform assumes the PCB’s QMI8658 package axes follow these axes. Check each positive rotation on the actual mounted board and adjust the sensor-to-handset mapping before teaching targets. The local complementary filter levels roll/pitch with accelerometer gravity feedback, initializes from a near-1g sample, rejects obvious linear accelerations and retains relative yaw. A verified explicit zero profile is restored from NVS; residual stationary bias updates require 1.5 s of low-rate/near-1g/smooth motion and no active input/haptic. Sustained linear acceleration and very slow deliberate rotation can still be ambiguous; this is not a precision reference. A failed/saturated sample or integration gap above 80 ms permanently advances the orientation epoch carried by every later pose. HA discards the old heading calibration even if all three initial quality 0 diagnostic reports are lost. Re-teach heading after recovery. Pose v2 and its continuity contract are specified in [pose-v2.md](../protocol/pose-v2.md). No absolute heading or room position is inferred.
- In a generic two-target test scene, rotate through the selection boundary while pressing a key, drawing a circle and holding the side clutch. Check the recipient and scene revision in HA. Interrupt a manifest update and verify the previous scene remains available. Power-cycle the handset and inject an old session. Check for zero actions.
- Confirm that release ends voice capture even if the final Zigbee frame is lost. Measure the gateway voice timeout and pointer end-to-end latency under BLE and 802.15.4 traffic. Tune the gesture thresholds against real users.
- Start with USB bench power and qualified battery polarity. Measure board idle current, haptic surge, OLED brightness, positive and negative gyroscope axis signs, expander debounce, beeper cutoff and wake latency. The included 24 px DejaVu Sans subset renders ASCII, the degree symbol and Russian Cyrillic including Ё and ё.

## References

- [Waveshare board and hardware revisions](https://docs.waveshare.com/ESP32-C6-Touch-AMOLED-2.06)
- [Waveshare 2.0.0 board support package](https://components.espressif.com/components/waveshare/esp32_c6_touch_amoled_2_06/versions/2.0.0)
- [Espressif Zigbee 1.x custom clusters](https://docs.espressif.com/projects/esp-zigbee-sdk/en/release-v1.0/esp32c6/user-guide/zcl_custom.html)
- [ESP32-C6 radio coexistence](https://docs.espressif.com/projects/esp-idf/en/v5.5/esp32c6/api-guides/coexist.html)
- [TI DRV2605L electrical characteristics and programming](https://www.ti.com/lit/ds/symlink/drv2605l.pdf)
- [Precision Microdrives C10-100](https://www.precisionmicrodrives.com/datasheets/C10-100%20-%20datasheet-006.pdf)

Download the [alpha.2 firmware package](https://github.com/alex-mextner/smart-remote-v2/releases/tag/v0.2.0-alpha.2) for the ESP32-C6. Its `firmware/dist/default/` and `firmware/dist/commissioning/` directories each include `BUILD.json`, `flasher_args.json` and three distinct flash regions. Check `sha256sum -c SHA256SUMS` inside the chosen profile directory before flashing. A normal update preserves the NVS and Zigbee partitions. The prior [alpha.1 release](https://github.com/alex-mextner/smart-remote-v2/releases/tag/v0.2.0-alpha.1) retains its own images and verification results.

## Optional commissioning telemetry

Default images keep `REMOTE_IMU_DIAGNOSTICS`, `REMOTE_BMM150` and `REMOTE_MAG_DIAGNOSTICS` off. Enable them in `idf.py menuconfig` under Smart Remote for a wired commissioning session. USB output adds scheduling/power load and is not a latency benchmark build.

`@imu ` lines contain normalized spatial-fusion schema v1 events: `specific_force_mps2`, `angular_rate_radps`, `clock_id=remote:boot:<session>` and `frame_id=body:remote`. Acquisition time is a host monotonic timestamp around the sensor burst, not Unix time or an exact QMI sample timestamp. Synchronous latching keeps vectors coherent, but data age can span one sensor ODR period plus bus latency. Output is at most 50 Hz, normally about 42 Hz on the 12 ms UI timer. The collector must explicitly map this boot clock and verify sensor-to-handset axes. A restart changes the clock identity. Do not pass the gravity-filtered quaternion back into the ESKF as an independent observation of the same IMU.

The optional BMM150 follows its own package frame. `@mag ` lines use a separate diagnostic schema with `units:"uT"`, boot token, monotonic `time_us` and XYZ vector. Factory trim compensation does not remove mounting hard/soft-iron error or LRA magnetic fields. Sampling is at most 10 Hz, paused during the side clutch and for 200 ms after haptics. Overflow, missing trim, unavailable data and transport failures are rejected. The raw magnetic stream is not accepted as an orientation event by spatial-fusion; calibration and a surveyed reference are required first.

The pinned Bosch SensorAPI transport defect is documented in [vendor/bmm150/UPSTREAM.md](main/vendor/bmm150/UPSTREAM.md), with a regression test against failed read/write callbacks. Its BSD-3-Clause license accompanies the source.

## Algorithm and driver references

- [Mahony, Hamel and Pflimlin (2008), nonlinear complementary attitude observers](https://openresearch-repository.anu.edu.au/items/db91f02d-9a17-4ead-bc64-86ed5bc9c6f4). The handset uses proportional gravity-vector feedback and a separately gated stationary bias estimate; it does not reproduce the paper’s full observer or accuracy claims.
- [QST QMI8658C register documentation](https://qstcorp.com/upload/pdf/202202/QMI8658C%20datasheet%20rev%200.9.pdf), CTRL1/2/3/7 and synchronous sample read sequence. Confirm the fitted QMI revision during commissioning.
- [Bosch BMM150 SensorAPI pinned source](https://github.com/boschsensortec/BMM150_SensorAPI/tree/0dce0617873cda1f6d51f6b7b961fdc2641e0c7c).

## Verification scope

`tests/run.sh` builds nine native C executables. They cover gestures and wire framing, gravity-aligned pointer motion across grip roll, scene integrity, attitude and bias estimation, 64-chunk text transfers, Bosch bus-failure handling, the shared C/Python pose packet, and Zigbee rejoin safeguards. The application and radio lifecycle executables compile the actual `app.c` and `radio.c` against host-only hardware/SDK boundaries. Their 23 scenarios cover Voice cancellation, explicit scene recovery, conflict disarming, finder cancellation, and coalesced TC-rejoin backoff. See [firmware recovery validation](../docs/validation/firmware-recovery.md). A successful ESP-IDF cross-build validates compilation/linking for the 2.06 BSP. It cannot validate actual touch orientation, gyroscope sign, charging, radio delivery or battery runtime. Those checks remain in the first-build procedure above.

Packaged firmware combines project code, ESP-IDF, binary radio libraries, managed components and generated font glyphs. Include the [third-party license directory](licenses/) alongside redistributed flash images. The version pins are in [dependencies.lock](dependencies.lock).
