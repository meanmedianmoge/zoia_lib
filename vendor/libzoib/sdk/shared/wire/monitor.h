/* MONITOR wire protocol, independent of the MIDI and INSTALL table versions.
 * Requests are [version, op, args...] with 0..87 argument bytes. Validate
 * before effects: missing version returns ZOIB_EINVAL, wrong version
 * ZOIB_EVERSION even without an op, missing op ZOIB_EINVAL, unknown op
 * ZOIB_ENOTSUP, and bad arguments ZOIB_EINVAL. Success replies below are
 * raw payloads. All integers are little-endian. */
#ifndef ZMON_PROTOCOL_H
#define ZMON_PROTOCOL_H

#define ZMON_SERVICE        1
#define ZMON_PROTO          4
#define ZMON_PING           1   /* Echo only args. */
#define ZMON_STATUS         2   /* No args -> STATUS record. */
#define ZMON_ACTIVE         4   /* Zero-based u32 index -> page of ACTIVE records. */
#define ZMON_DATA           6   /* Encoded u16 offset, 1..80 bytes -> empty ACK. */
#define ZMON_CHUNK          7   /* File offset:u32, raw length:u16, file CRC32:u32. */
#define ZMON_FIND           9   /* Canonical padded name[8] -> one ACTIVE record or empty. */
#define ZMON_RESET         10   /* Key:u32 -> empty ACK when scheduled. Never resend. */
#define ZMON_RESET_STATE   11   /* No args -> empty ACK on fresh boot; error on abort. */
#define ZMON_RESET_KEY     0x54455352u /* "RSET" LE, guards against accidental dispatch. */

/* STATUS: ASCII firmware version[4] at 0, build ID[16] at 4, base SHA-256[32]
 * at 20, then six u32: runtime Adler-32 at 52, fixed half-open arena start
 * and end at 56 and 60, and frame, error and drop counts at 64, 68 and 72. */
#define ZMON_STATUS_BYTES   76

/* ACTIVE records: name[8], kind[8], base:u32, RAM extent incl. BSS:u32,
 * original ZPK Adler-32:u32, original whole-file CRC32:u32. Pages are raw
 * concatenations of complete records limited by the frame payload, empty
 * when no records remain. FIND returns an empty success only for absence. */
#define ZMON_ACTIVE_BYTES   32

/* CHUNK takes exactly 10 argument bytes. The reply is empty for more
 * data, or one action byte followed by an ACTIVE record on completion. */
#define ZMON_DELIVERY_BYTES 33
#define ZMON_LOADED         1
#define ZMON_REPLACED       2
#define ZMON_UNCHANGED      3

#endif
