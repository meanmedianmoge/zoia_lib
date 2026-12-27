/* Unaligned wire integers. Callers establish 1..4 available bytes first. */
#ifndef ZBYTES_H
#define ZBYTES_H
#include "zint.h"
static inline unsigned zget_le(const uint8_t *p, unsigned n)
{
    unsigned value = 0;

    while (n)
        value = (value << 8) | p[--n];

    return value;
}

static inline uint8_t *zput_le(uint8_t *p, unsigned value, unsigned n)
{
    while (n--) {
        *p++ = value;
        value >>= 8;
    }
    return p;
}
#endif
