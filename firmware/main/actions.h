#pragma once
#include "gesture.h"
#include <stdlib.h>
enum cap {
    CAP_POWER = 1,
    CAP_NAV = 2,
    CAP_PLAY = 4,
    CAP_VOL = 8,
    CAP_VOICE = 16,
    CAP_TEMP = 32,
    CAP_RGB = 64,
    CAP_BRIGHT = 128,
    CAP_POINTER = 256,
    CAP_INFO = 512
};
static inline bool allowed(target_t t, enum action a) {
    if (!t.slot)
        return false;
    if (a == SELECT)
        return true;
    if (t.kind == 4)
        return (a == INFO || a == TEXT_PAGE) && (t.caps & CAP_INFO);
    if (t.kind == 5)
        return a == INFO && (t.caps & CAP_INFO);
    switch (a) {
    case UP:
    case DOWN:
    case LEFT:
    case RIGHT:
    case OK:
    case BACK:
        return t.caps & CAP_NAV;
    case POWER:
        return t.caps & CAP_POWER;
    case PLAY:
        return t.caps & CAP_PLAY;
    case VOICE_START:
    case VOICE_STOP:
        return t.caps & CAP_VOICE;
    case VOLUME:
    case MUTE:
        return t.caps & CAP_VOL;
    case BRIGHTNESS:
        return t.kind == 3 && (t.caps & CAP_BRIGHT);
    case TEMPERATURE:
        return (t.kind == 2 || t.kind == 3) && (t.caps & CAP_TEMP);
    case COLOR:
        return t.kind == 3 && (t.caps & CAP_RGB);
    case POINTER:
    case CLICK:
    case CONTEXT:
    case SCROLL:
        return t.caps & CAP_POINTER;
    case INFO:
        return t.caps & CAP_INFO;
    default:
        return false;
    }
}
static inline void swipe(gesture_t *g, int dx, int dy) {
    target_t t = g->target;
    enum action a;
    int value = 0;
    if (t.kind == 3 && abs(dx) > abs(dy)) {
        a = TEMPERATURE;
        value = dx > 0 ? 100 : -100;
    } else if (t.kind == 3) {
        a = BRIGHTNESS;
        value = dy < 0 ? 5 : -5;
    } else if (abs(dx) > abs(dy))
        a = dx > 0 ? RIGHT : LEFT;
    else
        a = dy < 0 ? UP : DOWN;
    if (allowed(t, a))
        g->emit(t, a, value, 0);
}
