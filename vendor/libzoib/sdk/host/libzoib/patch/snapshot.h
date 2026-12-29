#ifndef ZOIB_PATCH_SNAPSHOT_H
#define ZOIB_PATCH_SNAPSHOT_H
#include "internal.h"
#include "wire/patchmid.h"

/* Decoded payloads are borrowed until the next operation on this handle. */
zoib_result patch_snapshot(zoib_patch *, enum op, struct reply *);
/* A zero previous starts the catalogue; next is zero on the last page. */
zoib_result patch_type_page(zoib_patch *, uint32_t previous, struct reply *page, uint32_t *next);

/* The terminator must fit both the protocol field and the public value. */
static inline int label(struct reply *r, unsigned limit, zoib_string *out)
{
    const uint8_t *end = memchr(r->data, 0, smaller(limit, r->size));
    if (!end || (size_t)(end - r->data) >= sizeof out->text) {
        return 0;
    }
    unsigned n = end - r->data + 1;
    memcpy(out->text, r->data, n);
    r->data += n;
    r->size -= n;
    return 1;
}

static inline int valid_port(struct zoib_port p)
{
    /* Fixed Euroburo ports use keys 44..58 in addition to the base panel. */
    return p.jack < 128 && ((p.page < 64 && p.key < 40) || (p.page == 127 && p.key <= 58));
}
#endif
