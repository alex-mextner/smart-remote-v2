#include "pose.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
int main(void) {
    const float q[4]={1,0,0,0};
    uint8_t data[POSE_BYTES];
    encode_pose(data,81,5,1000,q,1,2);
    // Independently produced with Python struct.pack('<BBIII4fBI',2,5,81,5,1000,1,0,0,0,1,2).
    const uint8_t golden[]={2,5,81,0,0,0,5,0,0,0,232,3,0,0,0,0,128,63,0,0,0,0,0,0,0,0,0,0,0,0,1,2,0,0,0};
    assert(sizeof(golden)==35 && POSE_BYTES==35);
    assert(!memcmp(data,golden,sizeof(golden)));
    puts("pose v2 endian/layout/epoch matches independent Python golden packet");
}
