/* Decode PATCHMID snapshots. All strings are copied into result records.
 * Validate the entire snapshot before exposing anything to a visitor. */
#include "snapshot.h"
#include "zmod_variant.h"
#include <stdlib.h>

enum {
    TYPE_CODES = 2 * ZOIB_CUSTOM_TYPE,
    LABEL_BYTES = 32,
    TYPE_OPTIONS = 8,
    NAMED_CHOICES = 16,
    TYPE_RECORD_BYTES = ZPM_TYPE_SIZE + LABEL_BYTES +
                        TYPE_OPTIONS * (2 + LABEL_BYTES * (1 + NAMED_CHOICES)),
    CATALOG_BYTES = TYPE_CODES * TYPE_RECORD_BYTES
};

static int valid_type_code(unsigned code)
{
    return code < TYPE_CODES && code != ZMOD_VENDOR_ID;
}

static const uint8_t *take(struct reply *r, unsigned n)
{
    if (r->size < n) {
        return NULL;
    }
    const uint8_t *p = r->data;
    r->data += n;
    r->size -= n;
    return p;
}

/* Check each page independently, sharing the seen bitmap across pages. */
static zoib_result catalog(struct reply r, uint8_t seen[TYPE_CODES / 8],
                           zoib_type_fn visit, void *ctx)
{
    while (r.size) {
        const uint8_t *p = take(&r, ZPM_TYPE_SIZE);
        if (!p) {
            return ZOIB_EBADMSG;
        }
        unsigned code = get16(p), bit = 1u << (code % 8);
        if (!valid_type_code(code) || (seen[code / 8] & bit) || p[2] > TYPE_OPTIONS) {
            return ZOIB_EBADMSG;
        }
        struct zoib_type type = { .code = code, .count = p[2] };
        if (!label(&r, LABEL_BYTES, &type.name)) {
            return ZOIB_EBADMSG;
        }
        for (unsigned i = 0; i < type.count; ++i) {
            struct zoib_option *o = type.options + i;
            p = take(&r, 2);
            if (!p) {
                return ZOIB_EBADMSG;
            }
            o->count = get16(p);
            o->named = code >= ZOIB_CUSTOM_TYPE;
            if (!label(&r, LABEL_BYTES, &o->name) || o->count > (o->named ? NAMED_CHOICES : 256u)) {
                return ZOIB_EBADMSG;
            }
            if (o->named) {
                for (unsigned j = 0; j < o->count; ++j) {
                    if (!label(&r, LABEL_BYTES, &o->choices[j])) {
                        return ZOIB_EBADMSG;
                    }
                }
            }
        }
        seen[code / 8] |= bit;
        if (visit) {
            zoib_result rc = visit(ctx, &type);
            if (rc) {
                return rc;
            }
        }
    }
    return ZOIB_OK;
}

zoib_result zoib_patch_types(zoib_patch *patch, zoib_type_fn visit, void *ctx)
{
    if (!patch || !visit) {
        return ZOIB_EINVAL;
    }
    uint8_t *data = NULL;
    unsigned used = 0, capacity = 0;
    uint8_t seen[TYPE_CODES / 8] = {0};
    uint32_t previous = 0;
    zoib_result rc;
    do {
        struct reply page;
        uint32_t next;
        rc = patch_type_page(patch, previous, &page, &next);
        if (rc) {
            goto done;
        }
        if ((!page.size && (previous || next)) || page.size > CATALOG_BYTES - used) {
            rc = ZOIB_EBADMSG;
            goto done;
        }
        rc = catalog(page, seen, NULL, NULL);
        if (rc) {
            goto done;
        }
        unsigned total = used + page.size;
        if (total > capacity) {
            unsigned growth = smaller(2 * capacity, CATALOG_BYTES);
            capacity = growth > total ? growth : total;
            uint8_t *grown = realloc(data, capacity);
            if (!grown) {
                rc = ZOIB_ENOMEM;
                goto done;
            }
            data = grown;
        }
        if (page.size) {
            memcpy(data + used, page.data, page.size);
            used = total;
        }
        previous = next;
    } while (previous);

    /* Pages are borrowed until the next request. Only the complete validated
     * catalogue, held as encoded bytes, can now reach a visitor. */
    memset(seen, 0, sizeof seen);
    rc = catalog((struct reply){data, used}, seen, visit, ctx);
done:
    free(data);
    return rc;
}

static const struct zoib_jack *find_jack(const struct zoib_graph *g, struct zoib_port port)
{
    for (size_t i = 0; i < g->jack_count; ++i) {
        if (!memcmp(&g->jacks[i].port, &port, sizeof port)) {
            return g->jacks + i;
        }
    }
    return NULL;
}

/* Stock can retain a saved audio cable to jack 0 when ZBASE substitutes
 * its single CV input for a missing function. PATCHMID v3 has no missing
 * flag. The jack label is fixed by the proxy; the node can be renamed. */
