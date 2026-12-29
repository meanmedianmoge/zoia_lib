/* Shared private wire helpers for the metadata reader and loader. */
#ifndef ZPK_METADATA_H
#define ZPK_METADATA_H

#include "zpk.h"

/* Internal check shared with the loader. Geometry is scratch and may be
 * updated even if the contract fails. */
zoib_result zpk_check_metadata(const uint8_t *h, unsigned available, unsigned total,
                               const uint8_t build_id[ZPK_BUILD_SIZE], struct zpk_geometry *g);

static inline uint32_t zpk_u16(const uint8_t *p)
{
    return p[0] | ((uint32_t)p[1] << 8);
}

static inline unsigned zpk_records_offset(unsigned declarations)
{
    return ZPK_CONTRACT_HEADER + declarations * ZPK_INTERFACE_SIZE;
}

#endif
