/* Bounded reader for the A2-Lite subset of .nam JSON. Keep source spans,
 * not allocated strings or a second copy of the Full weight array. Structural
 * names are literal ASCII; skip escaped strings in arbitrary metadata. */
#include "nam.h"
#include "znam_model.h"
#include <ctype.h>
#include <float.h>
#include <math.h>
#include <stdlib.h>
#include <string.h>

enum { MAX_TOKENS = 100000, MAX_DEPTH = 48 };
struct token {
    const char *text;
    struct token *next; /* first sibling after this complete value */
    unsigned length, count;
};
struct reader { const char *p, *end; struct token *next, *limit; };

static char peek(struct reader *r) { return r->p == r->end ? 0 : *r->p; }
static int take(struct reader *r, char c)
{
    if (peek(r) != c) return 0;
    ++r->p;
    return 1;
}
static void space(struct reader *r)
{
    while (take(r, ' ') || take(r, '\n') || take(r, '\r') || take(r, '\t')) {}
}
static int digits(struct reader *r)
{
    const char *p = r->p;
    while (peek(r) >= '0' && peek(r) <= '9') ++r->p;
    return r->p != p;
}
static int string(struct reader *r)
{
    while (!take(r, '"')) {
        if ((unsigned char)peek(r) < 32) return 0;
        if (!take(r, '\\')) { ++r->p; continue; }
        if (take(r, 'u')) {
            for (int i = 0; i < 4; ++i) {
                if (!isxdigit((unsigned char)peek(r))) return 0;
                ++r->p;
            }
        } else {
            if (!peek(r) || !strchr("\"\\/bfnrt", peek(r))) return 0;
            ++r->p;
        }
    }
    return 1;
}
static int value(struct reader *r, int depth)
{
    if (depth > MAX_DEPTH || r->next == r->limit) return 0;
    space(r);
    struct token *t = r->next++;
    t->text = r->p;
    char c = peek(r);
    if (take(r, '{') || take(r, '[')) {
        char close = c == '{' ? '}' : ']';
        space(r);
        if (!take(r, close)) {
            do {
                space(r);
                if (c == '{') {
                    if (peek(r) != '"' || !value(r, depth+1)) return 0;
                    space(r);
                    if (!take(r, ':')) return 0;
                }
                if (!value(r, depth+1)) return 0;
                ++t->count;
                space(r);
            } while (take(r, ','));
            if (!take(r, close)) return 0;
        }
    } else if (take(r, '"')) {
        if (!string(r)) return 0;
    } else if (c == 'n' || c == 'f' || c == 't') {
        const char *word = c == 'n' ? "null" : c == 'f' ? "false" : "true";
        while (*word) if (!take(r, *word++)) return 0;
    } else {
        take(r, '-');
        if (!take(r, '0') && !digits(r)) return 0;
        if (take(r, '.') && !digits(r)) return 0;
        if (take(r, 'e') || take(r, 'E')) {
            if (!take(r, '-')) take(r, '+');
            if (!digits(r)) return 0;
        }
        if (r->p - t->text > 64) return 0;
    }
    t->length = r->p - t->text;
    t->next = r->next;
    return 1;
}

