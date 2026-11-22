#pragma once
#include "gesture.h"
#include "wire.h"
#include <string.h>
#define MAX_TARGETS 16
typedef struct {
    target_t target;
    char label[33];
} entry_t;
typedef struct {
    entry_t entries[MAX_TARGETS];
    uint8_t count;
    uint32_t revision;
} scene_t;
typedef struct {
    scene_t map;
    uint32_t crc, started;
    uint8_t expected;
    bool open;
} staging_t;

static inline uint32_t scene_byte(uint32_t crc, uint8_t b) {
    crc ^= b;
    for (int i = 0; i < 8; i++)
        crc = (crc >> 1) ^ ((0u - (crc & 1u)) & 0xedb88320u);
    return crc;
}
static inline uint32_t scene_crc(const scene_t *m) {
    uint32_t crc = ~0u;
    for (int i = 0; i < m->count; i++) {
        const entry_t *e = &m->entries[i];
        uint8_t h[6];
        put16(h, e->target.slot);
        h[2] = e->target.kind;
        h[3] = strlen(e->label);
        put16(h + 4, e->target.caps);
        for (unsigned j = 0; j < sizeof(h); j++)
            crc = scene_byte(crc, h[j]);
        for (const char *p = e->label; *p; p++)
            crc = scene_byte(crc, (uint8_t)*p);
    }
    return ~crc;
}
static inline bool utf8_ok(const uint8_t *s, size_t n, bool multiline) {
    for (size_t i = 0; i < n;) {
        uint32_t cp = s[i++];
        if (cp < 0x80) {
            if ((cp < 32 && !(multiline && cp == '\n')) || cp == 127)
                return false;
            continue;
        }
        int extra = cp < 0xe0 ? 1 : cp < 0xf0 ? 2 : 3;
        if (cp < 0xc2 || cp > 0xf4 || i + extra > n)
            return false;
        cp &= 0x7f >> (extra + 1);
        for (int j = 0; j < extra; j++) {
            uint8_t b = s[i++];
            if ((b & 0xc0) != 0x80)
                return false;
            cp = (cp << 6) | (b & 63);
        }
        if ((extra == 2 && cp < 0x800) || (extra == 3 && cp < 0x10000) ||
            (cp >= 0xd800 && cp <= 0xdfff) || cp > 0x10ffff)
            return false;
    }
    return true;
}
// A complete candidate is returned only on commit; the caller owns the active map.
static inline bool scene_part(staging_t *s, uint32_t session, const uint8_t *p, size_t n,
                              uint32_t now) {
    if (n < 21 || p[0] != 1 || u32(p + 2) != session || !u32(p + 6) || !p[12] ||
        p[12] > MAX_TARGETS || n != (size_t)21 + p[20] || p[20] > 32)
        return false;
    uint32_t rev = u32(p + 6), crc = u32(p + 16);
    uint16_t slot = u16(p + 10);
    uint8_t op = p[1], count = p[12], profile = p[13], len = p[20];
    if (op != 2 && (slot || len || profile || u16(p + 14)))
        return false;
    if (op == 1) {
        *s = (staging_t){
            .map.revision = rev, .crc = crc, .expected = count, .open = true, .started = now};
        return false;
    }
    if (!s->open || now - s->started > 10000 || rev != s->map.revision || count != s->expected ||
        crc != s->crc)
        return false;
    if (op == 2) {
        if (!slot || profile > 5 || (u16(p + 14) & ~0x7ffu) || !len ||
            !utf8_ok(p + 21, len, false)) {
            s->open = false;
            return false;
        }
        int i = 0;
        while (i < s->map.count && s->map.entries[i].target.slot < slot)
            i++;
        entry_t e = {.target = {slot, rev, profile, u16(p + 14)}};
        memcpy(e.label, p + 21, len);
        if (i < s->map.count && s->map.entries[i].target.slot == slot) {
            s->open = false;
            return false;
        }
        if (s->map.count >= count) {
            s->open = false;
            return false;
        }
        memmove(s->map.entries + i + 1, s->map.entries + i, (s->map.count - i) * sizeof(e));
        s->map.entries[i] = e;
        s->map.count++;
        return false;
    }
    s->open = false;
    return op == 3 && s->map.count == count && scene_crc(&s->map) == crc;
}

// Each wire entry is a fragment of one UTF-8 document. Joining inserts no separators.
static inline void join_snapshot(char out[769], char fragments[16][49], uint8_t count) {
    size_t offset = 0;
    for (unsigned i = 0; i < count; i++) {
        size_t n = strlen(fragments[i]);
        memcpy(out + offset, fragments[i], n);
        offset += n;
    }
    out[offset] = 0;
}
typedef struct {
    uint16_t slot;
    uint32_t revision;
} selection_request_t;
static inline bool resolve_selection(selection_request_t *r, const scene_t *scene, bool busy,
                                     uint8_t *index) {
    if (!r->slot || busy)
        return false;
    uint16_t slot = r->slot;
    r->slot = 0;
    if (r->revision != scene->revision)
        return false;
    for (uint8_t i = 0; i < scene->count; i++)
        if (scene->entries[i].target.slot == slot) {
            *index = i;
            return true;
        }
    return false;
}
