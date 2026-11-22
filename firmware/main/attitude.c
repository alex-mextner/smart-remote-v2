#include "attitude.h"
#include <math.h>

static float length3(const float v[3]) {
    return sqrtf(v[0] * v[0] + v[1] * v[1] + v[2] * v[2]);
}
static void normalize(float q[4]) {
    float n = sqrtf(q[0] * q[0] + q[1] * q[1] + q[2] * q[2] + q[3] * q[3]);
    for (unsigned i = 0; i < 4; i++)
        q[i] /= n;
}
void attitude_discontinuity(attitude_t *s) {
    if (s->initialized && !s->continuity_fault) {
        s->orientation_epoch++;
        s->continuity_fault = true;
    }
}
bool attitude_update(attitude_t *s, const float a[3], const float gyro[3], float dt,
                     bool allow_bias) {
    if (!isfinite(dt) || dt <= 0 || dt > .08f) {
        attitude_discontinuity(s);
        return false;
    }
    for (unsigned i = 0; i < 3; i++)
        if (!isfinite(a[i]) || !isfinite(gyro[i]) || fabsf(gyro[i]) >= 510) {
            attitude_discontinuity(s);
            return false;
        }
    float norm = length3(a);
    bool gravity_valid = norm >= .88f && norm <= 1.12f;
    if (!s->initialized) {
        if (!gravity_valid)
            return false;
        s->q[0] = 1 + a[2] / norm;
        s->q[1] = a[1] / norm;
        s->q[2] = -a[0] / norm;
        s->q[3] = 0;
        if (s->q[0] < 1e-6f) {
            s->q[0] = 0;
            s->q[1] = 1;
            s->q[2] = 0;
        }
        normalize(s->q);
        s->initialized = true;
        s->orientation_epoch = 1;
    }
    float jerk[3];
    for (unsigned i = 0; i < 3; i++) {
        jerk[i] = a[i] - s->previous_accel[i];
        s->previous_accel[i] = a[i];
    }
    bool smooth = s->previous_accel_valid && length3(jerk) < .025f;
    s->previous_accel_valid = true;
    float residual[3];
    for (unsigned i = 0; i < 3; i++)
        residual[i] = gyro[i] - s->bias[i];
    bool stationary = allow_bias && smooth && fabsf(norm - 1) < .02f && length3(residual) < .35f;
    s->stationary_seconds = stationary ? s->stationary_seconds + dt : 0;
    if (s->stationary_seconds > 1.5f) {
        s->stationary_seconds = 1.6f;
        float alpha = dt / (8 + dt);
        for (unsigned i = 0; i < 3; i++)
            s->bias[i] += alpha * (gyro[i] - s->bias[i]);
    }
    float w[3];
    for (unsigned i = 0; i < 3; i++) {
        s->rates[i] = gyro[i] - s->bias[i];
        w[i] = s->rates[i] * .01745329251994f;
    }
    s->gravity_used = gravity_valid && smooth;
    if (s->gravity_used) {
        float qw = s->q[0], qx = s->q[1], qy = s->q[2], qz = s->q[3];
        float predicted[3] = {2 * (qx * qz - qw * qy), 2 * (qy * qz + qw * qx),
                              1 - 2 * (qx * qx + qy * qy)};
        float measured[3] = {a[0] / norm, a[1] / norm, a[2] / norm};
        float cross[3] = {measured[1] * predicted[2] - measured[2] * predicted[1],
                          measured[2] * predicted[0] - measured[0] * predicted[2],
                          measured[0] * predicted[1] - measured[1] * predicted[0]};
        for (unsigned i = 0; i < 3; i++)
            w[i] += 2 * cross[i];
    }
    // Exact constant-rate quaternion step avoids first-order integration gain errors.
    float rate = length3(w), half_angle = .5f * rate * dt;
    float scale = rate > 1e-7f ? sinf(half_angle) / rate : .5f * dt;
    float r = cosf(half_angle), x = w[0] * scale, y = w[1] * scale, z = w[2] * scale;
    float qw = s->q[0], qx = s->q[1], qy = s->q[2], qz = s->q[3];
    s->q[0] = qw * r - qx * x - qy * y - qz * z;
    s->q[1] = qw * x + qx * r + qy * z - qz * y;
    s->q[2] = qw * y - qx * z + qy * r + qz * x;
    s->q[3] = qw * z + qx * y - qy * x + qz * r;
    normalize(s->q);
    s->continuity_fault = false;
    return true;
}

bool gyro_calibration_add(gyro_calibration_t *s, const float a[3], const float w[3]) {
    if (s->invalid || s->count >= 1000)
        return false;
    for (unsigned i = 0; i < 3; i++)
        if (!isfinite(a[i]) || !isfinite(w[i]) || fabsf(a[i]) > 4 || fabsf(w[i]) > 5) {
            s->invalid = true;
            return false;
        }
    for (unsigned i = 0; i < 6; i++) {
        double value = i < 3 ? a[i] : w[i - 3];
        s->sum[i] += value;
        s->square[i] += value * value;
    }
    s->count++;
    return true;
}
bool gyro_calibration_finish(const gyro_calibration_t *s, float bias[3]) {
    if (s->invalid || s->count < 200)
        return false;
    double means[6], acceleration_norm = 0;
    for (unsigned i = 0; i < 6; i++) {
        means[i] = s->sum[i] / s->count;
        double variance = s->square[i] / s->count - means[i] * means[i];
        if (!isfinite(means[i]) || !isfinite(variance) ||
            variance > (i < 3 ? .02 * .02 : .15 * .15))
            return false;
        if (i < 3)
            acceleration_norm += means[i] * means[i];
        else if (fabs(means[i]) > 5)
            return false;
    }
    if (acceleration_norm < .9 * .9 || acceleration_norm > 1.1 * 1.1)
        return false;
    for (unsigned i = 0; i < 3; i++)
        bias[i] = means[i + 3];
    return true;
}
