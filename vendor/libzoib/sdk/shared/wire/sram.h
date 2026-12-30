#ifndef ZSRAM_PROTOCOL_H
#define ZSRAM_PROTOCOL_H

/* Read-only SRAM statistics. Request: [ZSRAM_STATS]. Reply, integers LE:
 * applied:u8 spilled:u32, then per added range in search order:
 * index:i8 usable:u32 live:u32 largest:u32 served:u32.
 * applied holds ZSRAM_RANGE(n), ZSRAM_HOOK and ZSRAM_JACK for the parts
 * that zoib_init applied. index is -1 for a range that is not installed.
 * spilled counts kind 1 requests that no added heap could serve. */
#define ZSRAM_SERVICE 0x3b
#define ZSRAM_STATS 1
#define ZSRAM_RANGE(n) (1u << (n))
#define ZSRAM_HOOK 0x40u
#define ZSRAM_JACK 0x80u
#define ZSRAM_HEADER 5u
#define ZSRAM_RANGE_BYTES 17u

#endif
