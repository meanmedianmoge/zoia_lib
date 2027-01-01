/* SDK peer of the PATCHMID v3 service. */
#include "snapshot.h"
#include "zmod_variant.h"
#include <stdlib.h>
#include <zlib.h>

_Static_assert(ZOIB_PATCH_SIZE == ZPM_IMAGE_BYTES, "patch size");
_Static_assert(sizeof(struct zoib_port) == 3, "port triple");
_Static_assert(ZOIB_INSERT == ZPM_INSERT && ZOIB_DELETE == ZPM_DELETE && ZOIB_MOVE == ZPM_MOVE &&
               ZOIB_CONFIGURE == ZPM_CONFIGURE && ZOIB_CONNECT == ZPM_CONNECT &&
               ZOIB_DISCONNECT == ZPM_DISCONNECT, "wire operation codes");
_Static_assert(ZOIB_OPTIONS == ZPM_OPTIONS, "option bytes");
struct zoib_patch {
    zoib_session *session;
    uint8_t block[ZTRANSFER_CHUNK];
    uint8_t image[ZPM_IMAGE_BYTES];
};

static zoib_result exchange(zoib_session *s, enum op op, const uint8_t *args, unsigned size,
                            struct reply *out)
{
    return request(s, ZPM_SERVICE, ZPM_PROTO, op, args, size, out);
}

zoib_result zoib_patch_create(zoib_session *s, zoib_patch **out)
{
    if (!s || !out) {
        return ZOIB_EINVAL;
    }
    zoib_patch *patch = malloc(sizeof *patch);
    if (!patch) {
        return ZOIB_ENOMEM;
    }
    patch->session = s;
    *out = patch;
    return ZOIB_OK;
}

void zoib_patch_destroy(zoib_patch *patch) { free(patch); }

static int valid(const struct zoib_address *a, unsigned value)
{
    return valid_port(a->first) && (!a->cable || (a->cable == 1 && valid_port(a->second) && value <= 11200));
}

static zoib_result parameter(struct reply *r, struct zoib_parameter *out)
{
    if (r->size < 6 || r->data[0] > 1 || (r->data[0] && r->size < 9)) {
        return ZOIB_EBADMSG;
    }
    struct zoib_parameter v = {0};
    v.address.cable = r->data[0];
    v.value = get16(r->data + 1);
    memcpy(&v.address.first, r->data + 3, 3);
    if (v.address.cable) {
        memcpy(&v.address.second, r->data + 6, 3);
    }
    unsigned n = v.address.cable ? 9 : 6;
    r->data += n;
    r->size -= n;
    if (!valid(&v.address, v.value) || !label(r, 16, &v.module) || !label(r, 16, &v.jack) ||
        (v.address.cable ? !label(r, 16, &v.target_module) || !label(r, 16, &v.target_jack)
                         : !label(r, 16, &v.display))) {
        return ZOIB_EBADMSG;
    }
    *out = v;
    return ZOIB_OK;
}

static zoib_result param(zoib_patch *patch, const struct zoib_address *a, const uint16_t *value,
                         const uint16_t *expected, uint32_t revision, struct zoib_parameter *out)
{
    if (!patch || !out || !a || !valid(a, value ? *value : 0) || (expected && !valid(a, *expected))) {
        return ZOIB_EINVAL;
    }
    uint8_t args[14];
    memcpy(args, &a->first, 3);
    if (a->cable) {
        memcpy(args + 3, &a->second, 3);
    }
    unsigned n = a->cable ? 6 : 3;
    if (value) {
        put16(args + n, *value);
        n += 2;
    }
    if (expected) {
        put16(args + n, *expected);
        n += 2;
    }
    if (revision) {
        put32(args + n, revision);
        n += 4;
    }
    struct reply r;
    enum op op = revision ? GUARDED_SET : expected ? COMPARE_SET : value ? SET : INSPECT;
    zoib_result rc = exchange(patch->session, op, args, n, &r);
    if (rc != ZOIB_OK) {
        return rc;
    }
    struct zoib_parameter v;
    rc = parameter(&r, &v);
    if (rc != ZOIB_OK) {
        return rc;
    }
    if (r.size || v.address.cable != a->cable || memcmp(&v.address.first, &a->first, 3) ||
        (a->cable && memcmp(&v.address.second, &a->second, 3)) || (value && v.value != *value)) {
        return ZOIB_EBADMSG;
    }
    *out = v;
    return ZOIB_OK;
}

