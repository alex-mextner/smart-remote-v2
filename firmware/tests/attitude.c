#include "attitude.h"
#include <assert.h>
#include <math.h>
#include <stdio.h>
static void gravity(const float q[4], float a[3]) {
    a[0] = 2 * (q[1]*q[3]-q[0]*q[2]);
    a[1] = 2 * (q[2]*q[3]+q[0]*q[1]);
    a[2] = 1-2*(q[1]*q[1]+q[2]*q[2]);
}
int main(void) {
    attitude_t s = {0};
    const float z[3] = {0,0,1}, stopped[3] = {0,0,0};
    assert(attitude_update(&s,z,stopped,.01f,true));
    assert(fabsf(s.q[0]-1)<1e-5f && s.initialized && s.orientation_epoch==1);
    // A held 45-degree roll must level correctly even at startup.
    attitude_t tilted={0}; const float atilt[3]={0,.70710678f,.70710678f};
    assert(attitude_update(&tilted,atilt,stopped,.01f,true));
    float predicted[3]; gravity(tilted.q,predicted);
    assert(fabsf(predicted[1]-atilt[1])<1e-5f);
    // Quarter turn in yaw: accelerometer cannot observe/cancel yaw.
    const float turn[3]={0,0,90};
    for(int i=0;i<100;i++) assert(attitude_update(&s,z,turn,.01f,false));
    assert(fabsf(s.q[0]-.70710678f)<.001f && fabsf(s.q[3]-.70710678f)<.001f);
    // Gravity feedback removes roll error, preserving the yaw degree of freedom.
    attitude_t corrected={.q={.9238795f,.3826834f,0,0},.initialized=true};
    for(int i=0;i<800;i++) assert(attitude_update(&corrected,z,stopped,.01f,false));
    gravity(corrected.q,predicted); assert(fabsf(predicted[1])<.001f);
    // High linear acceleration must not tilt the estimate.
    float before[4]; for(int i=0;i<4;i++) before[i]=s.q[i];
    const float shock[3]={2,0,1};
    for(int i=0;i<100;i++) assert(attitude_update(&s,shock,stopped,.01f,false));
    for(int i=0;i<4;i++) assert(fabsf(before[i]-s.q[i])<1e-5f);
    // Never propagate NaNs or integrate a stalled/suspended time interval.
    const float bad[3]={NAN,0,1};
    assert(!attitude_update(&s,bad,stopped,.01f,true));
    assert(s.orientation_epoch==2 && s.continuity_fault);
    assert(!attitude_update(&s,z,stopped,.5f,true));
    assert(s.orientation_epoch==2); // repeated fault in the same episode
    assert(attitude_update(&s,z,stopped,.01f,true));
    assert(s.orientation_epoch==2 && !s.continuity_fault);
    attitude_discontinuity(&s);
    assert(s.orientation_epoch==3);
    for(int i=0;i<4;i++) assert(isfinite(s.q[i]));
    // A sustained small offset can be learnt only after a stationary dwell.
    attitude_t biased={0}; const float offset[3]={.12f,-.08f,.1f};
    for(int i=0;i<7000;i++) attitude_update(&biased,z,offset,.01f,true);
    assert(fabsf(biased.bias[2]-.1f)<.005f);
    float b=biased.bias[2];
    for(int i=0;i<100;i++) attitude_update(&biased,z,offset,.01f,false);
    assert(biased.bias[2]==b);
    // Explicit stationary commissioning can resolve offsets above the automatic gate.
    gyro_calibration_t calibration={0}; float calibrated[3];
    const float factory_offset[3]={.8f,-.6f,1.2f};
    for(int i=0;i<240;i++) assert(gyro_calibration_add(&calibration,z,factory_offset));
    assert(gyro_calibration_finish(&calibration,calibrated));
    assert(fabsf(calibrated[2]-1.2f)<1e-5f);
    calibration=(gyro_calibration_t){0};
    for(int i=0;i<240;i++) {
        float shaking[3]={.8f,-.6f,1.2f+((i&1)?1.f:-1.f)};
        assert(gyro_calibration_add(&calibration,z,shaking));
    }
    assert(!gyro_calibration_finish(&calibration,calibrated));
    calibration=(gyro_calibration_t){0};
    for(int i=0;i<20;i++) gyro_calibration_add(&calibration,z,factory_offset);
    assert(!gyro_calibration_finish(&calibration,calibrated));
    puts("attitude leveling, unobservable yaw, acceleration rejection and stationary bias passed");
}
