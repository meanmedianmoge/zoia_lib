#ifndef ZIR_H
#define ZIR_H
#include "zint.h"
#include "zoib_result.h"

/* ZIR1 is a little-endian header and the taps of one 48 kHz IR, stereo
 * interleaved. Value = Q31 mantissa * 2^shift. The taps start at byte 16,
 * so a file in an aligned buffer serves them in place. The CRC covers
 * every byte after its own field. */
enum { ZIR_RATE = 48000, ZIR_FRAMES = 4 * ZIR_RATE, ZIR_SHIFT = 16 };
#define ZIR_MAGIC 0x3152495au /* ZIR1 */
struct zir_file {
    uint32_t magic, crc;
    int32_t frames, shift;
    int32_t taps[];
};
ZOIB_ASSERT(sizeof(struct zir_file) == 16, zir_file_size);

static inline int zir_size(unsigned bytes)
{
    return bytes > sizeof(struct zir_file) && !(bytes & 7) &&
           bytes - sizeof(struct zir_file) <= 8u * ZIR_FRAMES;
}

/* CRC-32 in steps. Start with 0xffffffff, invert the final value. */
static inline uint32_t zir_crc(uint32_t crc, const uint8_t *p, unsigned n)
{
    while (n--) {
        crc ^= *p++;
        for (int j = 0; j < 8; ++j) crc = (crc >> 1) ^ (0xedb88320u & -(crc & 1u));
    }
    return crc;
}

/* Everything except the CRC. */
static inline zoib_result zir_header(const struct zir_file *f, unsigned bytes)
{
    if (!zir_size(bytes) || f->magic != ZIR_MAGIC || f->frames < 1 ||
        f->frames > ZIR_FRAMES || bytes != sizeof *f + 8u * (unsigned)f->frames ||
        f->shift < -ZIR_SHIFT || f->shift > ZIR_SHIFT) return ZOIB_EBADMSG;
    return ZOIB_OK;
}

static inline zoib_result zir_check(const struct zir_file *f, unsigned bytes)
{
    zoib_result r = zir_header(f, bytes);
    if (r != ZOIB_OK) return r;
    return ~zir_crc(~0u, (const uint8_t *)f + 8, bytes - 8) == f->crc ? ZOIB_OK : ZOIB_EINTEGRITY;
}
#endif