zoib_result zoib_patch_read(zoib_patch *patch, const struct zoib_address *a, struct zoib_parameter *out)
{
    return param(patch, a, NULL, NULL, 0, out);
}

zoib_result zoib_patch_set(zoib_patch *patch, const struct zoib_address *a, uint16_t value,
                           const uint16_t *expected, struct zoib_parameter *out)
{
    return param(patch, a, &value, expected, 0, out);
}

zoib_result zoib_patch_set_at(zoib_patch *patch, const struct zoib_address *a, uint16_t value,
                              uint16_t expected, uint32_t revision)
{
    struct zoib_parameter ignored;
    return revision ? param(patch, a, &value, &expected, revision, &ignored) : ZOIB_EINVAL;
}

static zoib_result decode_meter(const uint8_t *tail, int selected, uint16_t *tenths, uint8_t *source)
{
    unsigned meter = get16(tail);
    /* Same budget and truncation as 5.41 at 0x388b8..0x388e0. The grid
     * peak lags an insertion and stops updating on the jack screen. */
    float block = (float)get32(tail + 2) * 1000.0f / 471859.1875f;
    if (block > UINT16_MAX) {
        return ZOIB_EBADMSG;
    }
    int latest = selected || (unsigned)block > meter;
    *source = latest ? ZOIB_DSP_BLOCK : ZOIB_DSP_METER;
    *tenths = latest ? (uint16_t)block : meter;
    return ZOIB_OK;
}

zoib_result zoib_patch_meter(zoib_patch *patch, struct zoib_meter *out)
{
    if (!patch || !out) {
        return ZOIB_EINVAL;
    }
    /* The monitor caches the last request. A new short-lived session
     * can reuse the same sequence number every 255 milliseconds. */
    uint64_t now;
    zoib_result rc = session_now_ms(patch->session, &now);
    if (rc != ZOIB_OK) {
        return rc;
    }
    uint8_t tag[2];
    put16(tag, (unsigned)(now / 255));
    struct reply r;
    rc = exchange(patch->session, METER, tag, sizeof tag, &r);
    if (rc != ZOIB_OK) {
        return rc;
    }
    if (r.size != 11 || r.data[4] > 1) {
        return ZOIB_EBADMSG;
    }
    struct zoib_meter m = { .slot = get32(r.data) };
    rc = decode_meter(r.data + 5, r.data[4], &m.dsp_tenths, &m.dsp_source);
    if (rc == ZOIB_OK) {
        *out = m;
    }
    return rc;
}

zoib_result zoib_patch_checked_set(zoib_patch *patch, const struct zoib_address *a,
    uint16_t value, uint16_t expected, uint32_t slot, uint32_t revision, uint32_t values,
    uint32_t *new_values)
{
    if (!patch || !a || !new_values || !revision || !valid(a, value) || !valid(a, expected)) {
        return ZOIB_EINVAL;
    }
    uint8_t args[22];
    put32(args, slot);
    put32(args + 4, revision);
    put32(args + 8, values);
    put16(args + 12, expected);
    put16(args + 14, value);
    memcpy(args + 16, &a->first, 3);
    if (a->cable) {
        memcpy(args + 19, &a->second, 3);
    }
    unsigned n = a->cable ? 6 : 3;
    struct reply r;
    zoib_result rc = exchange(patch->session, CHECKED_SET, args, 16 + n, &r);
    if (rc != ZOIB_OK) {
        return rc;
    }
    if (r.size != n + 6 || memcmp(r.data, args + 16, n) || get16(r.data + n) != value) {
        return ZOIB_EBADMSG;
    }
    *new_values = get32(r.data + n + 2);
    return ZOIB_OK;
}

