/* Z2 frame layer. No firmware or library calls.
 *
 * Wire: f0 7d 5a 32 <body, 8-to-7 packed> f7.
 * Body: u8 service_flags, u8 sequence, 0..89 payload bytes, u16le CRC.
 * CRC-16/CCITT-FALSE covers service_flags, sequence and payload.
 * Packing: each group of 1..7 body bytes becomes a header followed by their
 * low 7 bits. Header bit k holds byte k's high bit; unused bits are zero.
 */
#ifndef ZLINK_H
#define ZLINK_H

#include "zint.h"
#include "zoib_result.h"

#define ZL_MAX_WIRE     112     /* f0, signature 3, packed body, f7 */
#define ZL_MAX_PACKED   (ZL_MAX_WIRE - 5)               /* 107 */
#define ZL_MAX_BODY     93      /* 13 groups of 7 + 2: unpacked ZL_MAX_PACKED */
#define ZL_MAX_PAYLOAD  (ZL_MAX_BODY - 4)               /* flags, sequence, CRC */

#define ZL_REPLY        0x80
#define ZL_ERROR        0x40
#define ZL_SERVICE_MASK 0x3f

/* The receive state: the parser of the byte stream. All zero is the idle
 * state, so initialized data gives a defined state at boot. */
struct zl_rx {
    uint8_t st;                 /* 0 idle, 1..3 signature bytes seen, 4 frame, 5 too long */
    uint8_t n;                  /* packed bytes in buf */
    uint8_t buf[ZL_MAX_PACKED];
};

/* Feed one received byte. Bytes that are not part of our frame go to
 * vendor(), in order: real-time bytes (f8..ff) at once, the held f0 and
 * signature bytes on a mismatch before the byte that broke them. Returns 1
 * when a frame is complete (its packed body is buf[0..n-1]); the parser is
 * then idle again. A status byte inside a frame drops the frame and goes to
 * vendor(); a frame longer than ZL_MAX_PACKED is dropped at its f7. */
int zl_rx_byte(struct zl_rx *r, unsigned b, void (*vendor)(unsigned));

unsigned zl_crc16(const uint8_t *p, unsigned n);

/* Decode n packed bytes in place in scratch p. The n-byte scratch buffer
 * and the size object must be disjoint; both pointers are required. On OK,
 * *size is the decoded length excluding CRC (flags, sequence, and payload).
 * On failure, *size is unchanged and the scratch contents are unusable:
 * EINVAL for null, EBADMSG for length or packing, EINTEGRITY for CRC. */
zoib_result zl_body(uint8_t *p, unsigned n, unsigned *size);

/* Encode n bytes of flags, sequence, and payload (2..91), appending the CRC
 * to body before packing. Required non-null pointers designate disjoint
 * storage: out has capacity ZL_MAX_WIRE, body has capacity n+2, and size
 * holds the resulting wire length. Null or out-of-range n returns EINVAL
 * without accessing the buffers or changing *size. */
zoib_result zl_frame(uint8_t *out, uint8_t *body, unsigned n, unsigned *size);

#endif
