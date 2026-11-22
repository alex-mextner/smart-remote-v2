#include "gesture.h"
#include <math.h>
bool select_target(gesture_t *g, target_t target) {
    if (g->side || g->touch)
        return false;
    if (target.slot != g->target.slot || target.revision != g->target.revision)
        g->tap_pending = false;
    g->target = target;
    return true;
}
void ring_down(gesture_t *g, float degrees, uint32_t now) {
    if (g->side || g->touch)
        return;
    g->touch = true;
    g->ordinary = g->muted = false;
    g->samples = 0;
    g->angle = degrees;
    g->arc = g->remainder = 0;
    g->started = now;
    g->step_time = now - 35;
}
void ring_move(gesture_t *g, float degrees, uint32_t now) {
    if (!g->touch || g->muted)
        return;
    float delta = remainderf(degrees - g->angle, 360.f);
    g->angle = degrees;
    if (fabsf(delta) > 55.f) {
        g->ordinary = true;
        g->remainder = 0;
        return;
    }
    if (fabsf(delta) < 0.01f)
        return;
    ++g->samples;
    g->arc += delta;
    g->remainder += delta;
    uint32_t elapsed = now - g->started;
    if (elapsed > 150 || g->arc > 6 || (elapsed >= 70 && -g->arc < elapsed * 0.20f))
        g->ordinary = true;
    if (g->target.kind == 1 && !g->ordinary && g->samples >= 3 && g->arc <= -40 &&
        -g->arc >= elapsed * 0.42f) {
        g->muted = true;
        g->emit(g->target, MUTE, 1, 0);
        return;
    }
    if (now - g->step_time >= 35 && fabsf(g->remainder) >= 8) {
        int sign = g->remainder > 0 ? 1 : -1;
        g->remainder = fmodf(g->remainder, 8);
        g->step_time = now;
        g->emit(g->target, VOLUME, sign, 0);
    }
}
void side_down(gesture_t *g, uint32_t now) {
    if (g->touch || g->side)
        return;
    if (now - g->tap_time > 330)
        g->tap_pending = false;
    g->side = true;
    g->moved = g->menu = false;
    g->side_time = now;
    g->motion_time = now;
    g->travel = g->dx = g->dy = 0;
}
void side_motion(gesture_t *g, float x, float y, uint32_t now) {
    if (!g->side || g->menu || now - g->side_time < 25)
        return;
    g->travel += hypotf(x, y);
    g->dx += x;
    g->dy += y;
    if (g->travel < 4)
        return;
    g->moved = true;
    g->tap_pending = false;
    if (now - g->motion_time < 24)
        return;
    int dx = (int)fmaxf(-100, fminf(100, g->dx));
    int dy = (int)fmaxf(-100, fminf(100, g->dy));
    if (dx || dy) {
        g->emit(g->target, POINTER, dx, dy);
        g->motion_time = now;
        // Drop saturated excess immediately instead of carrying a delayed cursor jump.
        g->dx = fmodf(g->dx, 1.0f);
        g->dy = fmodf(g->dy, 1.0f);
    }
}
void side_tick(gesture_t *g, uint32_t now) {
    if (g->side && !g->moved && !g->menu && now - g->side_time >= 650) {
        g->menu = true;
        g->tap_pending = false;
        g->emit(g->target, CONTEXT, 0, 0);
    }
}
void side_up(gesture_t *g, uint32_t now) {
    if (!g->side)
        return;
    if (!g->menu && !g->moved && now - g->side_time <= 220) {
        if (g->tap_pending && g->side_time - g->tap_time <= 330) {
            g->emit(g->target, CLICK, 0, 0);
            g->tap_pending = false;
        } else {
            g->tap_pending = true;
            g->tap_time = now;
        }
    } else
        g->tap_pending = false;
    g->side = false;
    g->dx = g->dy = 0;
}