zoib_result zoib_patch_observe(zoib_patch *patch, struct zoib_observation *out)
{
    if (!patch || !out) {
        return ZOIB_EINVAL;
    }
    struct reply r;
    const uint8_t dsp = ZPM_OBSERVE_DSP;
    zoib_result rc = exchange(patch->session, OBSERVE, &dsp, 1, &r);
    if (rc != ZOIB_OK) {
        return rc;
    }
    const uint8_t *p = r.data;
    if (r.size < 14 || !get32(p) || p[12] >= 64 || p[13] > 1 ||
        r.size != 20u + 3u * p[13]) {
        return ZOIB_EBADMSG;
    }
    struct zoib_observation obs = { .revision = get32(p), .values = get32(p + 4),
        .slot = get32(p + 8), .page = p[12], .selected = p[13] };
    if (obs.selected) {
        memcpy(&obs.focus, p + 14, 3);
        if (!valid_port(obs.focus)) {
            return ZOIB_EBADMSG;
        }
    }
    rc = decode_meter(p + r.size - 6, obs.selected, &obs.dsp_tenths, &obs.dsp_source);
    if (rc != ZOIB_OK) {
        return rc;
    }
    *out = obs;
    return ZOIB_OK;
}

static zoib_result download(zoib_patch *patch, enum op op, uint32_t previous,
                            struct reply *out, uint32_t *next)
{
    zoib_session *s = patch->session;
    uint8_t args[6];
    put32(args, previous);
    int types = op == TYPES;
    struct reply r;
    zoib_result rc = exchange(s, op, types ? args : NULL, types ? 4 : 0, &r);
    if (rc != ZOIB_OK) {
        return rc;
    }
    if (r.size != (types ? 11u : 10u)) {
        return ZOIB_EBADMSG;
    }
    uint32_t ticket = get32(r.data);
    unsigned size = get16(r.data + 4);
    uint32_t sum = get32(r.data + 6);
    unsigned more = types ? r.data[10] : 0;
    if (ticket <= previous || size > ZPM_IMAGE_BYTES || more > 1 || (!size && (previous || more)) ||
        (op == SNAPSHOT && (size < ZPM_MIN_BYTES || size == ZPM_IMAGE_BYTES || size % 4))) {
        return ZOIB_EBADMSG;
    }
    /* The next request invalidates the borrowed header. */
    put32(args, ticket);
    for (unsigned off = 0; off < size; off += ZTRANSFER_CHUNK) {
        unsigned raw = smaller(ZTRANSFER_CHUNK, size - off);
        put16(args + 4, off);
        rc = exchange(s, READ, args, sizeof args, &r);
        if (rc != ZOIB_OK) {
            return rc;
        }
        if (r.size != 2) {
            return ZOIB_EBADMSG;
        }
        unsigned encoded = get16(r.data);
        if (!encoded || encoded > raw) {
            return ZOIB_EBADMSG;
        }
        for (unsigned pos = 0; pos < encoded; pos += FRAGMENT) {
            put16(args + 4, pos);
            rc = exchange(s, FETCH, args, sizeof args, &r);
            if (rc != ZOIB_OK) {
                return rc;
            }
            if (r.size != smaller(FRAGMENT, encoded - pos)) {
                return ZOIB_EBADMSG;
            }
            memcpy(patch->block + pos, r.data, r.size);
        }
        if (encoded == raw) {
            memcpy(patch->image + off, patch->block, raw);
        } else {
            uLong in = encoded, decoded = raw;
            int zr = uncompress2(patch->image + off, &decoded, patch->block, &in);
            if (zr == Z_MEM_ERROR) {
                return ZOIB_ENOMEM;
            }
            if (zr != Z_OK || in != encoded || decoded != raw) {
                return ZOIB_EDECODE;
            }
        }
    }
    if (adler32(1, patch->image, size) != sum) {
        return ZOIB_EINTEGRITY;
    }
    *out = (struct reply){ patch->image, size };
    if (next) {
        *next = more ? ticket : 0;
    }
    return ZOIB_OK;
}

