/* Host client for bounded, read-only panel views. */
#include "internal.h"
#include "display.h"

zoib_result display_read(zoib_session *s, struct display_cursor *c, struct display_batch *out)
{
    out->size = 0;
    out->kind = DISPLAY_CHANGES;
    uint32_t pos = c->next;
    unsigned used = 0, total = 0;
    do {
        uint8_t cursor[4];
        put32(cursor, pos);
        bool attach = !c->active && !used;
        struct reply r;
        bool refused;
        zoib_result rc = request_with_origin(s, ZPANEL_SERVICE, ZPANEL_PROTO, ZPANEL_SCREEN,
                                             cursor, attach ? 0 : sizeof cursor, &r, &refused);
        /* Older PANEL rejects unknown two-byte requests as EINVAL. Do not
         * translate a local failure or a refusal halfway through a batch. */
        if (attach && refused && rc == ZOIB_EINVAL) return ZOIB_ENOTSUP;
        if (rc != ZOIB_OK) return rc;
        if (r.size < ZPANEL_PAGE_HEADER) return ZOIB_EBADMSG;
        uint32_t start = get32(r.data);
        unsigned available = get16(r.data + 4);
        if (available > ZPANEL_HISTORY || r.size != ZPANEL_PAGE_HEADER + smaller(available, ZPANEL_PAGE)) {
            return ZOIB_EBADMSG;
        }
        /* Freeze the first reply's extent. New commands belong to the next
         * poll, even if they arrive in the last fragment of this one. */
        if (!used) {
            total = available;
            if (!attach && start != pos) out->kind = DISPLAY_GAP;
        } else if (start != pos) {
            return ZOIB_EBUSY; /* Overrun: retry from the last committed cursor. */
        }
        if (available < total - used) return ZOIB_EBADMSG;
        unsigned n = smaller(total - used, ZPANEL_PAGE);
        memcpy(out->bytes + used, r.data + ZPANEL_PAGE_HEADER, n);
        used += n;
        pos = start + n;
    } while (used < total);

    for (unsigned i = 0; i < total;) {
        if (total - i < 2 || total - i - 2 < out->bytes[i + 1]) return ZOIB_EBADMSG;
        i += 2u + out->bytes[i + 1];
    }
    if (!c->active) {
        out->kind = total && zpanel_base(out->bytes[0], out->bytes[1]) ? DISPLAY_SNAPSHOT : DISPLAY_GAP;
    }
    out->size = total;
    *c = (struct display_cursor){ .active = true, .next = pos };
    return ZOIB_OK;
}

static zoib_result read_view(zoib_session *s, unsigned id, uint8_t *dst, unsigned length)
{
    for (unsigned offset = 0; offset < length; offset += ZPANEL_MAX) {
        unsigned n = smaller(length - offset, ZPANEL_MAX);
        uint8_t args[] = { (uint8_t)offset, (uint8_t)n };
        struct reply r;
        zoib_result rc = request(s, ZPANEL_SERVICE, ZPANEL_PROTO, id, args, sizeof args, &r);
        if (rc != ZOIB_OK) return rc;
        if (r.size != n) return ZOIB_EBADMSG;
        memcpy(dst + offset, r.data, n);
    }
    return ZOIB_OK;
}

zoib_result zoib_panel_snapshot(zoib_session *s, struct zoib_panel_state *out)
{
    if (!s || !out) return ZOIB_EINVAL;
    struct zoib_status status;
    zoib_result rc = zoib_status(s, &status);
    if (rc != ZOIB_OK) return rc;

    uint8_t leds[ZPANEL_LED_BYTES], handlers[ZPANEL_HANDLER_BYTES];
    rc = read_view(s, ZPANEL_LEDS, leds, sizeof leds);
    if (rc != ZOIB_OK) return rc;
    rc = read_view(s, ZPANEL_HANDLERS, handlers, sizeof handlers);
    if (rc != ZOIB_OK) return rc;

    out->version = status.version;
    out->mode = get16(leds);
    for (unsigned i = 0; i < sizeof out->leds / sizeof out->leds[0]; ++i) {
        out->leds[i].code = leds[2 + 2*i];
        out->leds[i].level = leds[3 + 2*i];
    }
    for (unsigned i = 0; i < sizeof out->handlers / sizeof out->handlers[0]; ++i) {
        out->handlers[i] = get32(handlers + 4*i);
    }
    return ZOIB_OK;
}