static int is(const struct token *t, const char *s)
{
    return t && t->length == strlen(s) && !memcmp(t->text, s, t->length);
}
static int named(const struct token *t, const char *key)
{
    return t && *t->text == '"' && t->length == strlen(key)+2 && !memcmp(t->text+1, key, t->length-2);
}
static const struct token *get(const struct token *t, const char *key)
{
    if (!t || *t->text != '{') return NULL;
    const struct token *found = NULL;
    for (const struct token *k = t+1; k < t->next; k = (k+1)->next) {
        if (named(k, key)) {
            if (found) return NULL;
            found = k+1;
        }
    }
    return found;
}
static const struct token *array(const struct token *t, unsigned n)
{
    return t && *t->text == '[' && t->count == n ? t+1 : NULL;
}
static double number(const struct token *t)
{
    if (!t || t->length > 64 || (*t->text != '-' && !isdigit((unsigned char)*t->text))) return NAN;
    char tmp[65];
    memcpy(tmp, t->text, t->length);
    tmp[t->length] = 0;
    char *end;
    double x = strtod(tmp, &end);
    return end == tmp+t->length && isfinite(x) ? x : NAN;
}
static const struct token *lite(const struct token *m)
{
    const struct token *layers = get(get(m, "config"), "layers");
    return named(get(m, "architecture"), "WaveNet") && number(get(array(layers, 1), "channels")) == 3 ? m : NULL;
}
static int shape_ok(const struct token *m, const struct model *shape)
{
    const struct token *config = get(m, "config"), *l = array(get(config, "layers"), 1);
    const struct token *head = get(l, "head"), *mix = get(l, "layer1x1");
    if (!l || number(get(m, "sample_rate")) != 48000 || !is(get(config, "head"), "null") ||
        number(get(l, "bottleneck")) != 3 || number(get(l, "input_size")) != 1 ||
        number(get(l, "condition_size")) != 1 || number(get(l, "groups_input")) != 1 ||
        number(get(l, "groups_input_mixin")) != 1 || number(get(head, "out_channels")) != 1 ||
        number(get(head, "kernel_size")) != 16 || !is(get(head, "bias"), "true") ||
        !is(get(mix, "active"), "true") || number(get(mix, "groups")) != 1 ||
        !is(get(get(l, "head1x1"), "active"), "false")) return 0;
    for (const struct token *k = l+1; k < l->next; k = (k+1)->next) {
        if (k->length >= 7 && !memcmp(k->text+k->length-6, "_film\"", 6) && !is(get(k+1, "active"), "false")) return 0;
        if (named(k, "slimmable") && !is(k+1, "null")) return 0;
        if (named(k, "secondary_activation") && !is(k+1, "null")) {
            const struct token *a = array(k+1, LAYERS);
            if (!a) return 0;
            for (int i = 0; i < LAYERS; ++i, a = a->next) if (!is(a, "null")) return 0;
        }
    }
    const struct token *t = array(get(l, "kernel_sizes"), LAYERS), *d = array(get(l, "dilations"), LAYERS);
    const struct token *a = array(get(l, "activation"), LAYERS), *g = array(get(l, "gating_mode"), LAYERS);
    if (!t || !d || !a || !g) return 0;
    for (int i = 0; i < LAYERS; ++i, t = t->next, d = d->next, a = a->next, g = g->next) {
        if (number(t) != shape->layers[i].taps || number(d) != shape->layers[i].dilation ||
            !named(g, "none") || !named(get(a, "type"), "LeakyReLU") || number(get(a, "negative_slope")) != .01)
            return 0;
    }
    return 1;
}
static const char *extract(const struct token *root, const struct model *shape, double *w)
{
    if (number(get(root, "sample_rate")) != 48000) return "expected a 48 kHz capture";
    const struct token *m = lite(root);
    if (named(get(root, "architecture"), "SlimmableContainer")) {
        const struct token *subs = get(get(root, "config"), "submodels");
        if (!subs || *subs->text != '[') return "missing submodels";
        for (const struct token *s = subs+1; s < subs->next; s = s->next) {
            const struct token *candidate = lite(get(s, "model"));
            if (!candidate) continue;
            if (m) return "ambiguous Lite submodel";
            m = candidate;
        }
    }
    if (!m || !shape_ok(m, shape)) return "expected the 23-layer A2-Lite topology";
    const struct token *p = array(get(m, "weights"), NAM_PARAMS);
    if (!p) return "expected 1871 Lite weights";
    for (int i = 0; i < NAM_PARAMS; ++i, p = p->next) {
        double x = number(p);
        if (!isfinite(x) || fabs(x) > FLT_MAX) return "invalid Lite weight";
        w[i] = (float)x; /* same input precision as the reference reader */
    }
    return NULL;
}
zoib_result nam_decode(const uint8_t *input, size_t size, const struct model *shape,
                       double weights[NAM_PARAMS], const char **detail)
{
    unsigned n = size < MAX_TOKENS ? (unsigned)size : MAX_TOKENS;
    if (!n) {
        *detail = "empty input";
        return ZOIB_EBADMSG;
    }
    struct token *tree = calloc(n, sizeof *tree);
    if (!tree) {
        *detail = "out of memory";
        return ZOIB_ENOMEM;
    }
    const char *p = (const char *)input;
    struct reader r = {p, p+size, tree, tree+n};
    int ok = value(&r, 0);
    space(&r);
    zoib_result rc = ZOIB_EBADMSG;
    *detail = "malformed or oversized NAM JSON";
    if (ok && r.p == r.end) {
        *detail = extract(tree, shape, weights);
        rc = *detail ? ZOIB_ENOTSUP : ZOIB_OK;
    }
    free(tree);
    return rc;
}