zoib_result patch_snapshot(zoib_patch *patch, enum op op, struct reply *out)
{
    if (!patch || !out || (op != SNAPSHOT && op != PARAMS && op != GRAPH)) {
        return ZOIB_EINVAL;
    }
    return download(patch, op, 0, out, NULL);
}

zoib_result patch_type_page(zoib_patch *patch, uint32_t previous, struct reply *page, uint32_t *next)
{
    if (!patch || !page || !next) {
        return ZOIB_EINVAL;
    }
    return download(patch, TYPES, previous, page, next);
}

static int compare_param(const void *left, const void *right)
{
    const struct zoib_parameter *a = left, *b = right;
    int order = memcmp(&a->address.first, &b->address.first, 3);
    if (order) {
        return order;
    }
    if (a->address.cable != b->address.cable) {
        return a->address.cable - b->address.cable;
    }
    return memcmp(&a->address.second, &b->address.second, 3);
}

zoib_result zoib_patch_params(zoib_patch *patch, zoib_param_fn visit, void *ctx)
{
    uint32_t ignored;
    return zoib_patch_params_with_hash(patch, visit, ctx, &ignored);
}

zoib_result zoib_patch_params_with_hash(zoib_patch *patch, zoib_param_fn visit, void *ctx,
                                        uint32_t *hash)
{
    if (!patch || !visit || !hash) {
        return ZOIB_EINVAL;
    }
    struct reply records;
    zoib_result rc = patch_snapshot(patch, PARAMS, &records);
    if (rc != ZOIB_OK) return rc;
    uint32_t fingerprint = ZPM_VALUES_SEED;
    if (!records.size) {
        *hash = fingerprint;
        return ZOIB_OK;
    }
    /* Don't publish a partial snapshot if a later record is malformed or
     * duplicates an earlier address. The shortest valid record is 9 bytes. */
    struct zoib_parameter *values = malloc((records.size / 9 + 1) * sizeof *values);
    if (!values) {
        return ZOIB_ENOMEM;
    }
    unsigned count = 0;
    while (records.size) {
        rc = parameter(&records, values + count);
        if (rc != ZOIB_OK) {
            goto done;
        }
        fingerprint = zpm_hash_value(fingerprint, values[count].value, values[count].address.cable);
        ++count;
    }
    qsort(values, count, sizeof *values, compare_param);
    for (unsigned i = 1; i < count; ++i) {
        if (!compare_param(values + i - 1, values + i)) {
            rc = ZOIB_EBADMSG;
            goto done;
        }
    }
    for (unsigned i = 0; i < count; ++i) {
        rc = visit(ctx, values + i);
        if (rc != ZOIB_OK) {
            break;
        }
    }
    if (rc == ZOIB_OK) *hash = fingerprint;
done:
    free(values);
    return rc;
}

zoib_result zoib_patch_get(zoib_patch *patch, void *image, size_t capacity)
{
    if (!patch || !image || capacity < ZPM_IMAGE_BYTES) {
        return ZOIB_EINVAL;
    }
    struct reply r;
    zoib_result rc = patch_snapshot(patch, SNAPSHOT, &r);
    if (rc != ZOIB_OK) {
        return rc;
    }
    if (get32(r.data) != r.size / 4) {
        return ZOIB_EBADMSG;
    }
    memcpy(image, r.data, r.size);
    memset((uint8_t *)image + r.size, 0, ZPM_IMAGE_BYTES - r.size);
    return ZOIB_OK;
}

static zoib_result activate(zoib_session *s, enum op op, const uint8_t *args, unsigned size,
                            uint32_t ticket)
{
    struct reply r;
    zoib_result rc = exchange(s, op, args, size, &r);
    uint64_t start;
    for (int first = 1;; first = 0) {
        if (rc != ZOIB_OK) {
            return rc;
        }
        if (r.size == 1 && r.data[0] == ZPM_DONE) {
            return ZOIB_OK;
        }
        if (r.size != 5 || r.data[0] != ZPM_PENDING) {
            return ZOIB_EBADMSG;
        }
        uint32_t job = get32(r.data + 1);
        if (!job || (ticket && job != ticket)) {
            return ZOIB_EBADMSG;
        }
        ticket = job;
        if (first) {
            rc = session_now_ms(s, &start);
            if (rc != ZOIB_OK) {
                return rc;
            }
        }
        rc = session_delay_ms(s, 2);
        if (rc != ZOIB_OK) {
            return rc;
        }
        uint64_t now;
        rc = session_now_ms(s, &now);
        if (rc != ZOIB_OK) {
            return rc;
        }
        if (now < start) {
            return ZOIB_EIO;
        }
        if (now - start >= 15000) {
            return ZOIB_ETIMEDOUT;
        }
        uint8_t status[4];
        put32(status, ticket);
        rc = exchange(s, STATUS, status, sizeof status, &r);
    }
}

