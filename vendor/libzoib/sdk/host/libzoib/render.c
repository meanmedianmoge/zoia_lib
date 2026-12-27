/* Approximate the settled OLED image. One byte per monochrome pixel. */
#include "display.h"
#include <string.h>

/* Printable ASCII. Five columns per glyph, top pixel in the low bit. */
static const uint8_t font[95][5] = {
    {0}, {0,0,95,0,0}, {0,7,0,7,0}, {20,127,20,127,20},
    {36,42,127,42,18}, {35,19,8,100,98}, {54,73,86,32,80}, {0,0,7,0,0},
    {0,28,34,65,0}, {0,65,34,28,0}, {20,8,62,8,20}, {8,8,62,8,8},
    {0,80,48,0,0}, {8,8,8,8,8}, {0,96,96,0,0}, {32,16,8,4,2},
    /* 0..9 */
    {62,81,73,69,62}, {0,66,127,64,0}, {98,81,73,73,70}, {34,65,73,73,54},
    {24,20,18,127,16}, {39,69,69,69,57}, {60,74,73,73,48}, {1,113,9,5,3},
    {54,73,73,73,54}, {6,73,73,41,30}, {0,54,54,0,0}, {0,86,54,0,0},
    {8,20,34,65,0}, {20,20,20,20,20}, {0,65,34,20,8}, {2,1,81,9,6},
    /* @ A..Z */
    {62,65,93,85,30}, {126,9,9,9,126}, {127,73,73,73,54}, {62,65,65,65,34},
    {127,65,65,34,28}, {127,73,73,73,65}, {127,9,9,9,1}, {62,65,73,73,122},
    {127,8,8,8,127}, {0,65,127,65,0}, {32,64,65,63,1}, {127,8,20,34,65},
    {127,64,64,64,64}, {127,2,12,2,127}, {127,4,8,16,127}, {62,65,65,65,62},
    {127,9,9,9,6}, {62,65,81,33,94}, {127,9,25,41,70}, {38,73,73,73,50},
    {1,1,127,1,1}, {63,64,64,64,63}, {31,32,64,32,31}, {63,64,56,64,63},
    {99,20,8,20,99}, {3,4,120,4,3}, {97,81,73,69,67}, {0,127,65,65,0},
    {2,4,8,16,32}, {0,65,65,127,0}, {4,2,1,2,4}, {64,64,64,64,64},
    /* ` a..z */
    {0,1,2,0,0}, {32,84,84,84,120}, {127,72,68,68,56}, {56,68,68,68,40},
    {56,68,68,72,127}, {56,84,84,84,24}, {8,126,9,1,2}, {12,82,82,82,62},
    {127,8,4,4,120}, {0,68,125,64,0}, {32,64,68,61,0}, {127,16,40,68,0},
    {0,65,127,64,0}, {124,4,120,4,120}, {124,8,4,4,120}, {56,68,68,68,56},
    {124,20,20,20,8}, {8,20,20,24,124}, {124,8,4,4,8}, {72,84,84,84,36},
    {4,63,68,64,32}, {60,64,64,32,124}, {28,32,64,32,28}, {60,64,48,64,60},
    {68,40,16,40,68}, {12,80,80,80,60}, {68,100,84,76,68}, {8,54,65,65,0},
    {0,0,127,0,0}, {0,65,65,54,8}, {8,4,8,16,8}
};

typedef uint8_t (*frame)[128];

static void dot(frame f, int x, int y, int invert)
{
    if ((unsigned)x >= 128 || (unsigned)y >= 64) return;
    if (invert) f[y][x] ^= 1;
    else f[y][x] = 1;
}

static void rule(frame f, int x, int y, int width)
{
    for (int i = 0; i < width; ++i) dot(f, x + i, y, 0);
}

static void vertical(frame f, int x, int y, int height)
{
    for (int i = 0; i < height; ++i) dot(f, x, y + i, 0);
}

