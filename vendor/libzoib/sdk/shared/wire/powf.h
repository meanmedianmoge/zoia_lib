#ifndef ZPOWF_PROTOCOL_H
#define ZPOWF_PROTOCOL_H

/* Read-only powf cache statistics. Request: [ZPOWF_STATS]. Reply, u32 LE:
 * blocks hits misses overflows bypass.
 * blocks counts audio blocks since install. hits and misses count audio
 * calls that had a slot. overflows counts audio calls beyond the last
 * slot, bypass audio calls with y = +-0, x <= 0 or a non-finite argument.
 * Calls outside the audio interrupt level are not counted. */
#define ZPOWF_SERVICE 0x3c
#define ZPOWF_STATS 1
#define ZPOWF_REPLY 20u

#endif
