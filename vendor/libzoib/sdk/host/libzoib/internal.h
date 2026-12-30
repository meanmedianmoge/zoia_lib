#ifndef ZOIB_CONTROL_INTERNAL_H
#define ZOIB_CONTROL_INTERNAL_H
#include "zoib.h"
#include "wire/zlink.h"
#include "wire/zbytes.h"
#include <stdbool.h>
#include <string.h>

unsigned reply_timeout(const zoib_session *);
zoib_result session_now_ms(const zoib_session *, uint64_t *out);
zoib_result session_delay_ms(const zoib_session *, unsigned ms);
zoib_result send_once(zoib_session *, const uint8_t *, size_t);

/* Only an explicit remote refusal counts as an absent PATCHMID feature set. */
zoib_result patch_features_optional(zoib_patch *, uint32_t *out);

/* A reply borrows the session's decoded frame until the next request.
 * Passing a null out requires an empty successful reply. */
struct reply { const uint8_t *data; unsigned size; };
/* POWF and SRAM take a single opcode with no protocol version byte. */
zoib_result request_stats(zoib_session *, unsigned service, unsigned op, struct reply *, bool *refused);
zoib_result request_once(zoib_session *, unsigned service, unsigned version, unsigned op,
                         const void *args, unsigned size);
/* Only a matched, well-formed remote error sets refused. Callback failures
 * can carry the same result code without saying anything about acceptance. */
zoib_result request_with_origin(zoib_session *s, unsigned service, unsigned version, unsigned op,
                                const void *args, unsigned size, struct reply *out, bool *refused);
static inline zoib_result request(zoib_session *s, unsigned service, unsigned version, unsigned op,
                                  const void *args, unsigned size, struct reply *out)
{
    return request_with_origin(s, service, version, op, args, size, out, NULL);
}

static inline uint32_t get32(const uint8_t *p) { return zget_le(p, 4); }
static inline unsigned get16(const uint8_t *p) { return zget_le(p, 2); }
static inline void put16(uint8_t *p, unsigned v) { zput_le(p, v, 2); }
static inline void put32(uint8_t *p, uint32_t v) { zput_le(p, v, 4); }
static inline unsigned smaller(unsigned a, unsigned b) { return a < b ? a : b; }

/* One zlib stream per chunk. Equal sizes denote uncompressed bytes. */
zoib_result encode_chunk(const uint8_t *data, unsigned size, uint8_t *out, unsigned *length);
#endif
