/* Stock firmware CCs bypass framing, acknowledgements and retries. */
#include "internal.h"

static int valid_key(unsigned key) { return key < 44 || (key >= 124 && key <= 127); }

static zoib_result cc(zoib_session *s, unsigned channel, unsigned controller, unsigned value)
{
    if (!s || channel < 1 || channel > 16) {
        return ZOIB_EINVAL;
    }
    uint8_t bytes[] = { 0xb0 | (channel - 1), controller, value };
    return send_once(s, bytes, sizeof bytes);
}

zoib_result zoib_panel_key(zoib_session *s, unsigned channel, unsigned key, int down)
{
    if (!valid_key(key) || (down != 0 && down != 1)) {
        return ZOIB_EINVAL;
    }
    return cc(s, channel, down ? 61 : 62, key);
}

zoib_result zoib_panel_press(zoib_session *s, unsigned channel, const uint8_t *keys, size_t count)
{
    if (!keys || !count || count > 48 || !s || channel < 1 || channel > 16) {
        return ZOIB_EINVAL;
    }
    for (size_t i = 0; i < count; ++i) {
        if (!valid_key(keys[i]) || memchr(keys, keys[i], i)) {
            return ZOIB_EINVAL;
        }
    }
    size_t attempted = 0;
    zoib_result rv = ZOIB_OK;
    while (attempted < count && rv == ZOIB_OK) {
        if (attempted) {
            rv = session_delay_ms(s, 20);
        }
        if (rv == ZOIB_OK) {
            rv = zoib_panel_key(s, channel, keys[attempted], 1);
            ++attempted;
        }
    }
    if (rv == ZOIB_OK) {
        rv = session_delay_ms(s, 110);
    }
    /* Even a failed send may have reached the pedal. */
    while (attempted) {
        zoib_result release = zoib_panel_key(s, channel, keys[--attempted], 0);
        if (rv == ZOIB_OK) {
            rv = release;
        }
    }
    return rv;
}

zoib_result zoib_panel_turn(zoib_session *s, unsigned channel, int detents)
{
    if (!s || channel < 1 || channel > 16 || detents < -64 || detents > 63) {
        return ZOIB_EINVAL;
    }
    return detents ? cc(s, channel, 63, detents + 64) : ZOIB_OK;
}

zoib_result zoib_panel_bypass(zoib_session *s, unsigned channel, int mode)
{
    static const uint8_t values[] = { [ZOIB_BYPASS] = 0, [ZOIB_ENGAGE] = 127, [ZOIB_TOGGLE] = 64 };
    if ((unsigned)mode >= sizeof values) {
        return ZOIB_EINVAL;
    }
    return cc(s, channel, 60, values[mode]);
}
