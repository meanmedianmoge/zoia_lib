/* Host peer of the MONITOR service. */
#include "internal.h"
#include "wire/monitor.h"
#include "zpk/zpk.h"
#include "wire/zchunk.h"
#include <stdbool.h>
#include <stdlib.h>
#include <zlib.h>

_Static_assert(sizeof(((struct zoib_package_info *)0)->build_id) == ZPK_BUILD_SIZE &&
               sizeof(((struct zoib_status *)0)->build_id) == ZPK_BUILD_SIZE, "ZPK build ID size");
_Static_assert(ZPK_NAME_SIZE + ZPK_KIND_SIZE == 16, "MONITOR active record prefix");
_Static_assert(sizeof(zoib_string) > ZPK_NAME_SIZE && sizeof(zoib_string) > ZPK_KIND_SIZE,
               "ZPK strings need room for a terminator");

static zoib_result monitor_request(zoib_session *s, unsigned op, const void *args,
                                   unsigned size, struct reply *out)
{
    return request(s, ZMON_SERVICE, ZMON_PROTO, op, args, size, out);
}

zoib_result zoib_reset(zoib_session *s)
{
    /* The replay cache is lost on reboot. Never retransmit a lost ACK. */
    uint8_t key[4];
    put32(key, ZMON_RESET_KEY);
    zoib_result rc = request_once(s, ZMON_SERVICE, ZMON_PROTO, ZMON_RESET, key, sizeof key);
    if (rc != ZOIB_OK) return rc;

    /* The ACK means scheduled, not restarted. A full boot can take over
     * ten seconds. Repeat only the read-only check, never the reset. */
    const unsigned boot_timeout_ms = 30000;
    uint64_t start, now;
    rc = session_now_ms(s, &start);
    if (rc != ZOIB_OK) return rc;
    do {
        rc = session_delay_ms(s, 250);
        if (rc != ZOIB_OK) return rc;
        rc = request_once(s, ZMON_SERVICE, ZMON_PROTO, ZMON_RESET_STATE, NULL, 0);
        if (rc != ZOIB_ETIMEDOUT) return rc;
        rc = session_now_ms(s, &now);
        if (rc != ZOIB_OK) return rc;
    } while (now - start < boot_timeout_ms);
    return ZOIB_ETIMEDOUT;
}

zoib_result zoib_ping(zoib_session *s)
{
    struct reply r;
    zoib_result rv = monitor_request(s, ZMON_PING, "zoib", 4, &r);
    if (rv != ZOIB_OK) {
        return rv;
    }
    return r.size == 4 && !memcmp(r.data, "zoib", 4) ? ZOIB_OK : ZOIB_EBADMSG;
}

zoib_result zoib_status(zoib_session *s, struct zoib_status *out)
{
    if (!s || !out) {
        return ZOIB_EINVAL;
    }
    struct reply r;
    zoib_result rv = monitor_request(s, ZMON_STATUS, NULL, 0, &r);
    if (rv != ZOIB_OK) {
        return rv;
    }
    if (r.size != ZMON_STATUS_BYTES) {
        return ZOIB_EBADMSG;
    }
    const uint8_t *p = r.data;
    for (unsigned i = 0; i < 4; ++i) {
        if (p[i] < '0' || p[i] > '9') {
            return ZOIB_EBADMSG;
        }
    }
    uint32_t start = get32(p + 56), end = get32(p + 60);
    if (!start || start % ZPK_ALIGN || end % ZPK_ALIGN || start >= end ||
        end - start > ZOIB_PKG_FILE_LIMIT) {
        return ZOIB_EBADMSG;
    }
    struct zoib_status v = {
        .runtime_checksum = get32(p + 52), .arena_start = start, .arena_end = end,
        .frames = get32(p + 64), .errors = get32(p + 68), .drops = get32(p + 72)
    };
    memcpy(v.version.text, p, 4);
    memcpy(v.build_id, p + 4, sizeof v.build_id);
    memcpy(v.base_sha256, p + 20, sizeof v.base_sha256);
    *out = v;
    return ZOIB_OK;
}

