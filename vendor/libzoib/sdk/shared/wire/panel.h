#ifndef ZPANEL_PROTOCOL_H
#define ZPANEL_PROTOCOL_H

/* Read-only panel service. Request: [ZPANEL_PROTO, view, offset:u8, length:u8].
 * Length is 1..ZPANEL_MAX; the entire range must fit within the selected view.
 * Success returns exactly length raw bytes; failures use Z2 common errors.
 */
#define ZPANEL_SERVICE 0x13
#define ZPANEL_PROTO 2
#define ZPANEL_LEDS 1
#define ZPANEL_HANDLERS 2
#define ZPANEL_DISPLAY 3
#define ZPANEL_MAX 89
#define ZPANEL_LED_BYTES 90
#define ZPANEL_HANDLER_BYTES 16
#define ZPANEL_DISPLAY_BYTES 114

/* SCREEN: [proto, op, optional cursor:u32] -> [position:u32, available:u16,
 * bytes...]. Attach or resume after loss at the latest screen base. The
 * count includes this page and ends on a complete [cmd:u8, len:u8, data]
 * boundary. Integers LE. Opcodes 4 and 5 were experimental trace formats. */
#define ZPANEL_SCREEN 6
#define ZPANEL_HISTORY 4096u
#define ZPANEL_PAGE_HEADER 6u
#define ZPANEL_PAGE (ZPANEL_MAX - ZPANEL_PAGE_HEADER)

/* A complete redraw or the beginning of a multipart screen. */
static inline int zpanel_base(unsigned cmd, unsigned n)
{
    switch (cmd) {
    case 0x00: case 0x12: return !n;
    case 0x01: return n == 38;
    case 0x07: return n == 112;
    case 0x0f: return n != 0;
    case 0x13: case 0x1d: return n == 52;
    case 0x15: return n == 33;
    case 0x17: return n == 16;
    case 0x1b: return n == 41;
    case 0x1f: return n == 40;
    case 0x21: case 0x2b: return n == 26;
    case 0x23: return n == 35;
    default: return 0;
    }
}

#endif
