# Smart Remote v2 handset

The Waveshare ESP32-C6-Touch-AMOLED-1.8 runs an ESP-IDF end device. The touchscreen, keys, relative pointing and haptic feedback run locally. Zigbee endpoint 1 sends every device-control intent to the coordinator. The handset can start without an expansion PCB for a display and pairing check.

## Build

Use Espressif ESP-IDF **v5.5.5** on Linux. With the Espressif environment active, run these commands from this directory.

```sh
./tests/run.sh
idf.py set-target esp32c6
idf.py build
idf.py size
```

The app image is `build/smart_remote_v2.bin`. A blank board also needs the bootloader and partition table. Use the exact addresses in `build/flasher_args.json` or ESP-IDF’s generated flash command. Install the host integration and ZHA quirk before pairing. Enable joining on the intended coordinator and power on the handset. It sends a boot HELLO until configured target metadata arrives. Each reboot invalidates the local target map and outstanding control state. Persistent Zigbee network credentials reside in the device’s Zigbee partitions. Erasing flash removes the pairing.

## Controls

| Input | Behavior |
| --- | --- |
| Target title or Back hold | Open manual selection. Tap left/right to choose the previous/next slot. |
| Media circle | Tap a sector for navigation or the center for OK. Move around its rim for volume. A rapid initial counterclockwise arc mutes. Explicit Unmute is below the circle. |
| Side | Hold and rotate the handset for relative movement. Release stops motion. Two short stationary presses click. A stationary hold opens the target context menu. The motion threshold cancels the long-press menu until release. |
| Pointer / Scroll | The gateway marks the current app as a configured browser. The handset emits pointer movement only for this case with the pointer capability. Otherwise side movement produces scroll ticks for a capable target. Each hold locks the mode until release. |
| Light | Vertical swipe changes brightness by five percentage points. Horizontal swipe changes color temperature by 100 K. Four colored pads address host-defined presets. Center sends the power command. |
| Plants | Center requests group Info. Once available, all fragments are reassembled into a single wrapped, vertically scrollable read-only list. The footer requests a fresh Info snapshot. |
| Front keys | Back on release, Power on press, Voice press/release, Play/Pause on press. The receiver owns voice capture and its timeout. |

A selection confirmation is a kind 4, action 24 packet with x=2, y=0 and a fresh sequence from the intent stream. It includes the selected slot and current scene revision. The handset emits it after a local choice, after a valid scene commit (including an identical re-send) and after applying host SELECT. The most recent valid host selection waits until touch and physical controls are released.

Target metadata replaces the active table only after count, revision, UTF-8, capability and CRC checks. A scene commit cancels in-progress gestures. Scene and status-page staging is RAM-only. Hardware and touchscreen gestures share one UI task. Radio callbacks place only bounded records into a mailbox. Actuation has no application retransmission queue. Transport contention drops the current sample. Zigbee link-layer delivery may still incur delay. A matching positive ACK means gateway acceptance. The screen renders host measurements when available.

## Hardware configuration

The pinned Waveshare BSP identifies V1 (FT5x06 family / SH8601) and V2 (CST820 / CO5300) on its shared I²C bus. It handles the existing expander, display reset lines, DMA and touch initialization. The app does not initialize either audio codec direction, SD or Wi-Fi. Nonconnectable BLE advertising broadcasts the name SmartRemoteV2 roughly twice per second after Zigbee joins; receiver enrollment should also use the individual broadcaster address. It pauses on side-button press. There is no phone pairing or HID service.

| Peripheral | Seven-bit address and behavior |
| --- | --- |
| QMI8658 | 0x6B. WHO_AM_I must be 0x05. Gyro ±512°/s and accelerometer ±4 g. XYZ rates feed a startup-relative quaternion, slow stationary bias update and the pointer. |
| External TCA9554 | 0x27. P0–4 active-low Back, Power, Voice, Play/Pause, Side. P5 drives the gated active beeper. P6–7 drive the two button-light channels. |
| DRV2605L | 0x5A. Library 6, closed-loop LRA mode, internal trigger and standby between effects. Check the fitted C10-100 across its differential terminals and measure current before increasing drive. |

