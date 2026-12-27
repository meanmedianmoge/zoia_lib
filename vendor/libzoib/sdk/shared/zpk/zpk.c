/* ZPK discovery: validate the fixed header and declared contract. */

#include "metadata.h"

ZOIB_ASSERT(~0u == 0xffffffffu, wire_extent_u32);
ZOIB_ASSERT(ZPK_INTERFACE_SIZE == ZPK_NAME_SIZE + 4, interface_words);
ZOIB_ASSERT(ZPK_RECORD == 3 * 4, record_words);


int zpk_valid_name(const char p[ZPK_NAME_SIZE])
{
    unsigned i = 0;

    for (; i < ZPK_NAME_SIZE && p[i]; ++i) {
        char c = p[i];

        if (!(('A' <= c && c <= 'Z') || ('0' <= c && c <= '9') || c == '_' || c == '-')) {
            return 0;
        }
    }

    if (!i) {
        return 0;
    }

    for (; i < ZPK_NAME_SIZE; ++i) {
        if (p[i]) {
            return 0;
        }
    }

    return 1;
}

int zpk_valid_kind(const char kind[8])
{
    const uint8_t *p = (const uint8_t *)kind;

    if (!p[0]) {
        return 0;
    }

    for (unsigned i = 0; i < 8; ++i) {
        unsigned c = p[i];
        if (c && (c < 32 || c > 126 || (i && !p[i - 1]))) {
            return 0;
        }
    }

    return 1;
}

static int name_cmp(const char *a, const char *b)
{
    for (unsigned i = 0; i < ZPK_NAME_SIZE; ++i) {
        if (a[i] != b[i]) {
            return a[i] - b[i];
        }
    }

    return 0;
}


/* Package metadata */

static int valid_contract(const uint8_t *h, const uint8_t *end)
{
    const uint8_t *ids = h + ZPK_CONTRACT_HEADER;

    if (!zpk_valid_kind((const char *)h + ZPK_HEADER)) {
        return 0;
    }

    for (const uint8_t *id = ids; id < end; id += ZPK_INTERFACE_SIZE) {
        if (!zpk_valid_name((const char *)id) || !zpk_u16(id + 8) || !zpk_u16(id + 10)) {
            return 0;
        }

        for (const uint8_t *p = ids; p < id; p += ZPK_INTERFACE_SIZE) {
            if (!name_cmp((const char *)p, (const char *)id)) {
                return 0;
            }
        }
    }

    return 1;
}

/* total is zero only when the actual file length is not yet known. */
static zoib_result parse_geometry(const uint8_t *h, unsigned available, unsigned total,
                                  const uint8_t build_id[16], struct zpk_geometry *out)
{
    if (!h || !build_id || available < ZPK_HEADER ||
        (uintptr_t)h > (uintptr_t)-1 - available || zpk_word(h) != ZPK_MAGIC ||
        zpk_word(h + 4) != ZPK_VERSION) {
        return ZOIB_EBADMSG;
    }

    unsigned size = zpk_word(h + 8);
    if (available > size || (total && total != size)) {
        return ZOIB_EBADMSG;
    }

    for (unsigned i = 0; i < 16; ++i) {
        if (h[16 + i] != build_id[i]) {
            return ZOIB_ERESIDENT;
        }
    }

    unsigned image_size = zpk_word(h + 12);
    unsigned nblock = zpk_word(h + 36);
    unsigned nfix = zpk_word(h + 40);
    unsigned nhook = zpk_word(h + 44);
    unsigned ninterface = zpk_u16(h + 60) + zpk_u16(h + 62);

    if (!image_size || !nblock || nblock > 2 ||
        zpk_word(h + 56) != ZPK_INTERFACES_ABI || !zpk_valid_name((const char *)h + ZPK_NAME_OFFSET)) {
        return ZOIB_EBADMSG;
    }

    /* The sum of two u16 counts times the wire stride fits in unsigned.
     * Bound the resulting span by the file before subtracting it. */
    unsigned records = zpk_records_offset(ninterface);
    if (records > size) {
        return ZOIB_EBADMSG;
    }

    unsigned left = size - records;
    unsigned blocks = ZPK_RECORD * nblock; /* nblock is already <= 2 */
    if (blocks > left) {
        return ZOIB_EBADMSG;
    }
    left -= blocks;

    /* Each fixup uses three words. Bound two words per fixup before
     * subtracting them, then bound the third from what remains. This avoids
     * a division helper on Blackfin. */
    unsigned words = left / 4;
    if (nfix > words / 2 || nfix > words - 2 * nfix) {
        return ZOIB_EBADMSG;
    }
    left -= ZPK_RECORD * nfix;
    if (nhook > left / ZPK_HOOK_SIZE) {
        return ZOIB_EBADMSG;
    }
    left -= ZPK_HOOK_SIZE * nhook;

    if (left > image_size) {
        return ZOIB_EBADMSG;
    }

    out->size = size;
    out->image_size = image_size;
    out->records_offset = records;
    out->body_offset = size - left;
    return ZOIB_OK;
}

zoib_result zpk_parse_geometry(const void *src, unsigned available,
                               const uint8_t build_id[16], struct zpk_geometry *out)
{
    if (!out) {
        return ZOIB_EBADMSG;
    }

    return parse_geometry(src, available, 0, build_id, out);
}

zoib_result zpk_check_metadata(const uint8_t *h, unsigned available, unsigned total,
                               const uint8_t build_id[16], struct zpk_geometry *g)
{
    if (available > total) {
        return ZOIB_EBADMSG;
    }

    zoib_result rc = parse_geometry(h, available, total, build_id, g);
    if (rc != ZOIB_OK) {
        return rc;
    }

    if (g->records_offset > available || !valid_contract(h, h + g->records_offset)) {
        return ZOIB_EBADMSG;
    }

    return ZOIB_OK;
}

zoib_result zpk_parse_metadata(const void *prefix, unsigned available, unsigned total,
                               const uint8_t build_id[16], struct zpk_metadata *metadata)
{
    const uint8_t *h = prefix;
    struct zpk_geometry g;
    zoib_result rc = zpk_check_metadata(h, available, total, build_id, &g);

    if (rc != ZOIB_OK) {
        return rc;
    }

    if (metadata) {
        metadata->size = g.size;
        metadata->image_size = g.image_size;
        metadata->checksum = zpk_word(h + ZPK_SUM_OFFSET);
        metadata->nblock = zpk_word(h + 36);
        metadata->nfix = zpk_word(h + 40);
        metadata->nhook = zpk_word(h + 44);

        for (unsigned i = 0; i < ZPK_NAME_SIZE; ++i) {
            metadata->name[i] = (char)h[ZPK_NAME_OFFSET + i];
        }

        zpk_read_contract(h, &metadata->contract);
    }

    return ZOIB_OK;
}
