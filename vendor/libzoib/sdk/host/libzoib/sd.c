/* Host peer of service.c. One file, one pending operation, no cached fd. */
#include "internal.h"
#include "wire/sdmidi.h"
#include <stdlib.h>
#include <zlib.h>

_Static_assert(sizeof(zoib_string) >= ZSD_NAME_SIZE, "file name size");
_Static_assert(ZOIB_SD_LIMIT == ZSD_MAX_SIZE, "file limit");

struct zoib_sd {
    zoib_session *session;
    uint8_t block[ZSD_CHUNK];
};

void zoib_sd_destroy(zoib_sd *sd) { free(sd); }

static zoib_result exchange(zoib_session *s, enum zsd_op op, const uint8_t *args,
                            unsigned n, struct reply *out)
{
    return request(s, ZSD_SERVICE, ZSD_PROTO, op, args, n, out);
}

/* Only STATUS follows a pending reply. OPEN and READ repeat the job ticket
 * as their result token; COMMIT uses the original upload token as its job. */
static zoib_result run_async(zoib_session *s, enum zsd_op op, const uint8_t *args,
                             unsigned n, struct reply *out)
{
    uint64_t start;
    zoib_result rv = session_now_ms(s, &start);
    if (rv != ZOIB_OK) {
        return rv;
    }
    uint32_t ticket = op == ZSD_COMMIT ? get32(args) : 0;
    struct reply r;
    /* A refused CLOSE still owns the file and possibly an unwritten tail.
     * Start the cleanup budget at the first matched BUSY: recovering that
     * reply by exact transport replay can itself cost a full timeout. */
    uint64_t busy_since = 0;
    for (bool first = true;; first = false) {
        bool refused;
        rv = request_with_origin(s, ZSD_SERVICE, ZSD_PROTO, op, args, n, &r, &refused);
        if (op != ZSD_CLOSE || rv != ZOIB_EBUSY || !refused) {
            break;
        }
        if (first) {
            rv = session_now_ms(s, &busy_since);
            if (rv != ZOIB_OK) {
                return rv;
            }
        }
        uint64_t now;
        rv = session_delay_ms(s, 10);
        if (rv == ZOIB_OK) {
            rv = session_now_ms(s, &now);
        }
        if (rv != ZOIB_OK) {
            return rv;
        }
        if (now - busy_since >= 500) {
            return ZOIB_EREBOOT;
        }
    }
    for (unsigned polls = 0;; ++polls) {
        if (rv != ZOIB_OK) {
            return rv;
        }
        if (!r.size) {
            return ZOIB_EBADMSG;
        }
        if (r.data[0] == ZSD_DONE) {
            if (ticket && (op == ZSD_OPEN_R || op == ZSD_OPEN_W || op == ZSD_OPEN_X || op == ZSD_READ) &&
                (r.size < 5 || get32(r.data + 1) != ticket)) {
                return ZOIB_EBADMSG;
            }
            *out = (struct reply){ r.data + 1, r.size - 1 };
            return ZOIB_OK;
        }
        if (r.data[0] != ZSD_PENDING || r.size != 5) {
            return ZOIB_EBADMSG;
        }
        uint32_t job = get32(r.data + 1);
        if (!job || (ticket && job != ticket)) {
            return ZOIB_EBADMSG;
        }
        if (polls == 4096) {
            return ZOIB_ETIMEDOUT;
        }
        ticket = job;
        rv = session_delay_ms(s, 2);
        if (rv != ZOIB_OK) {
            return rv;
        }
        uint64_t now;
        rv = session_now_ms(s, &now);
        if (rv != ZOIB_OK) {
            return rv;
        }
        if (now - start >= 30000) {
            return ZOIB_ETIMEDOUT;
        }
        uint8_t status[4];
        put32(status, ticket);
        rv = exchange(s, ZSD_STATUS, status, sizeof status, &r);
    }
}

zoib_result zoib_sd_create(zoib_session *s, zoib_sd **out)
{
    if (!out || !s || reply_timeout(s) > 500) {
        return ZOIB_EINVAL;
    }
    zoib_sd *sd = malloc(sizeof *sd);
    if (!sd) {
        return ZOIB_ENOMEM;
    }
    sd->session = s;
    *out = sd;
    return ZOIB_OK;
}