/* A ZPK name or kind has no terminator when full; zoib_string always has one. */
static void to_string(zoib_string *out, const char *text, unsigned size)
{
    memset(out->text, 0, sizeof out->text);
    memcpy(out->text, text, size);
}

/* The padded ZPK name of a valid package name. */
static void to_name(struct zpk_name *out, const zoib_string *name)
{
    memset(out->text, 0, sizeof out->text);
    for (unsigned i = 0; i < sizeof out->text && name->text[i]; ++i) {
        out->text[i] = name->text[i];
    }
}

static zoib_result decode_active(const uint8_t *p, const struct zoib_status *status,
                                 struct zoib_live_package *out)
{
    const struct zpk_name *name = zpk_name_at(p);
    const struct zpk_kind *kind = zpk_kind_at(p + ZPK_NAME_SIZE);
    uint32_t base = get32(p + 16), size = get32(p + 20);
    if (!zpk_valid_name(name) || !zpk_valid_kind(kind) ||
        !size || base % ZPK_ALIGN || base < status->arena_start || base >= status->arena_end ||
        size > status->arena_end - base) {
        return ZOIB_EBADMSG;
    }
    *out = (struct zoib_live_package){
        .base = base, .size = size, .checksum = get32(p + 24), .crc = get32(p + 28)
    };
    to_string(&out->name, name->text, sizeof name->text);
    to_string(&out->kind, kind->text, sizeof kind->text);
    return ZOIB_OK;
}

static int by_name(const void *p, const void *q)
{
    const struct zoib_live_package *const *a = p, *const *b = q;
    return strcmp((*a)->name.text, (*b)->name.text);
}

static int by_base(const void *p, const void *q)
{
    const struct zoib_live_package *const *a = p, *const *b = q;
    return ((*a)->base > (*b)->base) - ((*a)->base < (*b)->base);
}

static zoib_result validate_inventory(const struct zoib_live_package *records, size_t count)
{
    /* Sort references, not records, to preserve the device's active order. */
    const struct zoib_live_package **index;
    if (count < 2) {
        return ZOIB_OK;
    }
    if (count > SIZE_MAX / sizeof *index) {
        return ZOIB_ENOMEM;
    }
    index = malloc(count * sizeof *index);
    if (!index) {
        return ZOIB_ENOMEM;
    }
    for (size_t i = 0; i < count; ++i) {
        index[i] = records + i;
    }
    zoib_result rv = ZOIB_OK;
    qsort(index, count, sizeof *index, by_name);
    for (size_t i = 1; i < count; ++i) {
        if (by_name(index + i - 1, index + i) == 0) {
            rv = ZOIB_EBADMSG;
            break;
        }
    }
    if (rv == ZOIB_OK) {
        qsort(index, count, sizeof *index, by_base);
        for (size_t i = 1; i < count; ++i) {
            if (index[i]->base - index[i - 1]->base < index[i - 1]->size) {
                rv = ZOIB_EBADMSG;
                break;
            }
        }
    }
    free(index);
    return rv;
}

zoib_result zoib_packages(zoib_session *s, zoib_package_fn visit, void *context)
{
    if (!s || !visit) {
        return ZOIB_EINVAL;
    }
    struct zoib_status status;
    zoib_result rv = zoib_status(s, &status);
    if (rv != ZOIB_OK) {
        return rv;
    }

    /* Each record needs a distinct aligned base in the reported arena. */
    size_t limit = (status.arena_end - status.arena_start) / ZPK_ALIGN;
    size_t used = 0, capacity = 0;
    struct zoib_live_package *records = NULL;
    while (rv == ZOIB_OK) {
        uint8_t index[4];
        struct reply r;
        put32(index, (uint32_t)used);
        rv = monitor_request(s, ZMON_ACTIVE, index, sizeof index, &r);
        if (rv != ZOIB_OK || !r.size) {
            break;
        }
        size_t count = r.size / ZMON_ACTIVE_BYTES;
        if (r.size % ZMON_ACTIVE_BYTES || count > limit - used) {
            rv = ZOIB_EBADMSG;
            break;
        }
        size_t needed = used + count;
        if (needed > capacity) {
            size_t next = capacity > limit / 2 ? limit : capacity * 2;
            if (next < needed) {
                next = needed;
            }
            if (next > SIZE_MAX / sizeof *records) {
                rv = ZOIB_ENOMEM;
                break;
            }
            struct zoib_live_package *grown = realloc(records, next * sizeof *records);
            if (!grown) {
                rv = ZOIB_ENOMEM;
                break;
            }
            records = grown;
            capacity = next;
        }
        for (size_t i = 0; rv == ZOIB_OK && i < count; ++i) {
            rv = decode_active(r.data + i * ZMON_ACTIVE_BYTES, &status, records + used + i);
        }
        used = needed;
    }
    if (rv == ZOIB_OK) {
        rv = validate_inventory(records, used);
    }
    for (size_t i = 0; rv == ZOIB_OK && i < used; ++i) {
        rv = visit(context, records + i);
    }
    free(records);
    return rv;
}