static void label(frame f, int x, int y, const char *s, int scale)
{
    for (; *s && x < 128; ++s, x += 6 * scale) {
        unsigned c = (unsigned char)*s;
        if (c < 32 || c > 126) c = '?';
        const uint8_t *g = font[c - 32];
        for (int i = 0; i < 5 * scale; ++i) {
            for (int j = 0; j < 7 * scale; ++j) {
                if (g[i / scale] & (1 << (j / scale))) dot(f, x + i, y + j, 0);
            }
        }
    }
}

static void center(frame f, int x, int y, const char *s, int scale)
{
    int left = x - 3 * scale * (int)strlen(s);
    label(f, left < 0 ? 0 : left, y, s, scale);
}

static int page(frame f, const char *name)
{
    int w = 6 * (int)strlen(name) + 4;
    label(f, 2, 2, name, 1);
    rule(f, 0, 0, w); rule(f, 0, 10, w);
    vertical(f, 0, 1, 9); vertical(f, w - 1, 1, 9);
    return w;
}

static void list(frame f, const struct display_menu *m)
{
    center(f, 64, 0, m->title, 1);
    rule(f, 0, 8, 128);
    unsigned first = display_top(m);
    for (unsigned i = 0; i < 4 && first + i < m->count; ++i) {
        const char *row = display_label(m, first + i);
        int y = 16 + 13 * i;
        label(f, 8, y, row, 1);
        if (first + i != m->cursor) continue;
        for (int j = 0; j < 8; ++j) rule(f, j < 4 ? j : 7 - j, y + j, 2);
        const char *colon = strchr(row, ':');
        if (m->style == 1 && colon) {
            for (int x = 8 + 6 * (int)(colon + 1 - row); x < 128; ++x) {
                for (int j = -3; j <= 10; ++j) dot(f, x, y + j, 1);
            }
        }
    }
}

typedef char line[22]; /* Up to 21 small glyphs across the OLED. */

static int wrap(const char *s, line *lines, int limit, size_t width)
{
    int count = 0;
    while (*s && count < limit) {
        memset(lines[count], 0, sizeof(line));
        size_t n = strcspn(s, "\n");
        if (n > width) {
            n = width;
            while (n && s[n] != ' ') --n;
            if (!n) {
                n = width - 1;
                lines[count][n] = '-';
            }
        }
        memcpy(lines[count++], s, n);
        s += n;
        while (*s == ' ') ++s;
        if (*s == '\n') ++s;
    }
    return count;
}

static void popup(frame f, const char *s)
{
    line lines[8];
    int count = wrap(s, lines, 8, 21);
    for (int i = 0; i < count; ++i) center(f, 64, 32 - 4 * count + 8 * i, lines[i], 1);
}

static void endpoint(frame f, int right, const char *name, const char *jack)
{
    /* Reserve space for the port, including the channel suffix. */
    line ports[3], names[5];
    int np = wrap(jack, ports, 3, 9);
    int nn = wrap(name, names, 5 - np, 9);
    for (int i = 0; i < nn + np; ++i) {
        const char *s = i < nn ? names[i] : ports[i - nn];
        int y = i * 8 + (i >= nn && nn > 1 ? 4 : 0);
        label(f, right ? 128 - 6 * (int)strlen(s) : 0, y, s, 1);
    }
}

static void grid_name(frame f, const char *s)
{
    line lines[3];
    int n = wrap(s, lines, 3, 6);
    if (n <= 2) {
        for (int i = 0; i < n; ++i) label(f, 49, (n == 1 ? 23 : 15) + 18 * i, lines[i], 2);
    } else {
        n = wrap(s, lines, 3, 13);
        for (int i = 0; i < n; ++i) label(f, 49, 32 - 4 * n + 8 * i, lines[i], 1);
    }
}

