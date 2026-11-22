#pragma once
#include <stdint.h>
void diagnostics_imu(uint32_t boot_session, int64_t sample_us, const float acceleration_g[3],
                     const float gyro_dps[3]);
void diagnostics_mag(uint32_t boot_session, int64_t sample_us, const float field_uT[3]);
