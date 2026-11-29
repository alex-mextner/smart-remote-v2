#pragma once
#include <stdbool.h>
#include <stdint.h>

// Single Zigbee stack writer. Odd generations are associated, even ones detached.
// A successful SDK rejoin is a new link even if no separate leave was reported.
static inline uint32_t link_signal(uint32_t generation, bool joined) {
    if (joined)
        return (generation + 1u) | 1u;
    return generation + (generation & 1u);
}
static inline bool link_current(uint32_t expected, uint32_t current) {
    return (expected & 1u) && expected == current;
}

typedef struct {
    uint32_t generation;
    bool hello_sent, ready, keys_armed, ignore_touch;
} link_sync_t;

static inline bool link_observe(link_sync_t *app, uint32_t generation) {
    if (generation == app->generation)
        return false;
    *app = (link_sync_t){.generation = generation, .ignore_touch = app->ignore_touch};
    return true;
}
static inline bool link_accepts_manifest(const link_sync_t *app) {
    return (app->generation & 1u) && app->hello_sent;
}

static inline bool link_key_edges(link_sync_t *app, uint8_t keys) {
    if (app->ready && app->keys_armed)
        return true;
    app->keys_armed = app->ready && !keys;
    return false;
}
static inline bool link_touch_press(link_sync_t *app, bool busy) {
    app->ignore_touch = app->ignore_touch || !app->ready || busy;
    return !app->ignore_touch;
}