struct plan {
    struct zoib_package_info info;
    struct zpk_contract contract;
    bool provider;
};

static zoib_result inspect(const struct zoib_blob *blob, struct plan *plan)
{
    if (!blob || !blob->bytes || blob->size > ZOIB_PKG_FILE_LIMIT) {
        return ZOIB_EINVAL;
    }
    if (blob->size < ZPK_HEADER) {
        return ZOIB_EBADMSG;
    }
    const uint8_t *p = blob->bytes;
    unsigned n = (unsigned)blob->size;
    struct zpk_metadata m;
    zoib_result rv = zpk_parse_metadata(p, n, n, p + ZPK_BUILD_OFFSET, &m);
    if (rv != ZOIB_OK) {
        return rv;
    }
    if (m.image_size > ZOIB_PKG_FILE_LIMIT) {
        return ZOIB_EINVAL;
    }
    /* As in zpk_load, the original-file Adler excludes its own word. */
    uLong checksum = adler32(1, p, ZPK_SUM_OFFSET);
    unsigned tail = ZPK_SUM_OFFSET + 4;
    if (adler32(checksum, p + tail, n - tail) != m.checksum) {
        return ZOIB_EINTEGRITY;
    }
    struct zoib_package_info *info = &plan->info;
    to_string(&info->name, m.name.text, sizeof m.name.text);
    to_string(&info->kind, m.contract.kind.text, sizeof m.contract.kind.text);
    memcpy(info->build_id, p + ZPK_BUILD_OFFSET, sizeof info->build_id);
    info->size = n;
    info->image_size = m.image_size;
    info->checksum = m.checksum;
    info->crc = crc32(0, p, n);
    info->fixups = m.nfix;
    info->hooks = m.nhook;
    plan->contract = m.contract;
    plan->provider = m.contract.provides || m.nhook;
    return ZOIB_OK;
}

zoib_result zoib_pkg_info(const struct zoib_blob *blob, struct zoib_package_info *out)
{
    return zoib_pkg_info_with_interfaces(blob, out, NULL, NULL);
}

zoib_result zoib_pkg_info_with_interfaces(const struct zoib_blob *blob, struct zoib_package_info *out,
                                          zoib_pkg_interface_fn visit, void *context)
{
    if (!out) return ZOIB_EINVAL;
    struct plan plan = {0};
    zoib_result rv = inspect(blob, &plan);
    if (rv != ZOIB_OK) return rv;
    const struct zpk_contract *contract = &plan.contract;
    unsigned count = contract->provides + contract->requires;
    for (unsigned i = 0; visit && i < count; ++i) {
        struct zpk_interface id;
        zpk_interface_at(contract->interfaces, i, &id);
        struct zoib_pkg_interface record = {
            .version = id.version, .slots = id.slots, .provided = i < contract->provides,
        };
        to_string(&record.name, id.name.text, sizeof id.name.text);
        rv = visit(context, &record);
        if (rv != ZOIB_OK) return rv;
    }
    *out = plan.info;
    return ZOIB_OK;
}

