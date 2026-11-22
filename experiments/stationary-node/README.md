# Fixed room presence node

Both profiles use the **ESP32-C6-DevKitC-1** and **Hi-Link HLK-LD6004**. The base profile publishes presence, target count and the three radar track slots' X/Y/Z components to Home Assistant over the encrypted native ESPHome API. The second profile adds ESPectre Wi-Fi motion and calibration status. The handset does not depend on either node.

| Bare LD6004 pins | Connection |
| --- | --- |
| 1 and 7, 3.3 V | Dedicated regulated 3.3 V radar supply with capacity greater than 1 A per the Hi-Link manual. |
| 6 and 10, ground | Common return between radar supply and DevKit. |
| 3, RX0 | GPIO20, DevKit UART TX. |
| 4, TX0 | GPIO21, DevKit UART RX. |
| 2, P20/TX2 | Optional logic presence output. Unused in these profiles. |
| 5, RST | Active-low input with internal pull-up. Leave open for normal operation. |

Signal levels are **3.3 V**, UART **115200, 8N1**. The radar accepts 3.1–3.5 V, with 135 mA typical and 600 mA maximum operating current. Power the DevKit through its usual USB input; if the radar has a separate regulator, connect grounds and keep regulator outputs separate. A 5 V USB input on a carrier does not make a bare-module pin 5 V tolerant. Follow the exact carrier/pin-one drawing. Hi-Link's manual uses separate module and chip pin numbers for BOOT1. Use a carrier with the normal boot straps installed or verify those straps against its schematic before powering it.

## Build

Use ESPHome **2026.11.0**. Copy `secrets.example.yaml` to a local `secrets.yaml` and set the intended AP's SSID, password and BSSID. Generate a unique native API encryption key with `openssl rand -base64 32`. Run `esphome config radar.yaml` and `esphome compile radar.yaml` for the base profile. Substitute `radar-with-csi.yaml` to include ESPectre. Generated firmware contains the supplied Wi-Fi credentials and API key. Keep it private.

Radar coordinates belong to the sensor's mounting frame. ESPHome publishes axis entities independently and recycles track slots when targets leave. For synchronized multi-axis estimation, capture timestamped whole radar frames separately. A person track cannot identify the remote. ESPectre detects radio-channel changes and sends ping traffic to the configured AP's gateway. Keep the room still during initial calibration. Use mains power and check empty-room, stationary-person, walking-person and fan scenarios. For two radars, compare each sensor alone against both powered before accepting their overlapping coverage.

[ESPHome LD6004 schema](https://esphome.io/components/sensor/ld6004/) · [ESPHome ESPectre schema](https://esphome.io/components/espectre/) · [DevKitC-1 header guide](https://docs.espressif.com/projects/esp-dev-kits/en/latest/esp32c6/esp32-c6-devkitc-1/user_guide.html) · [Hi-Link module manual, §§5.2 and 6.1](https://ae01.alicdn.com/kf/S87abd006fa134f908f1d4b5e43b8ab0fK.pdf)

Both profiles compiled and linked for ESP32-C6 with ESPHome 2026.11.0 and ESP-IDF 5.5.6. The base OTA image measured 841872 bytes; the CSI profile measured 969632 bytes. These are build results. Wiring, radar tracking and CSI response still require a powered bench test.
