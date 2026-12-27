/*
 * zlink.c: the frame layer of zmidi; see zlink.h. No firmware call, no
 * library call: the monitor and the host test compile this same file.
 */

#include "zlink.h"

static const uint8_t zl_sig[] = { 0xf0, 0x7d, 0x5a, 0x32 };

int zl_rx_byte(struct zl_rx *r, unsigned b, void (*vendor)(unsigned))
{
    if (b >= 0xf8) {                    /* real time: never part of a frame */
        vendor(b);
        return 0;
    }

    if (r->st >= 4) {
        if (b < 0x80) {
            if (r->n < ZL_MAX_PACKED) {
                r->buf[r->n++] = (uint8_t)b;
            } else {
                r->st = 5;              /* too long: drop it at its end */
            }
            return 0;
        }

        unsigned state = r->st;
        r->st = 0;
        if (b == 0xf7) {
            return state == 4;
        }

        /* Another status byte ends this frame and starts a new message. */
    } else if (r->st) {
        if (b == zl_sig[r->st]) {
            if (++r->st == sizeof(zl_sig)) {
                r->n = 0;
            }
            return 0;
        }

        /* Not our signature. Replay the bytes we held back. */
        for (unsigned i = 0; i < r->st; ++i) {
            vendor(zl_sig[i]);
        }

        r->st = 0;
    }

    if (b == 0xf0) {
        r->st = 1;
        return 0;
    }

    vendor(b);
    return 0;
}


/* Seven-bit packing */

/* Each header carries the high bits of up to seven following bytes.
 * Return zero for malformed packing; a frame body always has data. */
static unsigned unpack(uint8_t *p, unsigned n)
{
    unsigned i = 0;
    unsigned o = 0;

    while (i < n) {
        unsigned h = p[i++];
        unsigned count = n - i;
        if (count > 7) {
            count = 7;
        }
        if (!count || (h >> count)) {
            return 0;           /* header only, high bit, or unused bits */
        }

        for (unsigned k = 0; k < count; ++k) {
            unsigned b = p[i++];
            if (b & 0x80) {
                return 0;
            }
            p[o++] = (uint8_t)(b | (((h >> k) & 1) << 7));
        }
    }

    return o;
}

static unsigned pack(uint8_t *out, const uint8_t *in, unsigned n)
{
    unsigned i = 0;
    unsigned o = 0;

    while (i < n) {
        unsigned h = o++;
        out[h] = 0;

        for (unsigned k = 0; k < 7 && i < n; ++k, ++i) {
            out[h] |= (uint8_t)((in[i] >> 7) << k);
            out[o++] = in[i] & 0x7f;
        }
    }

    return o;
}


/* Frame checksum and payload */

unsigned zl_crc16(const uint8_t *p, unsigned n)
{
    unsigned c = 0xffff;

    while (n-- > 0) {
        c ^= (unsigned)*p++ << 8;

        for (unsigned k = 0; k < 8; ++k) {
            c = (c & 0x8000) ? (c << 1) ^ 0x1021 : c << 1;
        }
    }

    return c & 0xffff;
}

zoib_result zl_body(uint8_t *p, unsigned n, unsigned *size)
{
    if (!p || !size) {
        return ZOIB_EINVAL;
    }
    if (n < 5 || n > ZL_MAX_PACKED) {
        return ZOIB_EBADMSG;
    }

    unsigned len = unpack(p, n);
    if (len < 4) {
        return ZOIB_EBADMSG;
    }

    len -= 2;
    if (zl_crc16(p, len) != (p[len] | ((unsigned)p[len + 1] << 8))) {
        return ZOIB_EINTEGRITY;
    }

    *size = len;
    return ZOIB_OK;
}

zoib_result zl_frame(uint8_t *out, uint8_t *body, unsigned n, unsigned *size)
{
    if (!out || !body || !size || n < 2 || n > ZL_MAX_BODY - 2) {
        return ZOIB_EINVAL;
    }

    unsigned c = zl_crc16(body, n);
    body[n] = (uint8_t)c;
    body[n + 1] = (uint8_t)(c >> 8);

    for (unsigned i = 0; i < sizeof(zl_sig); ++i) {
        out[i] = zl_sig[i];
    }

    unsigned wire = sizeof(zl_sig) + pack(out + sizeof(zl_sig), body, n + 2);
    out[wire++] = 0xf7;
    *size = wire;
    return ZOIB_OK;
}