static bool matches(const struct zoib_live_package *a, const struct zoib_package_info *p)
{
    return !strcmp(a->name.text, p->name.text) && !strcmp(a->kind.text, p->kind.text) &&
           a->size == p->image_size &&
           a->checksum == p->checksum && a->crc == p->crc;
}

static zoib_result deliver(zoib_session *s, const uint8_t *bytes, const struct zoib_package_info *pkg,
                           const struct zoib_status *status, struct zoib_install_item *out)
{
    uint8_t block[ZTRANSFER_CHUNK], p[2 + ZTRANSFER_FRAGMENT];
    struct reply r = {0};
    for (uint32_t offset = 0; offset < pkg->size;) {
        unsigned left = pkg->size - offset, raw = smaller(ZTRANSFER_CHUNK, left), encoded;
        zoib_result rv = encode_chunk(bytes + offset, raw, block, &encoded);
        if (rv != ZOIB_OK) {
            return rv;
        }
        for (unsigned at = 0; at < encoded; at += ZTRANSFER_FRAGMENT) {
            unsigned n = smaller(ZTRANSFER_FRAGMENT, encoded - at);
            put16(p, at);
            memcpy(p + 2, block + at, n);
            rv = monitor_request(s, ZMON_DATA, p, n + 2, NULL);
            if (rv != ZOIB_OK) {
                return rv;
            }
        }
        put32(p, offset);
        put16(p + 4, raw);
        put32(p + 6, pkg->crc);
        rv = monitor_request(s, ZMON_CHUNK, p, 10, raw == left ? &r : NULL);
        if (rv != ZOIB_OK) {
            return rv;
        }
        offset += raw;
    }
    if (r.size != ZMON_DELIVERY_BYTES) {
        return ZOIB_EBADMSG;
    }
    enum zoib_action action;
    switch (r.data[0]) {
    case ZMON_LOADED: action = ZOIB_LOADED; break;
    case ZMON_REPLACED: action = ZOIB_REPLACED; break;
    case ZMON_UNCHANGED: action = ZOIB_UNCHANGED; break;
    default: return ZOIB_EBADMSG;
    }
    struct zoib_live_package a;
    zoib_result rv = decode_active(r.data + 1, status, &a);
    if (rv != ZOIB_OK) {
        return rv;
    }
    if (strcmp(a.name.text, pkg->name.text)) {
        return ZOIB_EBADMSG;
    }
    if (!matches(&a, pkg)) {
        return ZOIB_EINTEGRITY;
    }
    *out = (struct zoib_install_item){ .action = action, .package = a };
    return ZOIB_OK;
}

zoib_result zoib_pkg_install(zoib_session *s, const struct zoib_blob *blob,
                             struct zoib_install_item *out)
{
    if (!s || !out) {
        return ZOIB_EINVAL;
    }
    struct plan plan = {0};
    zoib_result rv = inspect(blob, &plan);
    if (rv != ZOIB_OK) {
        return rv;
    }
    struct zoib_status status;
    rv = zoib_status(s, &status);
    if (rv != ZOIB_OK) {
        return rv;
    }
    const struct zoib_package_info *p = &plan.info;
    if (memcmp(p->build_id, status.build_id, sizeof status.build_id)) {
        return ZOIB_ERESIDENT;
    }

    struct zpk_name name;
    to_name(&name, &p->name);
    struct reply r;
    rv = monitor_request(s, ZMON_FIND, &name, sizeof name, &r);
    if (rv != ZOIB_OK) {
        return rv;
    }
    if (r.size) {
        if (r.size != ZMON_ACTIVE_BYTES || !zpk_same_name(zpk_name_at(r.data), &name)) {
            return ZOIB_EBADMSG;
        }
        struct zoib_live_package a;
        rv = decode_active(r.data, &status, &a);
        if (rv != ZOIB_OK) {
            return rv;
        }
        if (matches(&a, p)) {
            *out = (struct zoib_install_item){ .action = ZOIB_UNCHANGED, .package = a };
            return ZOIB_OK;
        }
        if (plan.provider) {
            return ZOIB_EREBOOT;
        }
    }
    return deliver(s, blob->bytes, p, &status, out);
}
