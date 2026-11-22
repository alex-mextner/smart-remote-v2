# Android relative mouse: implementation and provenance

The optional `scrcpy` backend uses the standalone server from **scrcpy 5.0.1**,
released 2026-10-08. It sends UHID mouse reports through an ADB-forwarded local
control socket. The handset still communicates only through Zigbee and Home
Assistant. This is an Android kernel virtual input device; it uses no Bluetooth
HID connection. Video, audio and clipboard synchronization are disabled.

The Python transport is implemented in this project. Its control layouts and
mouse report descriptor follow upstream scrcpy, licensed under Apache 2.0.
The retained upstream license is [vendor/scrcpy-LICENSE](vendor/scrcpy-LICENSE).
The upstream server binary is downloaded explicitly by the user, rather than
redistributed as this project's MIT implementation.

## Pinned artifact

- [Official release](https://github.com/Genymobile/scrcpy/releases/tag/v5.0.1).
- File: `scrcpy-server-v5.0.1`.
- SHA-256: `764eb6f79811d5211fe9df341120882ba9994c7a61b897d7bf3fb662e53bc536`.
- The release digest and the downloaded file were compared during development.
- A different jar is rejected before any ADB operation. Do not substitute an
  untested version while retaining the same protocol implementation.

## Primary references

- [Control-only usage](https://github.com/Genymobile/scrcpy/blob/v5.0.1/doc/control.md).
- [UHID mouse and device caveats](https://github.com/Genymobile/scrcpy/blob/v5.0.1/doc/mouse.md).
- [Standalone server and protocol](https://github.com/Genymobile/scrcpy/blob/v5.0.1/doc/develop.md).
- [Control serializers](https://github.com/Genymobile/scrcpy/blob/v5.0.1/app/src/control_msg.c).
- [Independent upstream golden vectors](https://github.com/Genymobile/scrcpy/blob/v5.0.1/app/tests/test_control_msg_serialize.c).
- [Mouse report descriptor](https://github.com/Genymobile/scrcpy/blob/v5.0.1/app/src/hid/hid_mouse.c).
- [Android ADB pairing](https://developer.android.com/tools/adb#connect-to-a-device-over-wi-fi).
- [Older Android TV ADB setup](https://developers.google.com/cast/docs/android_tv_receiver/debugging#using_adb_over_tcpip).

## Compatibility and failure behavior

The Android device must already authorize the selected ADB host. Availability of
network debugging depends on Android version and the vendor build. Android's
documented wireless pairing flow covers TV from Android 13; older retail TV
devices may require a USB initialization. None of that is enabled automatically.
The backend accepts only an explicit serial from `adb devices`, and starts only
after the unique virtual mouse name appears in `dumpsys input`.

UHID support and permissions must exist on the actual TV/Chromecast. Startup
fails when the virtual mouse cannot be confirmed. A host-side test cannot prove
that a particular browser handles hover, right click or wheel in the desired
way. Test those functions with the selected installed browser.

Each action uses the persistent control socket. Buttons down/up are sent in one
small write, with zero motion. A closed socket or partial/backpressured write
closes the session and rejects subsequent input until restart. No delayed click
is retried. Android removes the UHID device when the server connection ends.
HTTP `applied` means the report was handed to the socket, not that the app
confirmed the visual effect. Source-independent host and network timestamps
still determine the pointer command expiry.

Offline tests exercise upstream byte vectors, actual loopback HTTP and socket
I/O, ordering, duplicate clicks, disconnection and partial-write rejection.
No test in this package pairs or controls the owner's television.