static int missing_input(const struct zoib_graph *g, const struct zoib_jack *j)
{
    if (j->audio || j->port.jack || strcmp(j->name.text, ZMOD_UNKNOWN_NAME)) {
        return 0;
    }
    for (size_t i = 0; i < g->jack_count; ++i) {
        const struct zoib_jack *other = g->jacks + i;
        if (other != j && other->port.page == j->port.page && other->port.key == j->port.key) {
            return 0;
        }
    }
    for (size_t i = 0; i < g->node_count; ++i) {
        const struct zoib_node *m = g->nodes + i;
        if (m->page == j->port.page && m->key == j->port.key) {
            return m->code >= ZOIB_CUSTOM_TYPE;
        }
    }
    return 0;
}

static int valid_node(unsigned code, uint8_t page, uint8_t key)
{
    /* Euroburo fixed panel addresses, in the same order as PATCH. */
    static const uint8_t panel[] = {
        97, 98, 88, 89, 90, 91, 99, 100, 101, 87, 93, 94, 95, 96, 92
    };
    if (page == 127 && key >= 44) {
        unsigned index = key - 44;
        return index < sizeof panel && panel[index] == code;
    }
    return valid_port((struct zoib_port){page, key, 0});
}

static zoib_result topology(struct reply r, struct zoib_graph *g, struct zoib_node *nodes,
                            struct zoib_jack *jacks, struct zoib_wire *wires)
{
    const uint8_t *p = take(&r, 4);
    if (!p || !get32(p)) {
        return ZOIB_EBADMSG;
    }
    g->revision = get32(p);
    g->nodes = nodes;
    g->jacks = jacks;
    g->wires = wires;
    const struct zoib_node *current = NULL;
    while (r.size) {
        uint8_t tag = *take(&r, 1);
        if (tag == ZPM_NODE && !g->wire_count) {
            p = take(&r, ZPM_NODE_SIZE - 1);
            if (!p || !get32(p) || p[8] > 15) {
                return ZOIB_EBADMSG;
            }
            unsigned code = get16(p + 4);
            if (!valid_type_code(code) || !valid_node(code, p[6], p[7])) {
                return ZOIB_EBADMSG;
            }
            struct zoib_node node = { .id = get32(p), .code = code, .page = p[6], .key = p[7],
                                      .color = p[8] };
            if (!label(&r, LABEL_BYTES, &node.name)) {
                return ZOIB_EBADMSG;
            }
            memcpy(node.options, p + 9, sizeof node.options);
            for (size_t i = 0; i < g->node_count; ++i) {
                if (nodes[i].id == node.id || (nodes[i].page == node.page && nodes[i].key == node.key)) {
                    return ZOIB_EBADMSG;
                }
            }
            current = nodes + g->node_count;
            nodes[g->node_count++] = node;
        } else if (tag == ZPM_JACK && current && !g->wire_count) {
            p = take(&r, 3);
            if (!p || p[0] >= 128 || p[1] > 1 || p[2] > 1) {
                return ZOIB_EBADMSG;
            }
            struct zoib_jack jack = { .input = p[1], .audio = p[2],
                                      .port = { current->page, current->key, p[0] } };
            if (!label(&r, LABEL_BYTES, &jack.name) || find_jack(g, jack.port)) {
                return ZOIB_EBADMSG;
            }
            jacks[g->jack_count++] = jack;
        } else if (tag == ZPM_WIRE) {
            p = take(&r, 8);
            if (!p) {
                return ZOIB_EBADMSG;
            }
            struct zoib_wire wire = { .source = { p[0], p[1], p[2] }, .target = { p[3], p[4], p[5] },
                                      .strength = get16(p + 6) };
            const struct zoib_jack *a = find_jack(g, wire.source), *b = find_jack(g, wire.target);
            if (!a || !b || a->input || !b->input || wire.strength > 11200 ||
                (a->audio != b->audio && !missing_input(g, b))) {
                return ZOIB_EBADMSG;
            }
            for (size_t i = 0; i < g->wire_count; ++i) {
                if (!memcmp(&wires[i].source, &wire.source, 3) && !memcmp(&wires[i].target, &wire.target, 3)) {
                    return ZOIB_EBADMSG;
                }
            }
            wires[g->wire_count++] = wire;
        } else {
            return ZOIB_EBADMSG;
        }
    }
    return ZOIB_OK;
}

zoib_result zoib_patch_graph(zoib_patch *patch, zoib_graph_fn visit, void *ctx)
{
    if (!patch || !visit) {
        return ZOIB_EINVAL;
    }
    struct reply r;
    zoib_result rc = patch_snapshot(patch, GRAPH, &r);
    if (rc) {
        return rc;
    }
    /* Minimum encoded sizes, including tags and string terminators. */
    struct zoib_node *nodes = malloc((r.size / (ZPM_NODE_SIZE + 1) + 1) * sizeof *nodes);
    struct zoib_jack *jacks = malloc((r.size / 5 + 1) * sizeof *jacks);
    struct zoib_wire *wires = malloc((r.size / 9 + 1) * sizeof *wires);
    struct zoib_graph g = {0};
    rc = nodes && jacks && wires ? topology(r, &g, nodes, jacks, wires) : ZOIB_ENOMEM;
    if (!rc) {
        rc = visit(ctx, &g);
    }
    free(wires);
    free(jacks);
    free(nodes);
    return rc;
}
