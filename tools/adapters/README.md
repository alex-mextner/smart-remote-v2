# Linux pointer and Android TV voice

These optional services run on privately configured target hosts. From the repository root, use Python 3.11+ in a virtual environment and install `pip install -r tools/adapters/requirements.txt`. Each service reads its own random bearer token of at least 32 ASCII characters from the environment. Default listeners use loopback. For another host, supply `--bind`, `--tls-cert` and `--tls-key`, or put the loopback listener behind an authenticated-network TLS reverse proxy. Use a certificate trusted by Home Assistant and synchronize host clocks.

## Relative pointer

Run the adapter on the Linux desktop or Linux Kodi host receiving mouse events. Its dedicated service account needs write access to `/dev/uinput`, which grants that account local input injection. Grant only the required device access through local group or device rules. Test the desktop or Kodi input policy explicitly. A closed Chromecast cannot run this Linux backend.

Set `SMART_REMOTE_POINTER_TOKEN` and create a private writable state directory. Substitute the paired handset's lowercase eight-byte IEEE address.

```sh
python -m tools.adapters.pointer --ieee 02:00:00:00:00:00:00:01 --state /private/state/pointer.sqlite
```

In the private HA media binding, set `pointer_entity` to a logical key such as `desk_pointer`. In `pointer_endpoints`, map that key to the fixed `url` ending in `/v1/pointer` and the matching `token`. The default port is 8765. Set browser application IDs that qualify for pointer mode on that target. All handset input uses Zigbee through the gateway.

Each POST contains `event_id` (IEEE/session/sequence), `action`, integer `x` and `y`, and Unix integer `expires_at_ms`. Supported actions are `pointer_delta`, `pointer_click`, `pointer_context` and `scroll`. Clicks require zero axes. Motion and scroll expire within 100 ms, discrete clicks within 600 ms. An 8 ms coalescing window retains only the latest motion. A discrete event invalidates older pending motion. SQLite tracks sequence watermarks and retired sessions over process restarts. Committing before injection means an interrupted command can be lost. At 4,096 retained sessions, stop the service and rotate its store during maintenance with expired requests drained and the token rotated. The HTTP 200 JSON status distinguishes applied, queued, expired and duplicate/old events.

## Native Android TV voice

The capture/bridge host needs a usable microphone endpoint or a private raw-PCM pipe; the TV needs a compatible Android TV Remote Service. Pair on a trusted network using the code shown on the selected TV. Keep a dedicated 0700 credential directory per television and keep its client private key at 0600.

```sh
python -m tools.adapters.voice --host tv.example.internal --credentials ~/.local/share/smartremote/tv pair
arecord -L
python -m tools.adapters.voice --host tv.example.internal --credentials ~/.local/share/smartremote/tv stream --alsa-device plughw:CARD=ReSpeaker,DEV=0
```

Determine the actual device name and mono/downmix support on the capture host. The example device is illustrative. The bridge launches `arecord` with signed 16-bit little-endian mono PCM at 8,000 Hz. For an independent source, pipe raw PCM into `stream --stdin` or specify an existing private named pipe using `--fifo PATH`. A Home Assistant microphone entity, a voice-assistant event, a WAV header or a compressed stream cannot be passed as raw samples. The bridge buffers during negotiation, sends 8,192-byte chunks plus an aligned tail, and limits each session to 15 seconds of PCM. Ctrl-C cancels standalone streaming.

For push-to-talk, set `SMART_REMOTE_VOICE_TOKEN` and replace the `stream` segment of the command with `serve --object-id example_tv --alsa-device ACTUAL_DEVICE`. The bridge's default port is 8766. Install the example HA package privately after adapting the target, IEEE, fixed URLs, trusted TLS and bearer secret. A single queued automation forwards `smart_remote_v2_voice_start` and `smart_remote_v2_voice_stop`. Each call carries the target, triggering context ID and original Unix-millisecond timestamp. Commands older than two seconds expire. HTTP acceptance schedules a session. Capture, pairing or transport failures appear in the bridge log. The time limit releases a session even if the physical button's stop event is lost. Restrict microphone access to this bridge account. [Example HA package](home-assistant-voice.example.yaml)

The bridge uses the public 0.3.3 API: `async_generate_cert_if_missing`, `async_start_pairing`, `async_finish_pairing`, `async_connect`, `await start_voice`, `VoiceStream.send_chunk`, async stream context exit and `disconnect`. [Library source](https://github.com/tronikos/androidtvremote2)

Run `python -m unittest discover -s tools/adapters/tests -v` for offline verification. Tests exercise loopback HTTP, relative motion coalescing and persistent ordering, PCM framing and cancellation using fake device boundaries. Verify actual uinput permissions, capture format, Android TV pairing and speech recognition on the selected hosts.
