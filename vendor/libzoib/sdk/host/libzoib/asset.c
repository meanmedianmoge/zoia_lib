/* One compile entry for SD assets. Local and pure: no session, no I/O. */
#include "asset.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static const struct asset_compiler *const compilers[] = {
    [ZOIB_ASSET_IR] = &ir_compiler,
    [ZOIB_ASSET_NAM] = &nam_compiler,
};

static const struct asset_compiler *find(enum zoib_asset asset)
{
    return (unsigned)asset < sizeof compilers / sizeof *compilers ? compilers[asset] : NULL;
}

const struct zoib_asset_kind *zoib_asset_kind(enum zoib_asset asset)
{
    const struct asset_compiler *c = find(asset);
    return c ? &c->kind : NULL;
}

/* Lines joined by newlines. Out of memory sets failed and drops the rest. */
struct builder {
    struct asset_log log;
    char *text;
    size_t length, capacity;
    unsigned warnings, errors;
    int failed;
};

static void line(struct asset_log *log, enum asset_line kind, const char *format, va_list args)
{
    struct builder *b = (struct builder *)log;
    va_list copy;
    va_copy(copy, args);
    int n = vsnprintf(NULL, 0, format, copy);
    va_end(copy);
    if (b->failed || n < 0) {
        b->failed = 1;
        return;
    }
    size_t need = b->length + (b->length > 0) + (size_t)n + 1;
    if (need > b->capacity) {
        size_t capacity = need > 2 * b->capacity ? need : 2 * b->capacity;
        char *text = realloc(b->text, capacity);
        if (!text) {
            b->failed = 1;
            return;
        }
        b->text = text;
        b->capacity = capacity;
    }
    if (b->length > 0) b->text[b->length++] = '\n';
    vsnprintf(b->text + b->length, (size_t)n + 1, format, args);
    b->length += (size_t)n;
    b->warnings += kind == ASSET_WARNING;
    b->errors += kind == ASSET_ERROR;
}

/* Fill values from the settings and the fallbacks. */
static zoib_result settle(const struct zoib_asset_option *options, const struct zoib_setting *settings,
                          unsigned count, double *values, struct asset_log *log)
{
    unsigned n = 0;
    for (; options[n].name; ++n) values[n] = options[n].fallback;
    for (unsigned i = 0; i < count; ++i) {
        const char *name = settings[i].name;
        double v = settings[i].value;
        unsigned k = 0;
        while (k < n && !(name && !strcmp(name, options[k].name))) ++k;
        if (k == n) {
            asset_line(log, ASSET_ERROR, "unknown option %s", name ? name : "(null)");
            return ZOIB_EINVAL;
        }
        if (!(v >= options[k].lo && v <= options[k].hi)) {
            asset_line(log, ASSET_ERROR, "option %s: %g outside %g..%g", name, v, options[k].lo,
                       options[k].hi);
            return ZOIB_EINVAL;
        }
        values[k] = v;
    }
    return ZOIB_OK;
}

static zoib_result run(const struct asset_compiler *c, const struct zoib_blob *src,
                       const struct zoib_setting *settings, unsigned count, struct builder *b,
                       uint8_t **out, size_t *size)
{
    if (!src || (!src->bytes && src->size) || (!settings && count)) return ZOIB_EINVAL;
    if (src->size > c->kind.input_limit) return ZOIB_ELIMIT;
    unsigned n = 0;
    while (c->kind.options[n].name) ++n;
    double *values = malloc((n ? n : 1) * sizeof *values);
    if (!values) return ZOIB_ENOMEM;
    zoib_result rc = settle(c->kind.options, settings, count, values, &b->log);
    if (rc == ZOIB_OK) {
        *out = malloc(c->output_limit);
        rc = *out ? c->compile(src, values, *out, size, &b->log) : ZOIB_ENOMEM;
    }
    free(values);
    return rc;
}

struct zoib_compiled *zoib_compile(enum zoib_asset asset, const struct zoib_blob *src,
                                   const struct zoib_setting *settings, unsigned count)
{
    struct zoib_compiled *r = calloc(1, sizeof *r);
    struct builder b = { .log = { line } };
    if (!r) return NULL;
    const struct asset_compiler *c = find(asset);
    uint8_t *out = NULL;
    size_t size = 0;
    r->status = c ? run(c, src, settings, count, &b, &out, &size) : ZOIB_EINVAL;
    if (!b.failed && !b.text) b.text = calloc(1, 1);
    if (b.failed || !b.text) {
        free(out);
        free(b.text);
        free(r);
        return NULL;
    }
    if (r->status == ZOIB_OK) {
        uint8_t *fit = realloc(out, size ? size : 1);
        r->output = (struct zoib_blob){ fit ? fit : out, size };
    } else {
        free(out);
    }
    r->log = b.text;
    r->warnings = b.warnings;
    r->errors = b.errors;
    return r;
}

void zoib_compiled_free(struct zoib_compiled *r)
{
    if (!r) return;
    free((void *)r->output.bytes);
    free((void *)r->log);
    free(r);
}
