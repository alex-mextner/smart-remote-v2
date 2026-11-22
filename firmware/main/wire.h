#pragma once
#include <stdint.h>
#include <stdbool.h>
#include <stddef.h>
typedef struct {
    uint8_t kind;
    uint32_t session, sequence, revision;
    uint16_t slot;
    uint8_t action, flags;
    int16_t x, y;
    uint16_t ttl;
    uint32_t uptime;
} packet_t;
static inline uint16_t u16(const uint8_t *p) { return (uint16_t)(p[0] | (p[1] << 8)); }
static inline uint32_t u32(const uint8_t *p) { return u16(p) | ((uint32_t)u16(p + 2) << 16); }
static inline void put16(uint8_t *p, uint16_t n) {
    p[0] = n;
    p[1] = n >> 8;
}
static inline void put32(uint8_t *p, uint32_t n) {
    put16(p, n);
    put16(p + 2, n >> 16);
}
static inline void encode(uint8_t *p, const packet_t *f) {
    p[0] = 1;
    p[1] = f->kind;
    put32(p + 2, f->session);
    put32(p + 6, f->sequence);
    put32(p + 10, f->revision);
    put16(p + 14, f->slot);
    p[16] = f->action;
    p[17] = f->flags;
    put16(p + 18, f->x);
    put16(p + 20, f->y);
    put16(p + 22, f->ttl);
    put32(p + 24, f->uptime);
}
static inline bool decode(packet_t *f, const uint8_t *p, size_t n) {
    if (n != 28 || p[0] != 1 || p[1] < 1 || p[1] > 4 || !u32(p + 2) || (!u32(p + 6) && p[1] != 4) ||
        (p[17] & ~1) || !p[16] || p[16] > 25 || !u16(p + 22) || u16(p + 22) > 10000)
        return false;
    *f = (packet_t){p[1],       u32(p + 2), u32(p + 6),           u32(p + 10),          u16(p + 14),
                    p[16],      p[17],      (int16_t)u16(p + 18), (int16_t)u16(p + 20), u16(p + 22),
                    u32(p + 24)};
    return true;
}
