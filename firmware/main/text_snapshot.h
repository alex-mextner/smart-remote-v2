#pragma once
#include "scene.h"

#define TEXT_CHUNKS 64
#define TEXT_CHUNK_BYTES 48
#define TEXT_CAPACITY (TEXT_CHUNKS * TEXT_CHUNK_BYTES)
#define TEXT_TIMEOUT_MS 15000u

typedef struct {
    char fragments[TEXT_CHUNKS][TEXT_CHUNK_BYTES + 1];
    uint64_t seen;
    uint32_t serial, committed_serial, started;
    uint16_t slot;
    uint8_t count;
    bool complete, blocked;
} text_snapshot_t;

static inline bool text_snapshot_part(text_snapshot_t *s, uint32_t session, uint32_t revision,
                                      const uint8_t *p, size_t n, uint32_t now) {
    if (n < 18 || p[0] != 1 || u32(p + 1) != session || u32(p + 5) != revision ||
        !u16(p + 9) || !u32(p + 11) || !p[16] || p[16] > TEXT_CHUNKS || p[15] >= p[16] ||
        p[17] > TEXT_CHUNK_BYTES || n != (size_t)18 + p[17] ||
        !utf8_ok(p + 18, p[17], true))
        return false;
    uint32_t serial = u32(p + 11);
    if (serial <= s->committed_serial || serial < s->serial)
        return false;
    if (serial > s->serial) {
        s->serial = serial;
        s->slot = u16(p + 9);
        s->count = p[16];
        s->started = now;
        s->seen = 0;
        s->blocked = s->complete = false;
    }
    if (s->blocked)
        return false;
    if (now - s->started >= TEXT_TIMEOUT_MS || s->slot != u16(p + 9) || s->count != p[16]) {
        s->blocked = true;
        return false;
    }
    unsigned index = p[15], size = p[17];
    uint64_t bit = UINT64_C(1) << index;
    if ((s->seen & bit) &&
        (strlen(s->fragments[index]) != size || memcmp(s->fragments[index], p + 18, size))) {
        s->blocked = true;
        return false;
    }
    memcpy(s->fragments[index], p + 18, size);
    s->fragments[index][size] = 0;
    s->seen |= bit;
    uint64_t expected = s->count == 64 ? UINT64_MAX : (UINT64_C(1) << s->count) - 1;
    s->complete = s->seen == expected;
    return s->complete;
}

static inline void text_snapshot_commit(text_snapshot_t *s, char out[TEXT_CAPACITY + 1]) {
    if (!s->complete || s->blocked)
        return;
    size_t offset = 0;
    for (unsigned i = 0; i < s->count; i++) {
        size_t n = strlen(s->fragments[i]);
        memcpy(out + offset, s->fragments[i], n);
        offset += n;
    }
    out[offset] = 0;
    s->committed_serial = s->serial;
    s->complete = false;
}
