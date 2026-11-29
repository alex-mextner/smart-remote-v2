#pragma once
#include <stdint.h>
#include <stdbool.h>

enum action {
    UP = 1,
    DOWN,
    LEFT,
    RIGHT,
    OK,
    BACK,
    POWER,
    VOICE_START,
    VOICE_STOP,
    PLAY,
    VOLUME,
    MUTE,
    BRIGHTNESS,
    TEMPERATURE,
    COLOR,
    INFO,
    POINTER,
    CLICK,
    CONTEXT,
    SCROLL,
    SELECT,
    FIND,
    FIND_STOP,
    STATE,
    SYNC,
    TEXT_PAGE
};
typedef struct {
    uint16_t slot;
    uint32_t revision;
    uint8_t kind;
    uint16_t caps;
} target_t;
typedef void (*emit_t)(target_t, enum action, int, int);
typedef struct {
    target_t target;
    emit_t emit;
    bool touch, side, ordinary, muted, moved, menu, tap_pending;
    uint32_t started, step_time, side_time, tap_time, motion_time;
    float angle, arc, remainder, dx, dy;
    unsigned samples;
} gesture_t;
bool select_target(gesture_t *g, target_t target);
void ring_down(gesture_t *g, float degrees, uint32_t now);
void ring_move(gesture_t *g, float degrees, uint32_t now);
void side_down(gesture_t *g, uint32_t now);
void side_motion(gesture_t *g, float x, float y, uint32_t now);
void side_rotation(gesture_t *g, const float q[4], const float rates[3], float dt, uint32_t now);
void side_tick(gesture_t *g, bool raw_down, uint32_t now);
void side_up(gesture_t *g, uint32_t now);
