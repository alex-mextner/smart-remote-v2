# Linux/Android pointer and Android TV voice

These optional services run on privately configured target hosts. From the repository root, use Python 3.11+ in a virtual environment and install `pip install -r tools/adapters/requirements.txt`. Each service reads its own random bearer token of at least 32 ASCII characters from the environment. Default listeners use loopback. For another host, supply `--bind`, `--tls-cert` and `--tls-key`, or put the loopback listener behind an authenticated-network TLS reverse proxy. Use a certificate trusted by Home Assistant and synchronize host clocks.

## Relative pointer

The default `linux` backend runs on the Linux desktop or Linux Kodi host receiving mouse events. Its dedicated service account needs write access to `/dev/uinput`, which grants that account local input injection. Grant only the required device access through local group or device rules. Test the desktop or Kodi input policy explicitly. For Android/Chromecast use the separate explicit `scrcpy` backend below.

Set `SMART_REMOTE_POINTER_TOKEN` and create a private writable state directory. Substitute the paired handset's lowercase eight-byte IEEE address.

```sh
python -m tools.adapters.pointer --ieee 02:00:00:00:00:00:00:01 --state /private/state/pointer.sqlite
```

In the private HA media binding, set `pointer_entity` to a logical key such as `desk_pointer`. In `pointer_endpoints`, map that key to the fixed `url` ending in `/v1/pointer` and the matching `token`. The default port is 8765. Set browser application IDs that qualify for pointer mode on that target. All handset input uses Zigbee through the gateway.

Each POST contains `event_id` (IEEE/session/sequence), `action`, integer `x` and `y`, and Unix integer `expires_at_ms`. Supported actions are `pointer_delta`, `pointer_click`, `pointer_context` and `scroll`. Clicks require zero axes. Motion and scroll expire within 100 ms, discrete clicks within 600 ms. An 8 ms coalescing window retains only the latest motion. A discrete event invalidates older pending motion. SQLite tracks sequence watermarks and retired sessions over process restarts. Committing before injection means an interrupted command can be lost. At 4,096 retained sessions, stop the service and rotate its store during maintenance with expired requests drained and the token rotated. The HTTP 200 JSON status distinguishes applied, queued, expired and duplicate/old events.

## Android / Chromecast relative pointer

Use a companion host with Android Platform Tools `adb`. Pair that host to the
specific TV using the device's normal authorized debugging procedure, then check
`adb devices`. Supply that exact serial; the service does not enable debugging,
pair silently, select a random device, or change the handset's radio transport.
The device must expose UHID. [Primary sources and compatibility](SCRCPY-NOTICE.md).

Download the pinned standalone server and verify its release hash:

```sh
python -m tools.adapters.scrcpy_mouse ~/.cache/smartremote/scrcpy-server-v5.0.1
adb devices
python -m tools.adapters.pointer --backend scrcpy \
  --adb-serial tv.example.internal:5555 \
  --scrcpy-server ~/.cache/smartremote/scrcpy-server-v5.0.1 \
  --ieee 02:00:00:00:00:00:00:01 --state /private/state/android-pointer.sqlite
```

The serial in this example is a placeholder. Modern wireless-debugging ports
are chosen by the device and may differ from 5555. The backend verifies the jar,
pushes it to a unique temporary path, launches a control-only session, creates a
relative mouse and verifies its presence in the Android input inventory. It
then serves the same `/v1/pointer` contract as Linux. Video/audio and clipboard
synchronization remain off. No BLE HID is involved.

Startup failures expose incompatibility before HTTP begins accepting commands.
After a disconnect/backpressured write the HTTP endpoint returns 503 until
restart; queued motion is discarded and old clicks are not replayed. Install a
normal service supervisor for recovery after a TV reboot. The server file and
ADB forward created by this session are removed on normal shutdown. No claim
of measured latency or browser compatibility is made before testing the TV.

## Native Android TV voice

The capture/bridge host needs a usable microphone endpoint or a private raw-PCM pipe; the TV needs a compatible Android TV Remote Service. Pair on a trusted network using the code shown on the selected TV. Keep a dedicated 0700 credential directory per television and keep its client private key at 0600.

```sh
python -m tools.adapters.voice --host tv.example.internal --credentials ~/.local/share/smartremote/tv pair
arecord -L
python -m tools.adapters.voice --host tv.example.internal --credentials ~/.local/share/smartremote/tv stream --alsa-device plughw:CARD=ReSpeaker,DEV=0
```

Determine the actual device name and mono/downmix support on the capture host. The example device is illustrative. The bridge launches `arecord` with signed 16-bit little-endian mono PCM at 8,000 Hz. For an independent source, pipe raw PCM into `stream --stdin` or specify an existing private named pipe using `--fifo PATH`. A Home Assistant microphone entity, a voice-assistant event, a WAV header or a compressed stream cannot be passed as raw samples. The bridge buffers during negotiation, sends 8,192-byte chunks plus an aligned tail, and limits each session to 15 seconds of PCM. Ctrl-C cancels standalone streaming.

For push-to-talk, set `SMART_REMOTE_VOICE_TOKEN` and replace the `stream` segment of the command with `serve --object-id example_tv --alsa-device ACTUAL_DEVICE`. The bridge's default port is 8766. Install the example HA package privately after adapting the target, IEEE, fixed URLs, trusted TLS and bearer secret. A single queued automation forwards `smart_remote_v2_voice_start` and `smart_remote_v2_voice_stop`. Each call carries the target, triggering context ID, original Unix-millisecond timestamp and a press ID shared by both edges of one handset press. The bridge uses that ID to ignore a delayed start after its release, even within the same millisecond. Update the voice bridge first, then Home Assistant and the example package. Older packages still work with the original three fields, with stop taking priority when timestamps tie. Commands older than two seconds, or issued at or before the bridge’s startup millisecond, expire. HTTP acceptance schedules a session. The bridge prints the path to its private run log in `/tmp`. The 15-second capture limit applies even when the handset's release is lost or Home Assistant restarts mid-press. Restrict microphone access to this bridge account. [Example HA package](home-assistant-voice.example.yaml)

The bridge uses the public 0.3.3 API: `async_generate_cert_if_missing`, `async_start_pairing`, `async_finish_pairing`, `async_connect`, `await start_voice`, `VoiceStream.send_chunk`, async stream context exit and `disconnect`. [Library source](https://github.com/tronikos/androidtvremote2)

Run `python -m unittest discover -s tools/adapters/tests -v` for offline verification. Tests exercise loopback HTTP, relative motion coalescing and persistent ordering, pinned scrcpy UHID byte vectors and real socket failure paths, PCM framing and cancellation using fake device boundaries. Verify actual uinput/UHID permissions, capture format, Android TV pairing and speech recognition on the selected hosts.
