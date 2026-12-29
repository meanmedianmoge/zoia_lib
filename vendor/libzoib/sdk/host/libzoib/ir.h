#ifndef ZOIB_IR_H
#define ZOIB_IR_H
#include "zoib.h"

/* Cook one complete WAV file into a ZIR1 file. zoib.h documents the rules.
 * ZOIB_ELIMIT: input over IR_WAV_LIMIT or capacity under the result size;
 * IR_FILE_LIMIT is always enough. */
#define IR_WAV_LIMIT (64u * 1024 * 1024)
#define IR_FILE_LIMIT (16u + 4u * 48000 * 8)
struct ir_info {
    uint32_t rate, channels, frames; /* source */
    uint32_t length, knee;           /* 48 kHz frames; knee 0: no floor */
    int cut;                         /* 1: the result ends at knee */
    double floor, gain;
};
zoib_result ir_cook(const struct zoib_blob *wav, void *out, size_t capacity,
                    size_t *size, struct ir_info *info);
#endif
