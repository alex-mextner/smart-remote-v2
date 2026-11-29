#include "gesture.h"
#include "wire.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
static int count, counts[26], last_x, last_y;
static void record(target_t t, enum action a, int x, int y) {
    assert(t.slot == 1);
    last_y = y;
    count++;
    counts[a]++;
    last_x = x;
}
static gesture_t reset(void) {
    memset(counts, 0, sizeof(counts));
    count = 0;
    return (gesture_t){.target = {.slot = 1, .revision = 7, .kind = 1}, .emit = record};
}
static void pointer_projection(void) {
    const float h = .70710678f;
    // Same world rates (+31 pitch, +51 yaw), expressed in the rolled sensor frame.
    const float poses[][4] = {{1,0,0,0}, {h,0,h,0}, {h,0,-h,0}, {0,0,1,0}};
    const float rates[][3] = {{31,0,51}, {-51,0,31}, {51,0,-31}, {-31,0,-51}};
    for (unsigned i = 0; i < 4; ++i) {
        gesture_t g = reset();
        side_down(&g, 0);
        side_rotation(&g, poses[i], rates[i], .025f, 40);
        assert(count == 1 && counts[POINTER] == 1 && last_x == -10 && last_y == 6);
        side_rotation(&g, poses[i], (float[]){0,400,0}, .025f, 80);
        assert(count == 1);
    }
    // A grip 89 degrees up leaves screen horizontal ill-conditioned.
    gesture_t g = reset();
    side_down(&g, 0);
    side_rotation(&g, (float[]){.71325045f,.70090926f,0,0}, rates[0], .025f, 40);
    assert(count == 0);
    side_rotation(&g, poses[0], rates[0], .025f, 80);
    assert(count == 1 && last_x == -10 && last_y == 6);
}
static void clutch_jitter(void) {
    gesture_t g = reset();
    side_down(&g, 0);
    for (int i = 0; i < 8; ++i)
        side_motion(&g, (i % 2) ? -1 : 1, 0, 36 + 12 * i);
    side_up(&g, 150);
    side_down(&g, 200);
    side_up(&g, 260);
    assert(count == 1 && counts[CLICK] == 1);
    g = reset();
    side_down(&g, 0);
    side_up(&g, 80);
    side_down(&g, 150);
    side_motion(&g, 5, 0, 190);
    side_up(&g, 220);
    assert(count == 1 && counts[POINTER] == 1);
}
static void clutch_poll_without_samples(void) {
    gesture_t g = reset();
    side_down(&g, 0);
    side_tick(&g, true, 649);
    side_tick(&g, false, 650);
    side_up(&g, 668);
    assert(count == 0);
    side_down(&g, 1000);
    side_tick(&g, true, 1650);
    side_tick(&g, true, 1670);
    side_up(&g, 1700);
    assert(count == 1 && counts[CONTEXT] == 1);
}
int main(void) {
    gesture_t g = reset();
    ring_down(&g, -170, 100);
    ring_move(&g, 179, 115);
    assert(count == 1 && counts[VOLUME] == 1 && last_x == -1);
    ring_move(&g, 165, 125);
    ring_move(&g, 146, 145);
    assert(counts[MUTE] == 1);
    int frozen = count;
    ring_move(&g, 170, 205);
    assert(count == frozen);
    g.touch = false;
    ring_down(&g, 0, 300);
    ring_move(&g, -8, 380);
    ring_move(&g, -28, 393);
    ring_move(&g, -49, 407);
    ring_move(&g, -71, 416);
    assert(counts[MUTE] == 1 && counts[VOLUME] >= 2);
    assert(!select_target(&g, (target_t){.slot = 2}));
    g = reset();
    ring_down(&g, 0, 0);
    for (int i = 1; i <= 20; i++)
        ring_move(&g, i, 10 * i);
    int slow = counts[VOLUME];
    g = reset();
    ring_down(&g, 0, 0);
    for (int i = 1; i <= 20; i++)
        ring_move(&g, 4 * i, 10 * i);
    assert(counts[VOLUME] > slow);
    g = reset();
    side_down(&g, 5);
    side_motion(&g, 9, 0, 40);
    side_tick(&g, true, 800);
    assert(counts[CONTEXT] == 0 && counts[POINTER] == 1);
    side_up(&g, 810);
    side_motion(&g, 100, 0, 830);
    assert(counts[POINTER] == 1);
    side_down(&g, 900);
    side_up(&g, 975);
    side_down(&g, 1010);
    side_up(&g, 1080);
    assert(counts[CLICK] == 1);
    side_down(&g, 1200);
    side_tick(&g, true, 1900);
    side_tick(&g, true, 1910);
    side_up(&g, 1920);
    assert(counts[CONTEXT] == 1 && counts[CLICK] == 1);
    clutch_jitter();
    pointer_projection();
    clutch_poll_without_samples();
    // Shared vector from tests/test_core.py, calculated independently of the C codec.
    packet_t f = {1, 0x11223344, 1, 7, 2, VOLUME, 0, -2, 0, 500, 1234};
    uint8_t actual[28], expected[] = {1, 1, 0x44, 0x33, 0x22, 0x11, 1, 0, 0,    0, 7,    0, 0, 0,
                                      2, 0, 11,   0,    0xfe, 0xff, 0, 0, 0xf4, 1, 0xd2, 4, 0, 0};
    encode(actual, &f);
    assert(memcmp(actual, expected, 28) == 0);
    packet_t restored;
    assert(decode(&restored, actual, 28) && restored.x == -2);
    actual[17] = 0x80;
    assert(!decode(&restored, actual, 28));
    puts("gesture, timing, lock and packet checks passed");
}
