#pragma once
#include <stdbool.h>
#include <stdint.h>

/* Body-to-local quaternion (w,x,y,z). Local +Z follows gravity; yaw stays relative.
 * Specific force is in g, angular velocity in degrees/second. */
typedef struct {
    float q[4], bias[3], rates[3], previous_accel[3], stationary_seconds;
    bool initialized, previous_accel_valid, gravity_used;
    uint32_t orientation_epoch;
    bool continuity_fault;
} attitude_t;

/* A failed sampling interval permanently changes the epoch carried by every pose.
 * Repeated errors within one episode do not consume more epochs. Zero means overflow. */
void attitude_discontinuity(attitude_t *state);

bool attitude_update(attitude_t *state, const float accel_g[3], const float gyro_dps[3],
                     float dt_seconds, bool allow_stationary_bias);

typedef struct {
    double sum[6], square[6];
    unsigned count;
    bool invalid;
} gyro_calibration_t;
bool gyro_calibration_add(gyro_calibration_t *state, const float accel_g[3],
                           const float gyro_dps[3]);
bool gyro_calibration_finish(const gyro_calibration_t *state, float bias_dps[3]);
