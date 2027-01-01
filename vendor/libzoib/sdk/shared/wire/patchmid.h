/* PATCHMID v3 over Z2, independent of the on-box PATCH table ABI.
 * Requests are [version, op, args...]; integers are little-endian.
 * Only EDIT, COMMIT and STATUS replies use [DONE] or [PENDING, ticket:u32].
 * Other success replies are raw data; failures use the shared Z2 error.
 * TYPES takes the previous page ticket (0 initially) and adds a more byte
 * (0 or 1) to the snapshot header for each page of complete records. */
#ifndef ZPM_PROTOCOL_H
#define ZPM_PROTOCOL_H
#include "zchunk.h"
#include "zint.h"
#define ZPM_SERVICE 0x32
#define ZPM_PROTO 3
#define ZPM_DONE 0
#define ZPM_PENDING 1
#define ZPM_IMAGE_BYTES 32768u
#define ZPM_MIN_BYTES 32u
#define FRAGMENT ZTRANSFER_FRAGMENT

enum op {
    SNAPSHOT, READ, FETCH, BEGIN, DATA, BLOCK, COMMIT, STATUS,
    PARAMS, INSPECT, SET, COMPARE_SET, TYPES, GRAPH, REVISION, EDIT,
    OBSERVE = 17, GUARDED_SET, FEATURES, SAMPLE_CV,
    METER, CHECKED_SET
};
#define ZPM_OBSERVE_DSP 1 /* optional request byte: append meter u16 and block cycles u32 */
/* OBSERVE walks the same order as PARAMS before address sorting. A cable
 * occupies four bytes in the native fingerprint even though it travels as u16. */
#define ZPM_VALUES_SEED 2166136261u
static inline uint32_t zpm_hash_value(uint32_t hash, uint32_t value, int cable)
{
    for (unsigned i = 0; i < (cable ? 4u : 2u); ++i) {
        hash = (hash ^ (value & 255u)) * 16777619u;
        value >>= 8;
    }
    return hash;
}

/* Type codes are u16le; sizes below exclude labels and optional fields. */
#define ZPM_TYPE_SIZE 3u
#define ZPM_OPTIONS 8u /* option bytes in node and EDIT records */
#define ZPM_NODE_SIZE 18u /* includes node tag */
#define ZPM_EDIT_CODE_OFFSET 11u /* relative to arguments after the EDIT opcode */
#define ZPM_EDIT_SIZE 22u /* optional trailing colour u8 or CONNECT strength u16 */
#define ZPM_FEATURE_COLOR 1u
#define ZPM_FEATURE_STRENGTH 2u
#define ZPM_FEATURE_CV 4u
#define ZPM_FEATURE_METER 8u
#define ZPM_FEATURE_CHECKED_SET 16u
/* METER: u16 poll tag (varies across short-lived sessions); reply
 * slot:u32, jack_screen:u8, meter:u16, cycles:u32. No graph snapshot.
 * CHECKED_SET: slot,revision,values (3 x u32), expected,value (2 x u16),
 * then one or two ports. Reply echoes ports, value:u16, new values:u32. */
#define ZPM_NODE 1
#define ZPM_JACK 2
#define ZPM_WIRE 3
#define ZPM_INSERT 0
#define ZPM_DELETE 1
#define ZPM_MOVE 2
#define ZPM_CONFIGURE 3
#define ZPM_CONNECT 4
#define ZPM_DISCONNECT 5
#endif
