#ifndef ZOIB_DISPLAY_H
#define ZOIB_DISPLAY_H

#include "zoib.h"
#include "wire/panel.h"
#include <stdbool.h>

struct display_cursor {
    bool active;
    uint32_t next;
};

struct display_batch {
    unsigned size;
    enum { DISPLAY_CHANGES, DISPLAY_SNAPSHOT, DISPLAY_GAP } kind;
    uint8_t bytes[ZPANEL_HISTORY];
};

/* The PIC prefetches into a sixteen-row cache. Tag each slot so eviction
 * cannot silently substitute a different label for the selected item. */
struct display_row {
    unsigned index;
    bool valid;
    char label[21];
};
struct display_menu {
    struct display_row rows[16];
    char title[25];
    unsigned count, style, cursor;
    bool selected;
};

struct display_screen {
    enum {
        SCREEN_UNSYNCED, SCREEN_UNKNOWN, SCREEN_BLANK, SCREEN_GRID, SCREEN_CONNECTION,
        SCREEN_POPUP, SCREEN_SLIDER, SCREEN_SCOPE, SCREEN_PROMPT, SCREEN_EDIT, SCREEN_LIST
    } kind;
    union {
        struct display_menu menu;
        struct { char name[17], title[17], preset[4], page[4], footer[16]; } grid;
        struct { char from[33], output[17], to[33], input[17], value[17]; } cable;
        char message[256];
        struct { char title[17], subtitle[17], value[17], page[4]; unsigned flags, knob, cv; } slider;
        struct { char title[17], subtitle[17]; unsigned mode; } scope;
        struct { char prompt[17], value[17]; unsigned cursor; } edit;
    };
};

struct zoib_display {
    zoib_session *session;
    struct display_cursor cursor;
    struct display_screen screen;
};

zoib_result display_read(zoib_session *, struct display_cursor *, struct display_batch *);
zoib_result display_ready(const struct display_screen *);
unsigned display_top(const struct display_menu *);
const char *display_label(const struct display_menu *, unsigned index);
#endif
