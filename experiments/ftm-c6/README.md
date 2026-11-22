# Directed FTM ranging on ESP32-C6

Use a spare ESP32-C6 **rev v0.2 or newer** and ESP-IDF **v5.5.5**. Earlier C6 silicon has the WIFI-9686 initiator timing erratum. The bootloader minimum and application revision check both enforce v0.2. This experiment runs independently of the Zigbee handset image.

From this directory, activate ESP-IDF, run `idf.py set-target esp32c6`, then `idf.py menuconfig`. Under **Owned FTM responder**, supply the responder's exact BSSID, known channel (1–11) and trial count (1–100). Run `idf.py build`. The unconfigured default exits with Wi-Fi off. The synthetic settings exercise the configured build path. For a fresh CI build, use `idf.py -D IDF_TARGET=esp32c6 -D 'SDKCONFIG_DEFAULTS=sdkconfig.defaults;sdkconfig.synthetic' build`. Use only this project's own bootloader, partition table, app and generated addresses when installing on a spare board.

Enable 802.11mc responder mode on a 2.4 GHz access point you control and verify its capability on the AP itself. The initiator uses disconnected station mode and sends directed FTM requests to the configured radio address. It does not call a Wi-Fi scan or association API. Each attempt requests 16 frames. The wait is bounded to five seconds. A timeout terminates the entire trial so a late report cannot become the next attempt's result. After the configured trial count or timeout, Wi-Fi stops.

Capture the plain USB serial stream, retaining JSON lines that start with `{`. Successful reports give firmware boot and attempt IDs, BSSID, channel, request/report times in MCU-monotonic microseconds, accepted frame count, SDK status, estimated one-way distance in **centimeters** and estimated round trip in **nanoseconds**. Failure records have no range. On timeout, the status string identifies the failure and sdk_status holds the session-start return value.

## Normalize a measured run

Install the external [spatial-fusion reference](https://github.com/alex-mextner/spatial-fusion/tree/48eb592bddfb1aeb4e139dea6bda51c14eedf4a5) or put its `src` directory on `PYTHONPATH`. Run `python -m unittest test_normalize` and `python normalize.py survey.synthetic.json reports.synthetic.jsonl`. This fixture emits one 4.0 m range at 1.625 s. The failed trial emits no measurement.

For real observations, supply your own private survey file. It must identify the initiator, physical target, frame, BSSID, channel, surveyed anchor XYZ and its 3×3 covariance, empirically measured range variance and signed bias. Set synthetic to false. The adapter subtracts bias, preserves survey covariance and validates each event through the upstream schema. Failed trials remain in the raw capture for availability statistics. One range is one distance constraint. The adapter never outputs a handset XYZ or silently replaces uncertainty with zero. The upstream filter requires explicit opt-in to approximate nonzero survey covariance.

The event uses the midpoint between request and report as an approximate timestamp. Each initiator/boot receives its own clock ID. Supply clock alignment and characterize motion over the FTM burst before combining with other streams. Measure signed bias and dispersion at surveyed reference distances in each intended environment, including obstructed paths.

[Espressif C6 erratum](https://docs.espressif.com/projects/esp-chip-errata/en/latest/esp32c6/03-errata-description/esp32c6/wifi-ftm.html) · [Espressif v5.5.5 FTM example](https://github.com/espressif/esp-idf/tree/v5.5.5/examples/wifi/ftm)

The configured synthetic profile linked with ESP-IDF v5.5.5. The application image was 816896 bytes and passed esptool image checksum and embedded hash validation. Physical FTM performance still requires an owned responder and surveyed distances.