zoib_result zoib_patch_revision(zoib_patch *patch, uint32_t *out)
{
    if (!patch || !out) {
        return ZOIB_EINVAL;
    }
    struct reply r;
    zoib_result rc = exchange(patch->session, REVISION, NULL, 0, &r);
    if (rc != ZOIB_OK) {
        return rc;
    }
    if (r.size != 4 || !get32(r.data)) {
        return ZOIB_EBADMSG;
    }
    *out = get32(r.data);
    return ZOIB_OK;
}

_Static_assert(ZOIB_PATCH_COLOR == ZPM_FEATURE_COLOR && ZOIB_PATCH_STRENGTH == ZPM_FEATURE_STRENGTH &&
               ZOIB_PATCH_CV == ZPM_FEATURE_CV && ZOIB_PATCH_METER == ZPM_FEATURE_METER &&
               ZOIB_PATCH_CHECKED_SET == ZPM_FEATURE_CHECKED_SET, "patch features");

static zoib_result features(zoib_patch *patch, uint32_t *out, bool optional)
{
    if (!patch || !out) {
        return ZOIB_EINVAL;
    }
    struct reply r;
    bool refused;
    zoib_result rc = request_with_origin(patch->session, ZPM_SERVICE, ZPM_PROTO, FEATURES,
                                         NULL, 0, &r, &refused);
    if (optional && refused && (rc == ZOIB_ENOSERVICE || rc == ZOIB_ENOTSUP)) {
        *out = 0;
        return ZOIB_OK;
    }
    if (rc != ZOIB_OK) {
        return rc;
    }
    if (r.size != 4) {
        return ZOIB_EBADMSG;
    }
    *out = get32(r.data);
    return ZOIB_OK;
}

zoib_result zoib_patch_features(zoib_patch *patch, uint32_t *out)
{
    return features(patch, out, false);
}

zoib_result patch_features_optional(zoib_patch *patch, uint32_t *out)
{
    return features(patch, out, true);
}

zoib_result zoib_patch_cv(zoib_patch *patch, const struct zoib_port *port, uint32_t revision,
                          struct zoib_cv *out)
{
    if (!patch || !port || !valid_port(*port) || !revision || !out) {
        return ZOIB_EINVAL;
    }
    uint8_t p[7];
    put32(p, revision);
    memcpy(p + 4, port, 3);
    struct reply r;
    zoib_result rc = exchange(patch->session, SAMPLE_CV, p, sizeof p, &r);
    if (rc != ZOIB_OK) {
        return rc;
    }
    if (r.size != 7 || r.data[0] > 1 || (!r.data[0] && get16(r.data + 1))) {
        return ZOIB_EBADMSG;
    }
    *out = (struct zoib_cv){ .input = r.data[0], .knob = get16(r.data + 1),
                            .signal = (int32_t)get32(r.data + 3) };
    return ZOIB_OK;
}