zoib_result zoib_sd_list(zoib_sd *sd, zoib_file_fn visit, void *ctx)
{
    if (!sd || !visit) {
        return ZOIB_EINVAL;
    }
    unsigned first = 0;
    while (first <= ZSD_LAST_INDEX) {
        uint8_t args[2];
        struct reply r;
        put16(args, first);
        zoib_result rv = run_async(sd->session, ZSD_LIST, args, sizeof args, &r);
        if (rv != ZOIB_OK) {
            return rv;
        }
        if (!r.size || r.data[0] > ZSD_PAGE) {
            return ZOIB_EBADMSG;
        }
        struct zoib_file files[ZSD_PAGE] = {0};
        /* LIST counts scanned slots; the service omits unrepresentable names. */
        unsigned scanned = r.data[0], count = 0, pos = 1;
        while (pos < r.size) {
            if (count == scanned || r.size - pos < 5) {
                return ZOIB_EBADMSG;
            }
            struct zoib_file *file = &files[count++];
            file->size = get32(r.data + pos);
            unsigned len = r.data[pos + 4];
            pos += 5;
            if (len > r.size - pos || !name_ok(r.data + pos, len, file->name.text) ||
                memcmp(file->name.text, r.data + pos, len)) {
                return ZOIB_EBADMSG;
            }
            pos += len;
        }
        for (unsigned i = 0; i < count; ++i) {
            rv = visit(ctx, files + i);
            if (rv != ZOIB_OK) {
                return rv;
            }
        }
        if (scanned < ZSD_PAGE) {
            return ZOIB_OK;
        }
        first += scanned;
    }
    return ZOIB_ELIMIT;
}

/* Always attempt CLOSE once the descriptor is known. Keep the primary
 * failure; CLOSE can itself fail a transfer. */
static zoib_result finish(zoib_session *s, uint32_t fd, zoib_result prior)
{
    uint8_t p[4];
    struct reply r;
    put32(p, fd);
    zoib_result rv = run_async(s, ZSD_CLOSE, p, sizeof p, &r);
    if (rv == ZOIB_OK && r.size) {
        rv = ZOIB_EBADMSG;
    }
    return prior != ZOIB_OK ? prior : rv;
}

static zoib_result open_file(zoib_session *s, const char *name, enum zsd_op op, uint32_t *fd,
                             struct zoib_file *file)
{
    *file = (struct zoib_file){0};
    size_t len = name ? strlen(name) : 0;
    if (!len || len >= ZSD_NAME_SIZE || !name_ok((const uint8_t *)name, len, file->name.text)) {
        return ZOIB_EINVAL;
    }
    struct reply r;
    zoib_result rv = run_async(s, op, (const uint8_t *)file->name.text, len, &r);
    if (rv != ZOIB_OK) {
        return rv;
    }
    if (r.size != 8) {
        return ZOIB_EBADMSG;
    }
    uint32_t id = get32(r.data), size = get32(r.data + 4);
    if (!id) {
        return ZOIB_EBADMSG;
    }
    if (size > ZOIB_SD_LIMIT || (op != ZSD_OPEN_R && size)) {
        return finish(s, id, ZOIB_EBADMSG);
    }
    *fd = id;
    file->size = size;
    return ZOIB_OK;
}

zoib_result zoib_sd_stat(zoib_sd *sd, const char *name, struct zoib_file *out)
{
    if (!sd || !out) {
        return ZOIB_EINVAL;
    }
    uint32_t fd;
    struct zoib_file file;
    zoib_result rv = open_file(sd->session, name, ZSD_OPEN_R, &fd, &file);
    if (rv == ZOIB_OK) {
        rv = finish(sd->session, fd, ZOIB_OK);
    }
    if (rv == ZOIB_OK) {
        *out = file;
    }
    return rv;
}

zoib_result zoib_sd_remove(zoib_sd *sd, const char *name)
{
    char normalized[ZSD_NAME_SIZE];
    size_t n = name ? strlen(name) : 0;
    if (!sd || n >= sizeof normalized || !name_ok((const uint8_t *)name, n, normalized))
        return ZOIB_EINVAL;
    struct reply r;
    zoib_result rc = run_async(sd->session, ZSD_REMOVE, (const uint8_t *)normalized, n, &r);
    if (rc) return rc;
    return r.size ? ZOIB_EBADMSG : ZOIB_OK;
}

