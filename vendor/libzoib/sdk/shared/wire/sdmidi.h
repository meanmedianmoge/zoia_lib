/* SDMIDI v2. Requests are [version, op, args...] (at most 89 bytes).
 * Check version and arguments before effects. Missing fields or invalid
 * arguments are ZOIB_EINVAL, a present wrong version is ZOIB_EVERSION even
 * without an op, and unknown op is ZOIB_ENOTSUP. Errors use the shared
 * zoib_result, not a payload tag. All integers are little-endian. */
#ifndef ZSD_PROTOCOL_H
#define ZSD_PROTOCOL_H

#include "zint.h"
#include "zchunk.h"

#define ZSD_SERVICE 0x31
#define ZSD_PROTO 2
#define ZSD_DONE 0
#define ZSD_PENDING 1
#define ZSD_CHUNK ZTRANSFER_CHUNK
#define ZSD_FRAGMENT ZTRANSFER_FRAGMENT
#define ZSD_PAGE 5u
#define ZSD_LAST_INDEX 65535u
#define ZSD_NAME_SIZE 13u              /* 12 wire bytes plus local NUL */
#define ZSD_MAX_SIZE (16u * 1024u * 1024u)

/* OPEN_*, LIST, CLOSE, READ, COMMIT, REMOVE and their STATUS replies use
 * [DONE][result...] or [PENDING][ticket:u32]. Only matching STATUS advances
 * pending work. Tickets are nonzero and stable across polls. A completed
 * OPEN/READ uses its pending ticket as fd/transfer ID; READ at EOF returns
 * (0, 0, 1). COMMIT uses the WRITE_BEGIN transfer ID as its ticket. IDs
 * are not reused; stale IDs are ZOIB_ETICKET. Other ops return their
 * result directly without a discriminator. */
enum zsd_op {
    ZSD_OPEN_R      = 1,  /* name bytes -> fd:u32, file size:u32 */
    ZSD_OPEN_X      = 2,  /* as OPEN_R; exclusive create */
    ZSD_LIST        = 3,  /* first:u16 -> scanned:u8, complete (size:u32, len:u8, name) records */
    ZSD_CLOSE       = 4,  /* fd:u32 -> empty result */
    ZSD_SEEK        = 5,  /* fd:u32, offset:u32 -> empty ACK */
    ZSD_READ        = 6,  /* fd:u32, offset:u32, len:u16 -> transfer:u32, len:u16, Adler:u32 */
    ZSD_FETCH       = 7,  /* transfer:u32, offset:u16 -> raw fragment */
    ZSD_WRITE_BEGIN = 8,  /* fd:u32, offset:u32, raw len:u16, encoded len:u16, Adler:u32 -> transfer:u32 */
    ZSD_DATA        = 9,  /* transfer:u32, offset:u16, 1..ZSD_FRAGMENT bytes -> empty ACK */
    ZSD_COMMIT      = 10, /* transfer:u32 -> committed raw len:u16 */
    ZSD_STATUS      = 11, /* ticket:u32 -> pending or completed operation result */
    ZSD_OPEN_W      = 12, /* as OPEN_R; create or truncate */
    ZSD_REMOVE      = 13, /* name bytes -> empty result; requires no open fd */
};

/* A strict subset of ASCII 8.3, no FAT alias/escape/wildcard spellings.
 * Writes uppercase bytes without a terminating NUL. */
static inline int name_ok(const uint8_t *p, unsigned n, char *out)
{
    unsigned part = 0;
    unsigned limit = 8;

    if (!n || n >= ZSD_NAME_SIZE) {
        return 0;
    }

    for (unsigned i = 0; i < n; ++i) {
        unsigned c = p[i];

        if (c >= 'a' && c <= 'z') {
            c -= 'a' - 'A';
        }
        if (c == '.' && limit == 8 && part) {
            part = 0;
            limit = 3;
        } else if (((c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') || c == '_' ||
                    c == '-') &&
                   part < limit) {
            ++part;
        } else {
            return 0;
        }

        out[i] = c;
    }

    return part != 0;
}
#endif