static zoib_result edit(zoib_patch *patch, const struct zoib_edit *e, const uint16_t *strength)
{
    if (!patch || !e || !e->revision || (unsigned)e->operation > ZOIB_DISCONNECT) {
        return ZOIB_EINVAL;
    }
    int wire = e->operation == ZOIB_CONNECT || e->operation == ZOIB_DISCONNECT;
    if (!valid_port(e->first) || !valid_port(e->second) ||
        (!wire && (e->first.jack || e->second.jack || e->first.page >= 64 || e->second.page >= 64)) ||
        (!wire && e->operation != ZOIB_MOVE && (e->second.page || e->second.key)) ||
        e->code >= 2 * ZOIB_CUSTOM_TYPE || e->code == ZMOD_VENDOR_ID ||
        (e->operation != ZOIB_INSERT && e->code) ||
        e->color > 15 || (e->operation == ZOIB_CONFIGURE && !e->mask && !e->color) ||
        (e->operation != ZOIB_INSERT && e->operation != ZOIB_CONFIGURE && (e->mask || e->color))) {
        return ZOIB_EINVAL;
    }
    uint8_t p[ZPM_EDIT_SIZE + 2] = {0};
    put32(p, e->revision);
    p[4] = e->operation;
    memcpy(p + 5, &e->first, 3);
    memcpy(p + 8, &e->second, 3);
    put16(p + ZPM_EDIT_CODE_OFFSET, e->code);
    p[ZPM_EDIT_CODE_OFFSET + 2] = e->mask;
    for (unsigned i = 0; i < sizeof e->options; ++i) {
        if (e->mask & (1u << i)) {
            p[ZPM_EDIT_CODE_OFFSET + 3 + i] = e->options[i];
        }
    }
    if (strength) {
        put16(p + ZPM_EDIT_SIZE, *strength);
    } else {
        p[ZPM_EDIT_SIZE] = e->color;
    }
    return activate(patch->session, EDIT, p, ZPM_EDIT_SIZE + (strength ? 2 : !!e->color), 0);
}

zoib_result zoib_patch_edit(zoib_patch *patch, const struct zoib_edit *e)
{
    return edit(patch, e, NULL);
}

zoib_result zoib_patch_connect_at(zoib_patch *patch, const struct zoib_wire *wire, uint32_t revision)
{
    if (!wire || wire->strength > 11200) {
        return ZOIB_EINVAL;
    }
    struct zoib_edit e = { .revision = revision, .operation = ZOIB_CONNECT,
                           .first = wire->source, .second = wire->target };
    return edit(patch, &e, &wire->strength);
}

zoib_result zoib_patch_put(zoib_patch *patch, const void *image, size_t size)
{
    if (!patch || !image || size != ZPM_IMAGE_BYTES) {
        return ZOIB_EINVAL;
    }
    const uint8_t *src = image;
    uint32_t words = get32(src);
    if (words < ZPM_MIN_BYTES / 4 || words >= ZPM_IMAGE_BYTES / 4) {
        return ZOIB_EINVAL;
    }
    unsigned used = words * 4;
    zoib_session *s = patch->session;
    uint8_t p[6 + FRAGMENT];
    put16(p, used);
    put32(p + 2, adler32(1, src, used));
    struct reply r;
    zoib_result rc = exchange(s, BEGIN, p, 6, &r);
    if (rc != ZOIB_OK) {
        return rc;
    }
    if (r.size != 10 || !get32(r.data) || memcmp(p, r.data + 4, 6)) {
        return ZOIB_EBADMSG;
    }
    uint32_t ticket = get32(r.data);
    put32(p, ticket);
    for (unsigned off = 0; off < used; off += ZTRANSFER_CHUNK) {
        unsigned raw = smaller(ZTRANSFER_CHUNK, used - off), encoded;
        rc = encode_chunk(src + off, raw, patch->block, &encoded);
        if (rc != ZOIB_OK) {
            return rc;
        }
        for (unsigned at = 0; at < encoded; at += FRAGMENT) {
            unsigned n = smaller(FRAGMENT, encoded - at);
            put16(p + 4, at);
            memcpy(p + 6, patch->block + at, n);
            rc = exchange(s, DATA, p, 6 + n, NULL);
            if (rc != ZOIB_OK) {
                return rc;
            }
        }
        put16(p + 4, off);
        put16(p + 6, raw);
        put32(p + 8, adler32(1, src + off, raw));
        rc = exchange(s, BLOCK, p, 12, NULL);
        if (rc != ZOIB_OK) {
            return rc;
        }
    }
    return activate(s, COMMIT, p, 4, ticket);
}
