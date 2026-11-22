#include "scene.h"
#include "actions.h"
#include <assert.h>
#include <stdio.h>
static int last_action, last_value;
static void capture(target_t t, enum action a, int x, int y) {
    (void)t;
    (void)y;
    last_action = a;
    last_value = x;
}
int main(void) {
    gesture_t g = {.target = {1, 2, 3, CAP_BRIGHT | CAP_TEMP}, .emit = capture};
    swipe(&g, 0, -40);
    assert(last_action == BRIGHTNESS && last_value == 5);
    swipe(&g, -50, 5);
    assert(last_action == TEMPERATURE && last_value == -100);
    g.target.kind = 4;
    g.target.caps = 0x7ff;
    last_action = 0;
    swipe(&g, 0, -40);
    assert(!last_action && !allowed(g.target, POWER) && allowed(g.target, INFO));
    staging_t s = {0};
    scene_t expected = {.entries = {{{2, 5, 3, 0xe1}, "Lamp"}}, .count = 1, .revision = 5};
    uint8_t frame[25] = {1, 1};
    put32(frame + 2, 88);
    put32(frame + 6, 5);
    frame[12] = 1;
    assert(scene_crc(&expected) == 0x582671d8); // Python zlib.crc32 reference
    put32(frame + 16, scene_crc(&expected));
    assert(!scene_part(&s, 88, frame, 21, 100) && s.open);
    frame[1] = 2;
    put16(frame + 10, 2);
    frame[13] = 3;
    put16(frame + 14, 0xe1);
    frame[20] = 4;
    memcpy(frame + 21, "Lamp", 4);
    assert(!scene_part(&s, 88, frame, sizeof(frame), 102) && s.map.count == 1);
    uint8_t commit[21];
    memcpy(commit, frame, 21);
    commit[1] = 3;
    put16(commit + 10, 0);
    commit[13] = commit[14] = commit[15] = commit[20] = 0;
    assert(!scene_part(&s, 87, commit, 21, 103));
    assert(scene_part(&s, 88, commit, 21, 104));
    assert(!strcmp(s.map.entries[0].label, "Lamp"));
    commit[1] = 1;
    scene_part(&s, 88, commit, 21, 200);
    scene_part(&s, 88, frame, 25, 201);
    scene_part(&s, 88, frame, 25, 202);
    assert(!s.open);
    commit[1] = 3;
    assert(!scene_part(&s, 88, commit, 21, 203));
    commit[1] = 1;
    scene_part(&s, 88, commit, 21, 300);
    frame[21] = 'X';
    scene_part(&s, 88, frame, 25, 302);
    commit[1] = 3;
    assert(!scene_part(&s, 88, commit, 21, 304));
    commit[1] = 1;
    scene_part(&s, 88, commit, 21, 400);
    frame[21] = 'L';
    scene_part(&s, 88, frame, 25, 401);
    commit[1] = 3;
    assert(!scene_part(&s, 88, commit, 21, 10500));
    selection_request_t r = {.slot=2, .revision=5};
    uint8_t ix = 99;
    assert(!resolve_selection(&r, &expected, true, 1, 50, &ix) && r.slot == 2 && ix == 99);
    assert(resolve_selection(&r, &expected, false, 1, 50, &ix) && ix == 0 && !r.slot);
    r = (selection_request_t){.slot=2, .revision=4};
    assert(!resolve_selection(&r, &expected, false, 1, 50, &ix) && !r.slot);
    r = (selection_request_t){.slot=2, .revision=5, .orientation_epoch=4, .pose_uptime=100, .ttl=100};
    assert(!resolve_selection(&r,&expected,true,4,150,&ix) && r.slot==2);
    assert(!resolve_selection(&r,&expected,false,4,201,&ix) && !r.slot); // expired while held
    r = (selection_request_t){.slot=2, .revision=5, .orientation_epoch=4, .pose_uptime=100, .ttl=100};
    assert(!resolve_selection(&r,&expected,true,5,120,&ix) && !r.slot); // lost epoch, still held
    r = (selection_request_t){.slot=2, .revision=5, .orientation_epoch=5, .pose_uptime=100, .ttl=100};
    assert(resolve_selection(&r,&expected,false,5,120,&ix) && ix==0);
    r = (selection_request_t){.slot=2, .revision=5, .orientation_epoch=5, .pose_uptime=UINT32_MAX-49, .ttl=100};
    assert(resolve_selection(&r,&expected,false,5,10,&ix)); // monotonic32 rollover
    r = (selection_request_t){.slot=2, .revision=5};
    assert(resolve_selection(&r,&expected,false,99,100000,&ix)); // manual choice is not pose-gated
    puts("lamp axes, plant restrictions, manifest integrity, replay and expiry checks passed");
}
