/* Read the 2.5.1 services directly. No package metadata or firmware changes. */
#include "internal.h"
#include "wire/monitor.h"
#include "wire/powf.h"
#include "wire/sram.h"
#include <ctype.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>

struct query {
    const char *filter;
    zoib_metric_fn visit;
    void *ctx;
};

static bool matches(const struct query *q, const char *key)
{
    if (!q->filter || !*q->filter) return true;
    for (; *key; ++key) {
        const unsigned char *f = (const unsigned char *)q->filter;
        const unsigned char *p = (const unsigned char *)key;
        while (*f && *p && tolower(*f) == tolower(*p)) ++f, ++p;
        if (!*f) return true;
    }
    return false;
}

static zoib_result emit(const struct query *q, const char *key, uint32_t raw,
                        const struct zoib_port *port, unsigned module)
{
    /* All keys are fixed literals shorter than a zoib_string. */
    const char *name = strchr(key, '.') + 1;
    struct zoib_metric m = { .type = ZOIB_METRIC_UINT32, .raw = raw };
    memcpy(m.package.text, key, name - key - 1);
    strcpy(m.name.text, name);
    if (port) {
        m.instance = 1;
        m.module = module;
        m.page = port->page;
        m.cell = port->key;
    }
    if (!strcmp(name, "state") || !strncmp(name, "index", 5))
        snprintf(m.value.text, sizeof m.value.text, "%" PRId32, (int32_t)raw);
    else
        snprintf(m.value.text, sizeof m.value.text, "%" PRIu32, raw);
    return q->visit(q->ctx, &m);
}

static zoib_result counters(zoib_session *s, const struct query *q, bool sram)
{
    static const char *const power[] = {
        "POWF.blocks", "POWF.hits", "POWF.misses", "POWF.overflow", "POWF.bypass"
    };
    static const char *const heaps[] = {
        "SRAM.applied", "SRAM.spilled",
        "SRAM.index0", "SRAM.usable0", "SRAM.live0", "SRAM.largest0", "SRAM.served0",
        "SRAM.index1", "SRAM.usable1", "SRAM.live1", "SRAM.largest1", "SRAM.served1"
    };
    _Static_assert(sizeof power / sizeof *power * 4 == ZPOWF_REPLY, "POWF layout");
    _Static_assert(ZSRAM_HEADER == 1 + 4 && ZSRAM_RANGE_BYTES == 1 + 4 * 4, "SRAM layout");
    const char *const *keys = sram ? heaps : power;
    unsigned count = sram ? sizeof heaps / sizeof *heaps : sizeof power / sizeof *power;
    unsigned first = 0;
    while (first < count && !matches(q, keys[first])) ++first;
    if (first == count) return ZOIB_OK;

    struct reply r;
    bool refused;
    zoib_result rc = request_stats(s, sram ? ZSRAM_SERVICE : ZPOWF_SERVICE,
                                   sram ? ZSRAM_STATS : ZPOWF_STATS, &r, &refused);
    if (rc) return refused && rc == ZOIB_ENOSERVICE ? ZOIB_OK : rc;
    if (r.size != (sram ? ZSRAM_HEADER + 2 * ZSRAM_RANGE_BYTES : ZPOWF_REPLY))
        return ZOIB_EBADMSG;

    const uint8_t *p = r.data;
    for (unsigned i = 0; i < count; ++i) {
        uint32_t value;
        /* SRAM starts with flags and spills, then each group of five
         * begins with a signed byte heap index. All other fields are u32. */
        if (sram && i == 0) value = *p++;
        else if (sram && i % 5 == 2) value = (uint32_t)(int8_t)*p++;
        else {
            value = get32(p);
            p += 4;
        }
        if (matches(q, keys[i])) {
            rc = emit(q, keys[i], value, NULL, 0);
            if (rc) return rc;
        }
    }
    return ZOIB_OK;
}

struct output {
    const char *key;
    unsigned module;
    struct zoib_port port;
};

struct scan {
    const struct query *query;
    uint32_t revision;
    size_t count;
    struct output *outputs;
};

