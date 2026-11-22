# Orientation telemetry v2

Revision B uses Zigbee command 0x03, a 35-byte ZCL octet-string payload. This update affects orientation telemetry only; intent/control packets remain wire v1.

Little-endian layout: `<BBIII4fBI>`.

| Field | Bytes | Meaning |
| --- | --- | --- |
| version, kind | 1 + 1 | 2, 5 |
| session | 4 | Nonzero handset boot token |
| sequence | 4 | Nonzero, increasing orientation-stream counter |
| uptime_ms | 4 | Host monotonic acquisition/read time of this IMU sample, not transmission time or Unix time |
| q_w, q_x, q_y, q_z | 16 | Finite, normalized body-to-local quaternion; binary32 |
| quality | 1 | 0 unavailable/discontinuous; 1 relative; 2 reserved for a truly absolute calibrated source |
| orientation_epoch | 4 | Nonzero continuity generation, repeated in every packet |

The handset starts epoch 1 when attitude is initialized. A failed or saturated IMU read, or an integration interval greater than 80 ms, increments the epoch once for that fault episode. A later valid sample ends the episode. The new epoch persists in every subsequent pose, including quality 1 reports. Wrap requires a fresh boot session. An ordinary "no new sensor sample" result does not increment the epoch.

The first three queued reports after recovery also use quality 0 for immediate UI diagnostics, but correctness does not depend on receiving those reports. Even if every quality 0 packet is lost, the next quality 1 pose carries the changed epoch. The host clears calibration, pointing candidates and pending selection when the epoch changes, and rejects a decreasing epoch in the same session. A new manual calibration binds the current session and epoch. It cannot silently revive the previous one.

Automatic selection must check that its captured calibration, epoch, scene and pending selection still match immediately before radio submission. A selection queued before the epoch changed is stale, even if its task resumes later.

This proves continuity of the estimator's accepted sample stream, not physical pointing accuracy. Unknown gyro bias, magnetic distortions and position uncertainty still require commissioning and fresh independent position evidence. Revision B rejects old 31-byte pose v1 messages; upgrade the handset and HA integration together.

Independent golden payload for session 81, sequence 5, uptime 1000, quaternion `(1,0,0,0)`, quality 1, epoch 2:

`02055100000005000000e80300000000803f0000000000000000000000000102000000`