The hardware interface document controls connector orientation and pin ownership. Leave the external expander interrupt unconnected. GPIO17 is shared with the IMU interrupt. Firmware polls buttons and requests automatic light sleep through the Zigbee scheduler. The UI timer and BLE advertising affect achieved sleep residency. The screen dims on idle and brightens on movement or input. Board PWR handles physical shutdown and restart. Device Finder requires a powered, joined handset. Its timer can clear the latched beeper output only while the expander is reachable. A harness fault with P5 already high can leave the beeper on until the bus recovers or board power is removed. On USB-only first boot, firmware verifies AXP2101 chip ID 0x4A, temporarily disables charging, sets and reads back 25 mA precharge, 100 mA fast charge, 25 mA termination and 4.20 V, then restores the previous enable state. Failure leaves a persistent screen warning and attempts to disable charging. A lost I²C connection prevents software from guaranteeing charger state. Keep the battery disconnected until verifying the log and measuring the physical charge path.

## Calibration and checks on the first build

- With the C10-100 mounted in its final housing, hold Back and Play/Pause together across startup to commission haptics. Release both after the display starts. A bounded DRV2605L auto-calibration checks diagnostic status and stores the resulting feedback parameters in NVS. The controls still work when haptics are uncommissioned. Repeat after replacing the actuator or changing its mounting.
- Validate both display variants separately. Check rim taps, both touch axes, swipe direction and clipping of all four swatches.
- Handset-frame convention for pose is X right, Y toward the nose/top and Z outward from the display. The initial transform assumes the PCB’s QMI8658 package axes follow these axes. Check each positive rotation on the actual mounted board and adjust the sensor-to-handset mapping before teaching targets. Relative gyro integration accumulates drift. No absolute heading, room position or magnetic calibration is asserted.
- In a generic two-target test scene, rotate through the selection boundary while pressing a key, drawing a circle and holding the side clutch. Check the recipient and scene revision in HA. Interrupt a manifest update and verify the previous scene remains available. Power-cycle the handset and inject an old session. Check for zero actions.
- Confirm that release ends voice capture even if the final Zigbee frame is lost. Measure the gateway voice timeout and pointer end-to-end latency under BLE and 802.15.4 traffic. Tune the gesture thresholds against real users.
- Start with USB bench power and qualified battery polarity. Measure board idle current, haptic surge, OLED brightness, positive and negative gyroscope axis signs, expander debounce, beeper cutoff and wake latency. The included 20 px DejaVu Sans subset renders ASCII, the degree symbol and Russian Cyrillic including Ё and ё.

## References

- [Waveshare board and hardware revisions](https://docs.waveshare.com/ESP32-C6-Touch-AMOLED-1.8)
- [Waveshare 1.0.0 board support package](https://components.espressif.com/components/waveshare/esp32_c6_touch_amoled_1_8/versions/1.0.0)
- [Espressif Zigbee 1.x custom clusters](https://docs.espressif.com/projects/esp-zigbee-sdk/en/release-v1.0/esp32c6/user-guide/zcl_custom.html)
- [ESP32-C6 radio coexistence](https://docs.espressif.com/projects/esp-idf/en/v5.5/esp32c6/api-guides/coexist.html)
- [TI DRV2605L electrical characteristics and programming](https://www.ti.com/lit/ds/symlink/drv2605l.pdf)
- [Precision Microdrives C10-100](https://www.precisionmicrodrives.com/datasheets/C10-100%20-%20datasheet-006.pdf)

The packaged images in `dist/` were cross-compiled for ESP32-C6. Run `sha256sum -c SHA256SUMS` inside that directory to check them. Build packaging uses `tests/package-images.sh build dist`. The package contains three independent flash regions, preserving the NVS and Zigbee partitions on a normal update.

The optional BMM150 breakout has a hardware connection defined in the carrier design. This handset image uses the QMI8658 only and reports relative attitude.

Packaged firmware combines project code, ESP-IDF, binary radio libraries, managed components and generated font glyphs. Include the [third-party license directory](licenses/) alongside redistributed flash images. The version pins are in [dependencies.lock](dependencies.lock).
