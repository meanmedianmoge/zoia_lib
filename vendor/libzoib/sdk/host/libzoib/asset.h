#ifndef ZOIB_ASSET_H
#define ZOIB_ASSET_H
#include "zoib.h"
#include <stdarg.h>

/* One compiler behind zoib_compile. On success the plug writes its summary
 * line first, then warnings. On failure it writes only errors. The log calls
 * back into asset.c, so a plug links without it (test/ir.c). */
enum asset_line { ASSET_SUMMARY, ASSET_WARNING, ASSET_ERROR };
struct asset_log {
    void (*line)(struct asset_log *, enum asset_line, const char *format, va_list);
};
#if defined __GNUC__
__attribute__((format(printf, 3, 4)))
#endif
static inline void asset_line(struct asset_log *log, enum asset_line kind, const char *format, ...)
{
    va_list args;
    va_start(args, format);
    log->line(log, kind, format, args);
    va_end(args);
}

/* values: one per option of the kind, in table order, defaults filled in.
 * out holds output_limit bytes; set *size on success. */
struct asset_compiler {
    struct zoib_asset_kind kind;
    size_t output_limit;
    zoib_result (*compile)(const struct zoib_blob *src, const double *values,
                           void *out, size_t *size, struct asset_log *log);
};
extern const struct asset_compiler ir_compiler, nam_compiler;
#endif
