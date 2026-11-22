#pragma once
#include "wire.h"
#include <string.h>
#define POSE_BYTES 35
static inline void encode_pose(uint8_t out[POSE_BYTES], uint32_t session, uint32_t sequence,
                               uint32_t uptime, const float q[4], uint8_t quality,
                               uint32_t orientation_epoch) {
    _Static_assert(sizeof(float) == 4, "Pose requires IEEE754 binary32");
    out[0] = 2;
    out[1] = 5;
    put32(out + 2, session);
    put32(out + 6, sequence);
    put32(out + 10, uptime);
    memcpy(out + 14, q, 16);
    out[30] = quality;
    put32(out + 31, orientation_epoch);
}
