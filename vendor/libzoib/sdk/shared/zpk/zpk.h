/* ZPK v4: trusted relocatable packages for the 5.41 SD boot variant. */
#ifndef ZPK_H
#define ZPK_H

#include "zint.h"
#include "zoib_result.h"

#define ZPK_MAGIC       0x024b505a      /* 'ZPK', 0x02 */
#define ZPK_VERSION     4
#define ZPK_INTERFACES_ABI 3
#define ZPK_HOOK_SIZE   16
/* Hook: site, guard, handler offset (literal for WORD), discriminator.
 * Aligned TEXT offsets still denote ENTRY trampolines, NO_TRAMP a CALL.
 * New forms use impossible trampoline offsets: old loaders reject them. */
#define ZPK_NO_TRAMP    0xffffffff
#define ZPK_JUMP        0xfffffffe
#define ZPK_POINTER     0xfffffffd
#define ZPK_WORD32      0xfffffffc
#define ZPK_WORD16      0xfffffffb
#define ZPK_TRY16       0xfffffffa
#define ZPK_JUMP_IF     0x80000000  /* plus the commit predicate's TEXT offset */
#define ZPK_CONTRACT_HEADER 88
#define ZPK_INTERFACE_SIZE 12
#define ZPK_HEADER      64
#define ZPK_NAME_SIZE   8
#define ZPK_KIND_SIZE   8
#define ZPK_RECORD      12
#define ZPK_METRIC      16
#define ZPK_ALIGN       32
#define ZPK_TEXT        1
#define ZPK_DATA        2
#define ZPK_ABS32       1
#define ZPK_LUIMM16     2
#define ZPK_HUIMM16     3

/* Byte offsets of the header fields, then of the contract that follows
 * it. All fields are u32 except the build ID, name, kind and the two u16
 * declaration counts. */
#define ZPK_MAGIC_OFFSET        0
#define ZPK_VERSION_OFFSET      4
#define ZPK_SIZE_OFFSET         8
#define ZPK_IMAGE_SIZE_OFFSET   12
#define ZPK_BUILD_OFFSET        16
#define ZPK_BUILD_SIZE          16
#define ZPK_SUM_OFFSET          32
#define ZPK_NBLOCK_OFFSET       36
#define ZPK_NFIX_OFFSET         40
#define ZPK_NHOOK_OFFSET        44
#define ZPK_NAME_OFFSET         48
#define ZPK_ABI_OFFSET          56
#define ZPK_PROVIDES_OFFSET     60
#define ZPK_REQUIRES_OFFSET     62
#define ZPK_KIND_OFFSET         64
#define ZPK_INIT_OFFSET         72
#define ZPK_RETIRE_OFFSET       76
/* Image-relative offset of file-backed DATA records. Both zero if absent. */
#define ZPK_METRICS_OFFSET      80
#define ZPK_NMETRIC_OFFSET      84

/* Package names, interface names and package kinds are fixed-width fields,
 * zero padded, with no terminator when full ("SYNC_LFO"). Compare all bytes.
 * Both types have alignment 1, so a cast from file or wire bytes is exact. */
#ifdef __has_attribute
#if __has_attribute(nonstring)
#define ZPK_NONSTRING __attribute__((nonstring))
#endif
#endif
#ifndef ZPK_NONSTRING
#define ZPK_NONSTRING
#endif
struct __attribute__((may_alias)) zpk_name {
    char text[ZPK_NAME_SIZE] ZPK_NONSTRING;
};
struct __attribute__((may_alias)) zpk_kind {
    char text[ZPK_KIND_SIZE] ZPK_NONSTRING;
};
#undef ZPK_NONSTRING
ZOIB_ASSERT(sizeof(struct zpk_name) == ZPK_NAME_SIZE && __alignof__(struct zpk_name) == 1, zpk_name_layout);
ZOIB_ASSERT(sizeof(struct zpk_kind) == ZPK_KIND_SIZE && __alignof__(struct zpk_kind) == 1, zpk_kind_layout);