static zoib_result read_chunk(zoib_session *s, uint32_t fd, unsigned off, uint8_t *dst, unsigned n)
{
    uint8_t p[10];
    struct reply r;
    put32(p, fd);
    put32(p + 4, off);
    put16(p + 8, n);
    zoib_result rv = run_async(s, ZSD_READ, p, sizeof p, &r);
    if (rv != ZOIB_OK) {
        return rv;
    }
    if (r.size != 10 || !get32(r.data) || get16(r.data + 4) != n) {
        return ZOIB_EBADMSG;
    }
    put32(p, get32(r.data));
    uint32_t sum = get32(r.data + 6);
    for (unsigned pos = 0; pos < n; pos += ZSD_FRAGMENT) {
        put16(p + 4, pos);
        rv = exchange(s, ZSD_FETCH, p, 6, &r);
        if (rv != ZOIB_OK) {
            return rv;
        }
        if (r.size != smaller(ZSD_FRAGMENT, n - pos)) {
            return ZOIB_EBADMSG;
        }
        memcpy(dst + pos, r.data, r.size);
    }
    return adler32(1, dst, n) == sum ? ZOIB_OK : ZOIB_EINTEGRITY;
}

zoib_result zoib_sd_get(zoib_sd *sd, const char *name, void *buffer, size_t capacity,
                        size_t *received)
{
    if (!received) {
        return ZOIB_EINVAL;
    }
    *received = 0;
    if (!sd || (!buffer && capacity)) {
        return ZOIB_EINVAL;
    }
    zoib_session *s = sd->session;
    uint32_t fd;
    struct zoib_file file;
    zoib_result rv = open_file(s, name, ZSD_OPEN_R, &fd, &file);
    if (rv != ZOIB_OK) {
        return rv;
    }
    if (file.size > capacity) {
        return finish(s, fd, ZOIB_ELIMIT);
    }
    while (*received < file.size) {
        unsigned n = smaller(ZSD_CHUNK, file.size - *received);
        rv = read_chunk(s, fd, *received, sd->block, n);
        if (rv != ZOIB_OK) {
            break;
        }
        memcpy((uint8_t *)buffer + *received, sd->block, n);
        *received += n;
    }
    return finish(s, fd, rv);
}

static zoib_result write_chunk(zoib_sd *sd, uint32_t fd, unsigned off, const uint8_t *src, unsigned n)
{
    zoib_session *s = sd->session;
    uint8_t *block = sd->block, p[6 + ZSD_FRAGMENT];
    unsigned length;
    zoib_result rv = encode_chunk(src, n, block, &length);
    if (rv != ZOIB_OK) {
        return rv;
    }
    put32(p, fd);
    put32(p + 4, off);
    put16(p + 8, n);
    put16(p + 10, length);
    put32(p + 12, adler32(1, src, n));
    struct reply r;
    rv = exchange(s, ZSD_WRITE_BEGIN, p, 16, &r);
    if (rv != ZOIB_OK) {
        return rv;
    }
    if (r.size != 4 || !get32(r.data)) {
        return ZOIB_EBADMSG;
    }
    put32(p, get32(r.data));
    for (unsigned pos = 0; pos < length; pos += ZSD_FRAGMENT) {
        unsigned bytes = smaller(ZSD_FRAGMENT, length - pos);
        put16(p + 4, pos);
        memcpy(p + 6, block + pos, bytes);
        rv = exchange(s, ZSD_DATA, p, 6 + bytes, NULL);
        if (rv != ZOIB_OK) {
            return rv;
        }
    }
    rv = run_async(s, ZSD_COMMIT, p, 4, &r);
    if (rv != ZOIB_OK) {
        return rv;
    }
    return r.size == 2 && get16(r.data) == n ? ZOIB_OK : ZOIB_EBADMSG;
}

zoib_result zoib_sd_put(zoib_sd *sd, const char *name, const void *buffer, size_t size,
                        int replace, size_t *acknowledged)
{
    if (!acknowledged) {
        return ZOIB_EINVAL;
    }
    *acknowledged = 0;
    if (!sd || (!buffer && size) || (replace != 0 && replace != 1)) {
        return ZOIB_EINVAL;
    }
    if (size > ZOIB_SD_LIMIT) {
        return ZOIB_ELIMIT;
    }
    zoib_session *s = sd->session;
    uint32_t fd;
    struct zoib_file file;
    zoib_result rv = open_file(s, name, replace ? ZSD_OPEN_W : ZSD_OPEN_X, &fd, &file);
    if (rv != ZOIB_OK) {
        return rv;
    }
    while (*acknowledged < size) {
        unsigned n = smaller(ZSD_CHUNK, size - *acknowledged);
        rv = write_chunk(sd, fd, *acknowledged, (const uint8_t *)buffer + *acknowledged, n);
        if (rv != ZOIB_OK) {
            break;
        }
        *acknowledged += n;
    }
    return finish(s, fd, rv);
}
