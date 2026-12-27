#include "internal.h"
#include <zlib.h>

zoib_result encode_chunk(const uint8_t *data, unsigned size, uint8_t *out, unsigned *length)
{
    uLongf n = size;
    int zr = compress(out, &n, data, size);
    if (zr != Z_OK && zr != Z_BUF_ERROR) {
        return zr == Z_MEM_ERROR ? ZOIB_ENOMEM : ZOIB_EIO;
    }
    if (zr == Z_BUF_ERROR || n >= size) {
        memcpy(out, data, size);
        n = size;
    }
    *length = n;
    return ZOIB_OK;
}
