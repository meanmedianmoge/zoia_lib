#include "internal.h"
#include <stdlib.h>

struct zoib_session {
    struct zoib_io io;
    unsigned timeout_ms, attempts;
    uint8_t seq;
    struct zl_rx rx;
};

unsigned reply_timeout(const zoib_session *s) { return s->timeout_ms; }

zoib_result session_now_ms(const zoib_session *s, uint64_t *out)
{
    return s->io.monotonic_ms(s->io.context, out);
}

zoib_result session_delay_ms(const zoib_session *s, unsigned ms)
{
    return s->io.delay_ms(s->io.context, ms);
}

zoib_result send_once(zoib_session *s, const uint8_t *data, size_t size)
{
    return s->io.send(s->io.context, data, size);
}

zoib_result zoib_create(const struct zoib_io *io, unsigned timeout_ms, unsigned attempts,
                        zoib_session **out)
{
    if (!out || !io || !io->send || !io->receive || !io->monotonic_ms || !io->delay_ms ||
        !timeout_ms || !attempts) {
        return ZOIB_EINVAL;
    }
    uint64_t now;
    zoib_result rv = io->monotonic_ms(io->context, &now);
    if (rv != ZOIB_OK) {
        return rv;
    }
    zoib_session *s = calloc(1, sizeof *s);
    if (!s) {
        return ZOIB_ENOMEM;
    }
    s->io = *io;
    s->timeout_ms = timeout_ms;
    s->attempts = attempts;
    /* Vary the first replay key without guaranteeing a fresh one. */
    s->seq = now % 255;
    *out = s;
    return ZOIB_OK;
}

void zoib_destroy(zoib_session *s) { free(s); }

static void ignore(unsigned byte) { (void)byte; }

static zoib_result wait_reply(zoib_session *s, unsigned service, struct reply *out,
                              bool *local_timeout, bool *refused)
{
    uint64_t start;
    zoib_result rv = session_now_ms(s, &start);
    if (rv != ZOIB_OK) {
        return rv;
    }
    for (;;) {
        uint64_t now;
        rv = session_now_ms(s, &now);
        if (rv != ZOIB_OK) {
            return rv;
        }
        if (now < start) {
            return ZOIB_EIO;
        }
        uint64_t elapsed = now - start;
        if (elapsed >= s->timeout_ms) {
            break;
        }
        uint8_t input[512];
        size_t count = 0;
        rv = s->io.receive(s->io.context, input, sizeof input,
                           s->timeout_ms - (unsigned)elapsed, &count);
        if (rv == ZOIB_ETIMEDOUT) {
            break;
        }
        if (rv != ZOIB_OK) {
            return rv;
        }
        if (!count || count > sizeof input) {
            return ZOIB_EIO;
        }
        for (size_t i = 0; i < count; ++i) {
            if (!zl_rx_byte(&s->rx, input[i], ignore)) {
                continue;
            }
            uint8_t *p = s->rx.buf;
            unsigned n;
            rv = zl_body(p, s->rx.n, &n);
            if (rv != ZOIB_OK || (p[0] & ~ZL_ERROR) != (service | ZL_REPLY) || p[1] != s->seq) {
                continue;
            }
            if (p[0] & ZL_ERROR) {
                if (n != 4) {
                    return ZOIB_EBADMSG;
                }
                unsigned code = get16(p + 2);
                if (!code) {
                    return ZOIB_EBADMSG;
                }
                if (refused) {
                    *refused = true;
                }
                return (zoib_result)code;
            }
            if (out) {
                *out = (struct reply){ p + 2, n - 2 };
            } else if (n != 2) {
                return ZOIB_EBADMSG;
            }
            return ZOIB_OK;
        }
    }
    *local_timeout = true;
    return ZOIB_ETIMEDOUT;
}

static zoib_result exchange(zoib_session *s, unsigned service, unsigned version, unsigned op,
                            const void *args, unsigned size, struct reply *out, bool *refused,
                            unsigned attempts, bool versioned)
{
    if (refused) {
        *refused = false;
    }
    if (!s || service > ZL_SERVICE_MASK || version > UINT8_MAX || op > UINT8_MAX ||
        size > ZL_MAX_PAYLOAD - 2 || (size && !args)) {
        return ZOIB_EINVAL;
    }
    s->seq = s->seq % 255 + 1;
    uint8_t body[ZL_MAX_BODY] = { service, s->seq }, wire[ZL_MAX_WIRE];
    unsigned header = 2;
    if (versioned) body[header++] = version;
    body[header++] = op;
    if (size) {
        memcpy(body + header, args, size);
    }
    unsigned length;
    zoib_result rv = zl_frame(wire, body, size + header, &length);
    if (rv != ZOIB_OK) {
        return rv;
    }
    for (unsigned attempt = 0; attempt < attempts; ++attempt) {
        rv = send_once(s, wire, length);
        if (rv != ZOIB_OK) {
            return rv;
        }
        bool local_timeout = false;
        rv = wait_reply(s, service, out, &local_timeout, refused);
        if (!local_timeout) {
            return rv;
        }
    }
    return ZOIB_ETIMEDOUT;
}

zoib_result request_stats(zoib_session *s, unsigned service, unsigned op, struct reply *out, bool *refused)
{
    return exchange(s, service, 0, op, NULL, 0, out, refused, s ? s->attempts : 0, false);
}

zoib_result request_with_origin(zoib_session *s, unsigned service, unsigned version, unsigned op,
                                const void *args, unsigned size, struct reply *out, bool *refused)
{
    return exchange(s, service, version, op, args, size, out, refused, s ? s->attempts : 0, true);
}

zoib_result request_once(zoib_session *s, unsigned service, unsigned version, unsigned op,
                         const void *args, unsigned size)
{
    return exchange(s, service, version, op, args, size, NULL, NULL, 1, true);
}
