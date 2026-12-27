/* ZPK v3: trusted relocatable packages for the 5.41 SD boot variant. */
#ifndef ZPK_H
#define ZPK_H

#include "zint.h"
#include "zoib_result.h"

#define ZPK_MAGIC       0x024b505a      /* 'ZPK', 0x02 */
#define ZPK_VERSION     3
#define ZPK_INTERFACES_ABI 3
#define ZPK_HOOK_SIZE   16
#define ZPK_NO_TRAMP    0xffffffff
#define ZPK_CONTRACT_HEADER 80
#define ZPK_INTERFACE_SIZE 12
#define ZPK_HEADER      64
#define ZPK_SUM_OFFSET  32
#define ZPK_NAME_OFFSET 48
#define ZPK_NAME_SIZE   8
#define ZPK_RECORD      12
#define ZPK_ALIGN       32
#define ZPK_TEXT        1
#define ZPK_DATA        2
#define ZPK_ABS32       1
#define ZPK_LUIMM16     2
#define ZPK_HUIMM16     3

/* Provided tables first, then imports, each in linked address order.
 * Names and versions identify the C ABI. slots bounds the function table. */
struct zpk_interface {
    char name[ZPK_NAME_SIZE];
    uint16_t version, slots;
};
struct zpk_contract {
    char kind[8];                  /* descriptive only */
    uint32_t init;                 /* TEXT offset, ~0u if absent */
    uint32_t retire;               /* TEXT offset, ~0u if absent */
    const uint8_t *interfaces;      /* borrowed wire declarations, even when empty */
    uint16_t provides, requires;
};

/* Validated metadata, returned only on success. Names are exactly eight bytes
 * (zero padded if shorter). contract.interfaces borrows the original prefix,
 * which must remain unchanged while in use. The checksum is the declared
 * value, not verified until zpk_load has the full package. */
struct zpk_metadata {
    unsigned size, image_size, checksum, nblock, nfix, nhook;
    char name[ZPK_NAME_SIZE];
    struct zpk_contract contract;
};

/* Canonical ZPK name: 1..8 uppercase ASCII letters, digits, '_' or '-',
 * zero padded to eight bytes. The caller supplies all eight readable bytes. */
int zpk_valid_name(const char name[ZPK_NAME_SIZE]);

/* A kind is 1..8 printable ASCII bytes, zero padded to eight bytes. */
int zpk_valid_kind(const char kind[8]);

/* Declared u32 file and image sizes and offsets from the start of the file.
 * These extents describe the wire layout, not whether the image fits in RAM. */
struct zpk_geometry {
    unsigned size, image_size, records_offset, body_offset;
};

/* Read only the fixed header. available must be between ZPK_HEADER and
 * the declared file size, inclusive. All arguments are required; out is
 * written only on success. The contract, records and body are not checked. */
zoib_result zpk_parse_geometry(const void *src, unsigned available,
                               const uint8_t build_id[16], struct zpk_geometry *out);

/* Read only the header and declared contract. available may include more
 * bytes up to total, the actual file length, not a header value. metadata
 * may be NULL; otherwise it must be disjoint from the inputs. */
zoib_result zpk_parse_metadata(const void *prefix, unsigned available, unsigned total,
                               const uint8_t build_id[16], struct zpk_metadata *metadata);

static inline uint32_t zpk_word(const uint8_t *p)
{
    return p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

/* Trusted readers: file starts at the validated header and includes the
 * declared interfaces. index must be within those declarations. No overlap. */
static inline void zpk_interface_at(const uint8_t *interfaces, unsigned index, struct zpk_interface *out)
{
    const uint8_t *id = interfaces + index * ZPK_INTERFACE_SIZE;
    for (unsigned i = 0; i < ZPK_NAME_SIZE; ++i) {
        out->name[i] = (char)id[i];
    }
    uint32_t abi = zpk_word(id + ZPK_NAME_SIZE);
    out->version = (uint16_t)abi;
    out->slots = (uint16_t)(abi >> 16);
}

static inline void zpk_read_contract(const uint8_t *file, struct zpk_contract *out)
{
    for (unsigned i = 0; i < sizeof out->kind; ++i) {
        out->kind[i] = (char)file[ZPK_HEADER + i];
    }
    out->init = zpk_word(file + 72);
    out->retire = zpk_word(file + 76);
    out->interfaces = file + ZPK_CONTRACT_HEADER;
    uint32_t counts = zpk_word(file + 60);
    out->provides = (uint16_t)counts;
    out->requires = (uint16_t)(counts >> 16);
}

#endif
