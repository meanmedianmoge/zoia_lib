#ifndef ZOIB_NAM_H
#define ZOIB_NAM_H
#include "zoib.h"

/* Compile one complete .nam file into a ZNA1 file. zoib.h documents the
 * rules. ZOIB_EINVAL for peak_db outside -18..0 dBFS.
 * The result is always NAM_FILE_SIZE bytes. ZOIB_ELIMIT: input over
 * NAM_INPUT_LIMIT, capacity under NAM_FILE_SIZE, or the model exceeds the
 * fixed-point range. Compile failures set detail; size and capacity
 * failures do not. */
#define NAM_INPUT_LIMIT (4u * 1024 * 1024)
#define NAM_FILE_SIZE 5844u
struct nam_info {
    double snr;          /* dB on the built-in probe tail */
    unsigned clips;      /* internal saturations on that tail */
    const char *detail;  /* static diagnostic on failure, else NULL */
};
zoib_result nam_compile(const struct zoib_blob *nam, double peak_db, void *out, size_t capacity,
                        size_t *size, struct nam_info *info);

enum { NAM_PARAMS = 1871 };
struct model;
/* Read the Lite weights of one bounded .nam file. On failure set a static
 * *detail: ZOIB_EBADMSG, ZOIB_ENOTSUP or ZOIB_ENOMEM. */
zoib_result nam_decode(const uint8_t *input, size_t size, const struct model *shape,
                       double weights[NAM_PARAMS], const char **detail);
#endif
