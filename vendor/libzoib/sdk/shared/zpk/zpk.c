/* ZPK discovery: validate the fixed header and declared contract. */

#include "metadata.h"

ZOIB_ASSERT(~0u == 0xffffffffu, wire_extent_u32);
ZOIB_ASSERT(ZPK_INTERFACE_SIZE == ZPK_NAME_SIZE + 4, interface_words);
ZOIB_ASSERT(ZPK_RECORD == 3 * 4, record_words);


int zpk_valid_name(const struct zpk_name *name)
{
    const char *p = name->text;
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

int zpk_valid_kind(const struct zpk_kind *kind)
{
    const uint8_t *p = (const uint8_t *)kind->text;

    if (!p[0]) {
        return 0;
    }

    for (unsigned i = 0; i < ZPK_KIND_SIZE; ++i) {
        unsigned c = p[i];
        if (c && (c < 32 || c > 126 || (i && !p[i - 1]))) {
            return 0;
        }
    }

    return 1;
}

/* Keep the byte comparator local to metadata validation. Using the inline
 * equality helper here changes the Blackfin code in the pinned boot image. */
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

static int valid_contract(const uint8_t *h, const uint8_t *end, unsigned image_size)
{
    unsigned metrics = zpk_word(h + ZPK_METRICS_OFFSET);
    unsigned count = zpk_word(h + ZPK_NMETRIC_OFFSET);
    if (count ? (metrics & 3) || metrics > image_size || count > (image_size - metrics) / ZPK_METRIC
              : metrics != 0) {
        return 0;
    }
    const uint8_t *ids = h + ZPK_CONTRACT_HEADER;

    if (!zpk_valid_kind(zpk_kind_at(h + ZPK_KIND_OFFSET))) {
        return 0;
    }

    for (const uint8_t *id = ids; id < end; id += ZPK_INTERFACE_SIZE) {
        if (!zpk_valid_name(zpk_name_at(id)) || !zpk_u16(id + ZPK_NAME_SIZE) ||
            !zpk_u16(id + ZPK_NAME_SIZE + 2)) {
            return 0;
        }

        for (const uint8_t *p = ids; p < id; p += ZPK_INTERFACE_SIZE) {
            if (!name_cmp(zpk_name_at(p)->text, zpk_name_at(id)->text)) {
                return 0;
            }
        }
    }

    return 1;
}

/* total is zero only when the actual file length is not yet known. */
static zoib_result parse_geometry(const uint8_t *h, unsigned available, unsigned total,
                                  const uint8_t build_id[ZPK_BUILD_SIZE], struct zpk_geometry *out)
{
    if (!h || !build_id || available < ZPK_HEADER ||
        (uintptr_t)h > (uintptr_t)-1 - available || zpk_word(h + ZPK_MAGIC_OFFSET) != ZPK_MAGIC ||
        zpk_word(h + ZPK_VERSION_OFFSET) != ZPK_VERSION) {
        return ZOIB_EBADMSG;
    }

    unsigned size = zpk_word(h + ZPK_SIZE_OFFSET);
    if (available > size || (total && total != size)) {
        return ZOIB_EBADMSG;
    }

    for (unsigned i = 0; i < ZPK_BUILD_SIZE; ++i) {
        if (h[ZPK_BUILD_OFFSET + i] != build_id[i]) {
            return ZOIB_ERESIDENT;
        }
    }

    unsigned image_size = zpk_word(h + ZPK_IMAGE_SIZE_OFFSET);
    unsigned nblock = zpk_word(h + ZPK_NBLOCK_OFFSET);
    unsigned nfix = zpk_word(h + ZPK_NFIX_OFFSET);
    unsigned nhook = zpk_word(h + ZPK_NHOOK_OFFSET);
    unsigned ninterface = zpk_u16(h + ZPK_PROVIDES_OFFSET) + zpk_u16(h + ZPK_REQUIRES_OFFSET);

    if (!image_size || !nblock || nblock > 2 || zpk_word(h + ZPK_ABI_OFFSET) != ZPK_INTERFACES_ABI ||
        !zpk_valid_name(zpk_name_at(h + ZPK_NAME_OFFSET))) {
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
                               const uint8_t build_id[ZPK_BUILD_SIZE], struct zpk_geometry *out)
{
    if (!out) {
        return ZOIB_EBADMSG;
    }

    return parse_geometry(src, available, 0, build_id, out);
}

zoib_result zpk_check_metadata(const uint8_t *h, unsigned available, unsigned total,
                               const uint8_t build_id[ZPK_BUILD_SIZE], struct zpk_geometry *g)
{
    if (available > total) {
        return ZOIB_EBADMSG;
    }

    zoib_result rc = parse_geometry(h, available, total, build_id, g);
    if (rc != ZOIB_OK) {
        return rc;
    }

    if (g->records_offset > available || !valid_contract(h, h + g->records_offset, g->image_size)) {
        return ZOIB_EBADMSG;
    }

    return ZOIB_OK;
}

zoib_result zpk_parse_metadata(const void *prefix, unsigned available, unsigned total,
                               const uint8_t build_id[ZPK_BUILD_SIZE], struct zpk_metadata *metadata)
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
        metadata->nblock = zpk_word(h + ZPK_NBLOCK_OFFSET);
        metadata->nfix = zpk_word(h + ZPK_NFIX_OFFSET);
        metadata->nhook = zpk_word(h + ZPK_NHOOK_OFFSET);

        for (unsigned i = 0; i < ZPK_NAME_SIZE; ++i) {
            metadata->name.text[i] = (char)h[ZPK_NAME_OFFSET + i];
        }

        zpk_read_contract(h, &metadata->contract);
    }

    return ZOIB_OK;
}