static inline int zpk_same_name(const struct zpk_name *a, const struct zpk_name *b)
{
    const char *left = a->text, *right = b->text;
    for (unsigned i = 0; i < ZPK_NAME_SIZE; ++i) {
        if (left[i] != right[i]) {
            return 0;
        }
    }

    return 1;
}

/* The name or kind at p, inside file or wire bytes. */
static inline const struct zpk_name *zpk_name_at(const uint8_t *p)
{
    return (const struct zpk_name *)p;
}

static inline const struct zpk_kind *zpk_kind_at(const uint8_t *p)
{
    return (const struct zpk_kind *)p;
}

/* Provided tables first, then imports, each in linked address order.
 * Names and versions identify the C ABI. slots bounds the function table. */
struct zpk_interface {
    struct zpk_name name;
    uint16_t version, slots;
};
ZOIB_ASSERT(sizeof(struct zpk_interface) == ZPK_INTERFACE_SIZE, zpk_interface_size);
struct zpk_contract {
    struct zpk_kind kind;          /* descriptive only */
    uint32_t init;                 /* TEXT offset, ~0u if absent */
    uint32_t retire;               /* TEXT offset, ~0u if absent */
    const uint8_t *interfaces;      /* borrowed wire declarations, even when empty */
    uint16_t provides, requires;
};

/* Validated metadata, returned only on success. contract.interfaces borrows
 * the original prefix, which must remain unchanged while in use. The checksum
 * is the declared value, not verified until zpk_load has the full package. */
struct zpk_metadata {
    unsigned size, image_size, checksum, nblock, nfix, nhook;
    struct zpk_name name;
    struct zpk_contract contract;
};

/* Canonical ZPK name: 1..8 uppercase ASCII letters, digits, '_' or '-',
 * zero padded to eight bytes. */
int zpk_valid_name(const struct zpk_name *name);

/* A kind is 1..8 printable ASCII bytes, zero padded to eight bytes. */
int zpk_valid_kind(const struct zpk_kind *kind);

/* Declared u32 file and image sizes and offsets from the start of the file.
 * These extents describe the wire layout, not whether the image fits in RAM. */
struct zpk_geometry {
    unsigned size, image_size, records_offset, body_offset;
};

/* Read only the fixed header. available must be between ZPK_HEADER and
 * the declared file size, inclusive. All arguments are required; out is
 * written only on success. The contract, records and body are not checked. */
zoib_result zpk_parse_geometry(const void *src, unsigned available,
                               const uint8_t build_id[ZPK_BUILD_SIZE], struct zpk_geometry *out);

/* Read only the header and declared contract. available may include more
 * bytes up to total, the actual file length, not a header value. metadata
 * may be NULL; otherwise it must be disjoint from the inputs. */
zoib_result zpk_parse_metadata(const void *prefix, unsigned available, unsigned total,
                               const uint8_t build_id[ZPK_BUILD_SIZE], struct zpk_metadata *metadata);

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
        out->name.text[i] = (char)id[i];
    }
    uint32_t abi = zpk_word(id + ZPK_NAME_SIZE);
    out->version = (uint16_t)abi;
    out->slots = (uint16_t)(abi >> 16);
}

static inline void zpk_read_contract(const uint8_t *file, struct zpk_contract *out)
{
    for (unsigned i = 0; i < ZPK_KIND_SIZE; ++i) {
        out->kind.text[i] = (char)file[ZPK_KIND_OFFSET + i];
    }
    out->init = zpk_word(file + ZPK_INIT_OFFSET);
    out->retire = zpk_word(file + ZPK_RETIRE_OFFSET);
    out->interfaces = file + ZPK_CONTRACT_HEADER;
    uint32_t counts = zpk_word(file + ZPK_PROVIDES_OFFSET); /* both u16 counts */
    out->provides = (uint16_t)counts;
    out->requires = (uint16_t)(counts >> 16);
}

#endif
