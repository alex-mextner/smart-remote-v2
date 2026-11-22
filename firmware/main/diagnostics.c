#include "diagnostics.h"
#include "sdkconfig.h"
#include <inttypes.h>
#include <stdio.h>

void diagnostics_imu(uint32_t boot, int64_t sample_us, const float a[3], const float w[3]) {
#if CONFIG_REMOTE_IMU_DIAGNOSTICS
    static int64_t last_us;
    static uint32_t sample_sequence;
    if (sample_us - last_us < 20000 || sample_sequence == UINT32_MAX)
        return;
    last_us = sample_us;
    printf("@imu {\"schema_version\":1,\"event_id\":\"imu:%" PRIu32 ":%" PRIu32
           "\",\"source_id\":\"remote-imu\",\"target_id\":\"remote\","
           "\"frame_id\":\"body:remote\",\"clock_id\":\"remote:boot:%" PRIu32
           "\",\"timestamp\":%.6f,\"type\":\"imu\",\"synthetic\":false,"
           "\"data\":{\"specific_force_mps2\":[%.6f,%.6f,%.6f],"
           "\"angular_rate_radps\":[%.7f,%.7f,%.7f]}}\n",
           boot, ++sample_sequence, boot, sample_us / 1000000.0,
           a[0] * 9.80665, a[1] * 9.80665, a[2] * 9.80665,
           w[0] * .01745329251994, w[1] * .01745329251994, w[2] * .01745329251994);
#else
    (void)boot;
    (void)sample_us;
    (void)a;
    (void)w;
#endif
}
void diagnostics_mag(uint32_t boot, int64_t sample_us, const float field[3]) {
#if CONFIG_REMOTE_MAG_DIAGNOSTICS
    printf("@mag {\"schema\":1,\"type\":\"magnetic_field\",\"units\":\"uT\","
           "\"frame\":\"sensor:bmm150\",\"boot\":%" PRIu32 ",\"time_us\":%" PRId64
           ",\"vector\":[%.6f,%.6f,%.6f]}\n", boot, sample_us, field[0], field[1], field[2]);
#else
    (void)boot;
    (void)sample_us;
    (void)field;
#endif
}
