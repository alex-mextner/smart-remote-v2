#include "text_snapshot.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
static size_t frame(uint8_t p[66],uint32_t serial,uint8_t index,uint8_t count,const char *text) {
    memset(p,0,66);p[0]=1;put32(p+1,81);put32(p+5,9);put16(p+9,3);put32(p+11,serial);
    p[15]=index;p[16]=count;p[17]=strlen(text);memcpy(p+18,text,p[17]);return 18+p[17];
}
int main(void) {
    text_snapshot_t s={0};uint8_t p[66];char out[TEXT_CAPACITY+1]="previous";
    size_t n=frame(p,1,1,2,"world");
    assert(!text_snapshot_part(&s,81,9,p,n,10));
    n=frame(p,1,0,2,"Hello ");assert(text_snapshot_part(&s,81,9,p,n,11));
    text_snapshot_commit(&s,out);assert(!strcmp(out,"Hello world"));
    assert(!text_snapshot_part(&s,81,9,p,n,12)); // old committed serial
    n=frame(p,2,0,2,"A");assert(!text_snapshot_part(&s,81,9,p,n,20));
    assert(!text_snapshot_part(&s,81,9,p,n,21)); // identical duplicate is harmless
    n=frame(p,2,0,2,"B");assert(!text_snapshot_part(&s,81,9,p,n,22)); // conflict poisons serial
    n=frame(p,2,1,2,"C");assert(!text_snapshot_part(&s,81,9,p,n,23));
    // Full 3072-byte snapshot arriving in reverse order.
    char block[49];memset(block,'q',48);block[48]=0;
    for(int i=63;i>=0;i--) {
        n=frame(p,3,i,64,block);bool complete=text_snapshot_part(&s,81,9,p,n,100+(63-i)*100);
        assert(complete==(i==0));
    }
    text_snapshot_commit(&s,out);assert(strlen(out)==3072);
    // Replay and a timed-out transfer do not change active content.
    n=frame(p,4,0,2,"bad");assert(!text_snapshot_part(&s,81,9,p,n,9000));
    n=frame(p,4,1,2,"late");assert(!text_snapshot_part(&s,81,9,p,n,25001));
    assert(strlen(out)==3072);
    n=frame(p,5,0,1,"\xc3");assert(!text_snapshot_part(&s,81,9,p,n,26000));
    n=frame(p,6,0,1,"ok");assert(!text_snapshot_part(&s,82,9,p,n,26001));
    assert(!text_snapshot_part(&s,81,10,p,n,26001));
    assert(text_snapshot_part(&s,81,9,p,n,26001));text_snapshot_commit(&s,out);assert(!strcmp(out,"ok"));
    puts("text 3072-byte bounds, atomicity, reorder, replay, duplicate and timeout checks passed");
}