static void edit_line(frame f, const char *s, int y, unsigned cursor)
{
    unsigned n = strlen(s);
    int advance = n == 16 && cursor == n ? 7 : 8;
    int x = 64 - advance * (int)(n + (cursor == n)) / 2;
    for (unsigned i = 0; i < n; ++i) label(f, x + 1 + advance * (int)i, y, (char[]){s[i], 0}, 1);
    if (cursor <= n) rule(f, x + advance * (int)cursor, y + 8, advance);
}

zoib_result zoib_display_frame(const zoib_display *d, struct zoib_frame *out)
{
    if (!d || !out) return ZOIB_EINVAL;
    const struct display_screen *s = &d->screen;
    zoib_result rc = display_ready(s);
    if (rc != ZOIB_OK) return rc;
    memset(out, 0, sizeof *out);
    frame f = out->pixels;
    switch (s->kind) {
    case SCREEN_LIST: list(f, &s->menu); break;
    case SCREEN_BLANK: break;
    case SCREEN_GRID: {
        int digits = (int)strlen(s->grid.preset), scale = digits > 2 ? 2 : 4;
        label(f, 48 - 6 * digits * scale, 33 - 7 * scale / 2, s->grid.preset, scale);
        grid_name(f, s->grid.name);
        if (*s->grid.page) {
            int w = page(f, s->grid.page);
            label(f, w + 4, 2, s->grid.title, 1);
        }
        label(f, 0, 56, s->grid.footer, 1);
        break;
    }
    case SCREEN_CONNECTION:
        endpoint(f, 0, s->cable.from, s->cable.output);
        endpoint(f, 1, s->cable.to, s->cable.input);
        rule(f, 60, 7, 8); rule(f, 60, 8, 8);
        vertical(f, 65, 5, 6); vertical(f, 66, 6, 4);
        center(f, 64, 44, s->cable.value, strlen(s->cable.value) <= 10 ? 2 : 1);
        break;
    case SCREEN_POPUP: popup(f, s->message); break;
    case SCREEN_SLIDER: {
        int w = page(f, s->slider.page);
        int left = 64 - 3 * (int)strlen(s->slider.title);
        label(f, left > w ? left : w + 1, 0, s->slider.title, 1);
        center(f, 64, 9, s->slider.subtitle, 1);
        int large = strlen(s->slider.value) <= 10;
        center(f, 64, large ? 22 : 24, s->slider.value, large ? 2 : 1);
        rule(f, 0, 48, 128);
        vertical(f, 3, 46, 6); vertical(f, 124, 46, 6);
        vertical(f, 3 + 121 * s->slider.knob / 255, 43, 12);
        if (s->slider.flags & 2) {
            int x = 3 + 121 * s->slider.cv / 255;
            rule(f, x - 1, 45, 3); rule(f, x - 1, 51, 3);
            for (int d = -1; d <= 1; d += 2) {
                vertical(f, x + d * 3, 47, 3);
                dot(f, x + d * 2, 46, 0); dot(f, x + d * 2, 50, 0);
            }
        }
        if (s->slider.flags & 1) {
            vertical(f, 64, 46, 6);
            label(f, 0, 56, "-1", 1);
            label(f, 62, 56, "0", 1);
        } else label(f, 0, 56, "0", 1);
        label(f, 122, 56, "1", 1);
        break;
    }
    case SCREEN_SCOPE: /* Samples and live meters are not in PANEL history. */
        center(f, 64, 0, s->scope.title, 1);
        center(f, 64, 9, s->scope.subtitle, 1);
        if (!s->scope.mode) {
            label(f, 0, 0, "1", 1);
            label(f, 0, 28, "0", 1);
            label(f, 0, 56, "-1", 1);
        }
        break;
    case SCREEN_EDIT: {
        edit_line(f, s->edit.prompt, 2, 255);
        edit_line(f, s->edit.value, 14, s->edit.cursor);
        break;
    }
    default: return ZOIB_ENOTSUP;
    }
    return ZOIB_OK;
}
