# Third-party materials

The root MIT license covers original project code, circuit design, enclosure code and documentation. It does not relicense upstream SDKs, libraries, fonts or component models.

- `firmware/licenses/` contains notices for the exact ESP-IDF and managed components incorporated into the packaged firmware. Preserve this directory with binary distributions. Espressif's binary radio/Zigbee components have their own terms; their object code is included in an ESP32-C6 firmware image, not offered as independently licensed project source. The dependency versions and hashes are in `firmware/dependencies.lock`.
- `firmware/main/remote_font.c` derives from DejaVu Sans. Its notice is `firmware/main/remote_font.LICENSE` and is included with the firmware notices.
- The optional BMM150 driver derives from Bosch Sensortec's BSD-licensed implementation. Its original notice and transport-error modification notice remain with the source in `firmware/main/vendor/` and `firmware/licenses/`.
- The Android pointer adapter interoperates with the scrcpy 5.0.1 control protocol. Attribution, the pinned server checksum and the Apache 2.0 license are in `tools/adapters/SCRCPY-NOTICE.md` and `tools/adapters/vendor/`. The upstream server binary is downloaded separately and is not copied into this repository or release.
- The populated carrier STEP and enclosure assembly incorporate standard KiCad package models. KiCad libraries publish their own license and incorporation exception at https://www.kicad.org/libraries/license/ ; source models are at https://gitlab.com/kicad/libraries/kicad-packages3D . Retain the corresponding notice in `hardware/licenses/`.
- Home Assistant, zigpy/zha-quirks, aiohttp, evdev, androidtvremote2, CadQuery, ReportLab and the spreadsheet authoring tools are external dependencies. Their source is not copied into the application except where explicitly named above. Install them under their upstream license terms.
- Manufacturer drawings and datasheets are referenced as evidence. Their logos, product names and source PDFs are not relicensed by this project. Public examples are synthetic and contain no real home map, pairing key, bearer token or measured device address.

Upstream notices govern their respective material if they differ from the root license.