/* Copy ports before issuing any more requests on the same session. */
static zoib_result find_outputs(void *ctx, const struct zoib_graph *g)
{
    struct scan *scan = ctx;
    if (!g->jack_count) return ZOIB_OK;
    scan->outputs = calloc(g->jack_count, sizeof *scan->outputs);
    if (!scan->outputs) return ZOIB_ENOMEM;
    scan->revision = g->revision;
    for (size_t i = 0; i < g->node_count; ++i) {
        const struct zoib_node *n = &g->nodes[i];
        bool room = n->code == (ZOIB_CUSTOM_TYPE | 9);
        if (!room && n->code != (ZOIB_CUSTOM_TYPE | 14)) continue;
        for (size_t j = 0; j < g->jack_count; ++j) {
            const struct zoib_jack *jack = &g->jacks[j];
            if (jack->input || jack->audio || jack->port.page != n->page ||
                jack->port.key != n->key) continue;
            const char *key;
            if (!strcmp(jack->name.text, "status")) key = room ? "CONV.state" : "NAM.state";
            else if (room && !strcmp(jack->name.text, "peak")) key = "CONV.peak";
            else continue;
            if (matches(scan->query, key))
                scan->outputs[scan->count++] = (struct output){ key, (unsigned)i, jack->port };
        }
    }
    return ZOIB_OK;
}

/* A locked patch can still report system counters. Check MONITOR before
 * asking PATCHMID to walk the graph for packages that may not be loaded. */
static zoib_result loaded(zoib_session *s, const char name[8], bool *present)
{
    struct reply r;
    zoib_result rc = request(s, ZMON_SERVICE, ZMON_PROTO, ZMON_FIND, name, 8, &r);
    if (rc) return rc;
    if (r.size && (r.size != ZMON_ACTIVE_BYTES || memcmp(r.data, name, 8)))
        return ZOIB_EBADMSG;
    *present = r.size != 0;
    return ZOIB_OK;
}

static zoib_result instances(zoib_session *s, zoib_patch *patch, const struct query *q)
{
    uint32_t features;
    zoib_result rc = patch_features_optional(patch, &features);
    if (rc || !(features & ZOIB_PATCH_CV)) return rc;
    static const char nam[8] = "NAM", conv[8] = "CONV";
    bool present = false;
    if (matches(q, "NAM.state")) rc = loaded(s, nam, &present);
    if (!rc && !present && (matches(q, "CONV.state") || matches(q, "CONV.peak")))
        rc = loaded(s, conv, &present);
    if (rc || !present) return rc;
    struct scan scan = { .query = q };
    rc = zoib_patch_graph(patch, find_outputs, &scan);
    for (size_t i = 0; !rc && i < scan.count; ++i) {
        const struct output *out = &scan.outputs[i];
        struct zoib_cv cv;
        rc = zoib_patch_cv(patch, &out->port, scan.revision, &cv);
        if (rc) break;
        int32_t v = cv.signal;
        if (cv.input) { rc = ZOIB_EBADMSG; break; }
        /* Undo the Q31 scaling in conv.c and nam.c. Full-scale peak is
         * the lower bound for a saturated reading. */
        if (!strcmp(out->key, "CONV.peak")) {
            if (v < 0) { rc = ZOIB_EBADMSG; break; }
            v = v == INT32_MAX ? 524288 : v >> 12;
        } else {
            v = v == INT32_MAX ? 2 : v == 0x40000000 ? 1 : v / 0x04000000;
        }
        rc = emit(q, out->key, (uint32_t)v, &out->port, out->module);
    }
    free(scan.outputs);
    return rc;
}

zoib_result zoib_metrics(zoib_session *s, const char *filter, zoib_metric_fn visit, void *ctx)
{
    if (!s || !visit) return ZOIB_EINVAL;
    struct query q = { filter, visit, ctx };
    zoib_result rc = counters(s, &q, false);
    if (!rc) rc = counters(s, &q, true);
    if (rc || !(matches(&q, "NAM.state") || matches(&q, "CONV.state") || matches(&q, "CONV.peak")))
        return rc;
    zoib_patch *patch;
    rc = zoib_patch_create(s, &patch);
    if (rc) return rc;
    rc = instances(s, patch, &q);
    zoib_patch_destroy(patch);
    return rc;
}
