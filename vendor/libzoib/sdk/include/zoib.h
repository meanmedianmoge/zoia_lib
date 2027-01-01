/* ZoiB host SDK. For pedal commands, open a MIDI port and supply the I/O
 * and timing callbacks below. The library handles framing and replies.
 * Asset compilation is local and needs no MIDI session.
 *
 * Calls are synchronous on the caller's thread. Use one session per
 * stream, serialize access and avoid reentering it from callbacks.
 * zoib_result is ZOIB_OK (0) or a positive code from zoib_result.h.
 * Outputs are valid on success only, except for SD transfer counts.
 * Sizes and capacities are in bytes. Supply all pointers unless marked
 * optional. Context pointers may be NULL.
 */
#ifndef ZOIB_CONTROL_H
#define ZOIB_CONTROL_H
#include <stddef.h>
#include <stdint.h>
#include "zoib_result.h"
#include "zfid.h"

#ifdef __cplusplus
extern "C" {
#endif
#define ZOIB_API __attribute__((visibility("default")))

/* Common: host ABI, MIDI session and errors
 * ======================================================================== */

/* Check zoib_abi_version() == ZOIB_ABI_VERSION before passing records.
 * This is the host C ABI, independent of the firmware and MIDI protocol. */
#define ZOIB_ABI_VERSION 5u
ZOIB_API unsigned zoib_abi_version(void);

/* Record text is inline, NUL terminated, never truncated by the client.
 * Copying a record copies its strings. Wire fields retain their own limits. */
typedef struct { char text[64]; } zoib_string;

/* Creating a handle does not check the connection or package availability.
 * SD, patch and display handles borrow the session. Destroy these before
 * destroying the session, then close the port. Destroy calls accept NULL.
 * Start over with fresh handles after a reboot or reconnect. */
typedef struct zoib_session zoib_session;

/* All four callbacks are required. The session copies this table and passes
 * context to each callback. Keep the context alive until zoib_destroy.
 * Use the supplied buffers only for the duration of the callback.
 *
 * send: send the bytes as supplied, including any SysEx framing. Return
 * ZOIB_OK only after accepting the entire buffer.
 * receive: return as soon as you have data. On ZOIB_OK set *received to
 * 1..capacity. Return ZOIB_ETIMEDOUT if nothing arrived within timeout_ms,
 * ZOIB_EIO on EOF or disconnect. No need to assemble complete messages.
 * Unrelated MIDI is consumed and discarded.
 * monotonic_ms: write the current monotonic time in milliseconds to *out.
 * delay_ms: wait for the requested number of milliseconds before returning. */
struct zoib_io {
    void *context;
    zoib_result (*send)(void *, const uint8_t *, size_t);
    zoib_result (*receive)(void *, uint8_t *, size_t capacity, unsigned timeout_ms,
                           size_t *received);
    zoib_result (*monotonic_ms)(void *, uint64_t *out);
    zoib_result (*delay_ms)(void *, unsigned ms);
};

/* Both numbers must be nonzero. timeout_ms covers one reply, including
 * all its fragments, not the whole operation. attempts includes the first
 * send. Requests that allow retries reuse the same request on a local
 * receive timeout. A failed send or error reply stops the attempt.
 * After a lost reply check whether a write took effect before repeating it.
 *
 * For example, given a pointer io to your struct zoib_io:
 *
 *     zoib_session *s = NULL;
 *     zoib_result rc = zoib_create(io, 500, 5, &s);
 *     if (rc == ZOIB_OK)
 *         rc = zoib_ping(s);
 *     zoib_destroy(s);
 */
ZOIB_API zoib_result zoib_create(const struct zoib_io *, unsigned timeout_ms, unsigned attempts,
                                 zoib_session **out);
ZOIB_API void zoib_destroy(zoib_session *);

/* Static text. Keep the number too: unknown pedal errors pass through. */
ZOIB_API const char *zoib_strerror(zoib_result error);


/* MONITOR: ping, status and packages
 * ======================================================================== */

/* Ping checks the echo, not the availability of other services.
 * ZOIB_ENOSERVICE means a service isn't registered on the box;
 * ZOIB_EVERSION means the two ends disagree on its protocol. */
ZOIB_API zoib_result zoib_ping(zoib_session *);

/* Save the patch and let card operations finish first. Reboot interrupts
 * audio and discards unsaved edits and RAM-only installs. Sends one reset
 * request regardless of attempts. After acknowledgement, polls reset state
 * for about 30 seconds at most. SD activity can veto the reset (ZOIB_EBUSY).
 * After a timeout, check the pedal before sending another reset. */
ZOIB_API zoib_result zoib_reset(zoib_session *);

/* name identifies the package, not its filename. kind is descriptive.
 * build_id must match the resident build. size is the file size, image_size
 * the space in RAM including BSS. checksum is the ZPK Adler-32 (excluding its
 * own field), crc the CRC-32 of the entire file. fixups and hooks are counts. */
struct zoib_package_info {
    zoib_string name, kind;
    uint8_t build_id[16];
    uint32_t size, image_size, checksum, crc, fixups, hooks;
};
struct zoib_live_package {
    zoib_string name, kind;
    uint32_t base, size; /* address on the pedal and image size, not file size */
    uint32_t checksum, crc; /* original ZPK fingerprints, not live RAM checksums */
};
/* version is the stock firmware version, e.g. "0541". base_sha256 is
 * the stock image digest, build_id identifies the resident build.
 * runtime_checksum covers the fixed part of the SD bootloader in RAM.
 * [arena_start, arena_end) is the package arena, not the free space in it.
 * frames, errors and drops count MIDI requests, malformed frames and
 * replies dropped for lack of transmit space, not audio glitches. */
struct zoib_status {
    zoib_string version;
    uint8_t build_id[16], base_sha256[32];
    uint32_t runtime_checksum, arena_start, arena_end, frames, errors, drops;
};
ZOIB_API zoib_result zoib_status(zoib_session *, struct zoib_status *);

/* Read and validate the whole inventory before the first visit. One call
 * per active package, in the order reported by the box. Not an SD listing. */
typedef zoib_result (*zoib_package_fn)(void *, const struct zoib_live_package *);
ZOIB_API zoib_result zoib_packages(zoib_session *, zoib_package_fn, void *);

/* Physical file and image limit; not a measure of available arena space. */
#define ZOIB_PKG_FILE_LIMIT (1024u * 1024u)
/* One complete .zpk file, borrowed for the call. Packages are executable
 * code. Only load files you trust. */
struct zoib_blob { const uint8_t *bytes; size_t size; };
enum zoib_action { ZOIB_UNCHANGED, ZOIB_LOADED, ZOIB_REPLACED };
struct zoib_install_item { enum zoib_action action; struct zoib_live_package package; };
/* Offline metadata and checksum check for ZPK v4. Host ABI 5 is unchanged.
 * A matching resident ID alone does not establish SD loader compatibility.
 * Use boot.zbx and packages from the same build. */
ZOIB_API zoib_result zoib_pkg_info(const struct zoib_blob *, struct zoib_package_info *);

struct zoib_pkg_interface {
    zoib_string name;
    uint16_t version, slots;
    int provided; /* nonzero for an export, zero for a requirement */
};
typedef zoib_result (*zoib_pkg_interface_fn)(void *, const struct zoib_pkg_interface *);
/* As above, visiting exports then requirements in file order after validation.
 * The record is borrowed for the call. NULL skips enumeration. The first
 * visitor error stops enumeration and leaves the output unchanged. */
ZOIB_API zoib_result zoib_pkg_info_with_interfaces(const struct zoib_blob *, struct zoib_package_info *,
                                                   zoib_pkg_interface_fn visit, void *context);

/* Install in RAM, not on the card. Load dependencies first. A matching
 * active package gives ZOIB_UNCHANGED without uploading the file. Otherwise
 * expect ZOIB_LOADED or ZOIB_REPLACED. All three return the active record.
 * ZOIB_ERESIDENT: package built for a different resident.
 * ZOIB_EREBOOT: can't do this replacement live. After a lost reply check
 * zoib_packages() before trying again. */
ZOIB_API zoib_result zoib_pkg_install(zoib_session *, const struct zoib_blob *,
                                      struct zoib_install_item *out);


/* METRICS: package and instance values
 * ======================================================================== */

#define ZOIB_METRIC_UINT32 1u
struct zoib_metric {
    zoib_string package, name, value; /* decimal text, signed for state and heap index */
    unsigned type;
    int instance;                     /* nonzero if module, page and cell are valid */
    unsigned module, page, cell;      /* graph node index, page and first grid cell */
    uint32_t raw;
};

/* Sample POWF and SRAM counters, then NAM and CONV outputs via PATCHMID.
 * Optional filter: case-insensitive substring of "PACKAGE.name".
 * Missing services and unmatched filters yield no rows. Samples are sequential.
 * Stop on visitor or transport error. Discard partial results on failure.
 * CONV.peak saturates at 524288 cycles. Cast raw state/index to int32_t. */
typedef zoib_result (*zoib_metric_fn)(void *, const struct zoib_metric *);
ZOIB_API zoib_result zoib_metrics(zoib_session *, const char *filter, zoib_metric_fn, void *);


/* SDMIDI: files on the SD card
 * ======================================================================== */

/* Use matching MONITOR, ZBASE and SDMIDI packages. zoib_sd_create requires
 * a session timeout of 1..500 ms. Boot with a FAT32 card inserted.
 *
 * After an idle card change, SDMIDI expects a mounted volume. If a call
 * returns ZOIB_ENOTREADY, check the card and mount it on the pedal before
 * retrying. The Load modules from SD picker can attempt a mount when idle
 * and also loads module packages. On ZOIB_EBUSY, wait for the current
 * operation to finish before retrying.
 *
 * During I/O keep the card inserted and stay out of the SD menu. Removal
 * during a transfer can leave a partial file and quarantine the shared SD
 * backend. Reboot on ZOIB_EQUARANTINED or ZOIB_EREBOOT.
 *
 * Only files in /zoib/ are accessible. Supply just the filename, e.g.
 * "ROOM.ZIR". Use 1..8 ASCII letters, digits, '-' or '_', optionally followed
 * by a dot and 1..3 more of the same. New files need an extension. Names
 * come back in uppercase. A listing may include files over the size limit. */
#define ZOIB_SD_LIMIT (16u * 1024 * 1024)
typedef struct zoib_sd zoib_sd;
ZOIB_API zoib_result zoib_sd_create(zoib_session *, zoib_sd **out);
ZOIB_API void zoib_sd_destroy(zoib_sd *);

/* One visit per file, skipping unsupported names. This isn't a snapshot:
 * you may have seen some files when a later directory read fails. */
struct zoib_file { zoib_string name; uint32_t size; };
typedef zoib_result (*zoib_file_fn)(void *, const struct zoib_file *);
ZOIB_API zoib_result zoib_sd_list(zoib_sd *, zoib_file_fn, void *);

/* Stat, get and put open and close the file for you. Stat opens for read
 * but doesn't fetch the data. The first error wins, including errors on
 * close. Only a confirmed BUSY before close starts permits a fresh close.
 * Persistent refusal gives ZOIB_EREBOOT. As with ZOIB_EQUARANTINED, reboot
 * the box. Creating a new handle won't reset the SD service. */
ZOIB_API zoib_result zoib_sd_stat(zoib_sd *, const char *name, struct zoib_file *);

/* Get the whole file. Too big for the buffer: ZOIB_ELIMIT, nothing copied.
 * Both get and put require the byte count pointer, valid even on failure.
 * The buffer may be NULL only if its capacity or size is zero.
 * On return, *received counts verified bytes copied into the buffer. */
ZOIB_API zoib_result zoib_sd_get(zoib_sd *, const char *name, void *buffer, size_t capacity,
                                 size_t *received);

/* replace=0 creates a new file (ZOIB_EEXIST if present). replace=1 creates
 * or truncates BEFORE writing. An interrupted put can leave a partial file.
 * On return, *acknowledged counts bytes in confirmed chunks, not bytes
 * safely on card. The box may have written more. */
ZOIB_API zoib_result zoib_sd_put(zoib_sd *, const char *name, const void *buffer, size_t size,
                                 int replace, size_t *acknowledged);

/* Permanently delete one writable file from /ZOIB/. No wildcards.
 * ENOENT if absent. Older SDMIDI returns ENOTSUP. After a lost reply,
 * check the card before retrying. An interruption can leave an empty file. */
ZOIB_API zoib_result zoib_sd_remove(zoib_sd *, const char *name);


/* Assets: SD files compiled on the host
 * ======================================================================== */

/* Local, no session. zoib_compile turns one complete source file into an
 * SD file of the given kind. Each kind lists its options; settings name
 * them, and omitted options get their fallback. An unknown name or a value
 * outside lo..hi gives ZOIB_EINVAL. Input over input_limit gives ZOIB_ELIMIT.
 *
 * The log holds one message per line. On success the first line is a
 * one-line summary and later lines are warnings. On failure the lines are
 * errors, possibly none. warnings and errors count those lines. */
enum zoib_asset { ZOIB_ASSET_IR, ZOIB_ASSET_NAM };

struct zoib_asset_option {
    const char *name, *unit, *help;
    double lo, hi, fallback;
    const char *const *choices;      /* NULL: a number. Else NULL-terminated; the value is an index */
};
struct zoib_asset_kind {
    const char *name, *extension;    /* "nam", "ZNA" */
    size_t input_limit;
    const struct zoib_asset_option *options;   /* terminated by a NULL name; never NULL */
};
/* NULL for an unknown kind. */
ZOIB_API const struct zoib_asset_kind *zoib_asset_kind(enum zoib_asset);

struct zoib_setting { const char *name; double value; };
struct zoib_compiled {
    zoib_result status;
    struct zoib_blob output;         /* empty unless status is ZOIB_OK */
    const char *log;                 /* one message per line, no trailing newline; never NULL */
    unsigned warnings, errors;
};
/* Local, no session. NULL only when out of memory. */
ZOIB_API struct zoib_compiled *zoib_compile(enum zoib_asset, const struct zoib_blob *src,
                                            const struct zoib_setting *settings, unsigned count);
ZOIB_API void zoib_compiled_free(struct zoib_compiled *);

/* ZOIB_ASSET_IR: cook one complete WAV file into a ZIR1 file for the
 * IR Room module. Input: integer PCM 16, 24 or 32 bit or float 32 bit,
 * 8..192 kHz, at most 30 s. Mono feeds both sides. Of more channels only
 * the first two are used. Output: 48 kHz stereo, at most 4 s, scaled to
 * unity loudness gain: a pinking filter (about -3 dB/octave) and BS.1770
 * K-weighting give the same energy, mean of both channels, as for a unit
 * impulse. The summary gives that scale factor as gain in dB.
 *
 * The noise floor rule works on 10 ms energy windows of the 48 kHz
 * response. Digital silence at the end is ignored. The floor is the median
 * level after the smoothed envelope first comes within 3 dB of it, from
 * the last quarter of the decay and refined. The knee is the first frame of
 * that floor. Only a floor at least 30 dB under the loudest window, at least
 * 250 ms long and falling at most a quarter as fast as the decay before it
 * (and at most 10 dB/s) counts. A cut or limited response ends with a 50 ms
 * fade. The summary gives the floor in dB relative to the loudest window
 * and the knee in seconds, if there is a floor.
 *
 * ZOIB_EBADMSG: malformed WAV. ZOIB_ENOTSUP: format, rate or length not
 * supported, or silent. The IR compiler writes no error lines. */

/* ZOIB_ASSET_NAM: compile one complete .nam file into a ZNA1 file for
 * the A2-Lite module. Input: a 48 kHz A2-Lite WaveNet, or a container with
 * exactly one Lite submodel. The result is always 5844 bytes. The summary
 * gives SNR and clips: they compare the fixed-point engine with the floating
 * model on a built-in probe tail that calibration does not see.
 *
 * peak-db (-18..0 dBFS, default 0) sets the expected input peak for
 * calibration and scales the verification probe by the same amount.
 * Lower values improve quiet-signal precision at the cost of headroom.
 * Playback gain is unchanged. Louder signals may clip internally.
 *
 * ZOIB_EBADMSG: malformed JSON. ZOIB_ENOTSUP: rate, topology, ambiguous
 * submodel, weight count or value not supported. ZOIB_ELIMIT: the model
 * exceeds the fixed-point range. Compile failures write an error line. */


/* PATCHMID: live patches
 * ======================================================================== */

/* Load matching MONITOR, ZBASE and PATCHMID packages. SDMIDI and
 * PANEL are optional. Live edits require a stable graph. You can browse
 * the patch or page list or inspect a jack while editing. An insert or
 * new connection preserves jack focus. Other edits can return to the grid.
 *
 * Finish or cancel the pedal's module option editor before changing modules
 * or connections. ZOIB_EBUSY can also indicate a pending graph change.
 * Return to the grid for whole-patch transfers. Use Save on the pedal
 * to persist changes. */
typedef struct zoib_patch zoib_patch;
ZOIB_API zoib_result zoib_patch_create(zoib_session *, zoib_patch **out);
ZOIB_API void zoib_patch_destroy(zoib_patch *);

/* PATCHMID: ports, knobs and cable strengths */

/* Use the ports returned by zoib_patch_graph(). All indices start at zero.
 * page 0..63, key 0..39 across eight columns then down. Special ports can
 * use page 127, keys 0..43. Euroburo also uses keys 44..58 on page 127
 * for its fixed audio, CV and control modules. key is the module's first
 * key. jack is its file index (0..127), independent of visible order. */
struct zoib_port { uint8_t page, key, jack; };

/* cable=0: first is a CV input, second unused. value is the base knob
 * setting (0..65535), without incoming CV. display is the formatted knob
 * value if available. Don't parse it to get the setting back.
 * cable=1: first is the output, second the input of an existing cable.
 * target_module and target_jack describe the input. For both audio and CV,
 * value is the target gain in 0.01 dB steps, offset by 10000. 0 = -100 dB,
 * 10000 = unity, 11200 = +12 dB. Zero doesn't disconnect the cable. */
struct zoib_address { struct zoib_port first, second; uint8_t cable; };
struct zoib_parameter {
    struct zoib_address address;
    uint16_t value;
    zoib_string module, jack, target_module, target_jack, display;
};

/* Read one knob or cable. To enumerate them all use zoib_patch_params(). */
ZOIB_API zoib_result zoib_patch_read(zoib_patch *, const struct zoib_address *,
                                     struct zoib_parameter *);

/* Set returns the updated parameter. Pass NULL for an unconditional write,
 * or point expected at the raw value you read. If it has changed the box
 * returns ZOIB_ECONFLICT without writing. Neither form checks that the same
 * module still occupies this spot. */
ZOIB_API zoib_result zoib_patch_set(zoib_patch *, const struct zoib_address *, uint16_t value,
                                    const uint16_t *expected, struct zoib_parameter *);

/* zoib_patch_set_at checks graph revision and expected value in one go on
 * the box. Use it when editing from a snapshot. Both setters confirm the raw
 * value, not that a gain ramp has finished. Read again for current text. */
ZOIB_API zoib_result zoib_patch_set_at(zoib_patch *, const struct zoib_address *, uint16_t value,
                                       uint16_t expected, uint32_t revision);

/* PATCHMID: observation and parameter snapshots */

/* Observe is a quick poll, not a change log. revision fingerprints the
 * slot, modules and wiring; values fingerprints knobs and cable strengths.
 * Compare for equality, not greater than. Neither tracks running DSP.
 * page is the current grid page. DSP load comes from the pedal's meter or
 * the last audio block (the meter stops updating on the jack screen). */
enum zoib_dsp_source { ZOIB_DSP_UNKNOWN, ZOIB_DSP_METER, ZOIB_DSP_BLOCK };
struct zoib_observation {
    uint32_t revision, values, slot; /* slot is the current patch number, zero based */
    uint8_t page, selected; /* selected = 1 on the jack screen */
    struct zoib_port focus; /* valid only when selected */
    uint8_t dsp_source; /* enum zoib_dsp_source; occupies former tail padding */
    uint16_t dsp_tenths; /* 1000 = 100.0%; unavailable if source is UNKNOWN */
};
ZOIB_API zoib_result zoib_patch_observe(zoib_patch *, struct zoib_observation *);

/* Visit a validated snapshot in address order. If combining this with a
 * graph, check its revision again afterwards. These are separate reads. */
typedef zoib_result (*zoib_param_fn)(void *, const struct zoib_parameter *);
ZOIB_API zoib_result zoib_patch_params(zoib_patch *, zoib_param_fn, void *);
/* Same sorted visits. On success only, publish the OBSERVE values fingerprint
 * of the downloaded records. This is independent of slot and graph revision. */
ZOIB_API zoib_result zoib_patch_params_with_hash(zoib_patch *, zoib_param_fn, void *, uint32_t *hash);

/* PATCHMID: module catalogue and live graph */

/* Visit the module catalogue on the box, not the instances in the patch.
 * The whole catalogue is checked before the first visit. ZOIB_ESTALE
 * means it changed during the download. Fetch it again.
 *
 * code is a stock ID (0..255 except 250) or ZOIB_CUSTOM_TYPE | raw FID
 * (FID 0..255). Use code, not the position in the list, for INSERT. For
 * example Transport has FID 3, so its type code is 259.
 * type.count is the number of options, in menu order. option.count is
 * the number of values. Values are zero based. Only named options have
 * choices[0..count). Numeric options may have 256 values and no labels. */
#define ZOIB_CUSTOM_TYPE 0x100u
#define ZOIB_OPTIONS 8 /* option bytes in a module */
struct zoib_option { zoib_string name; unsigned count; int named; zoib_string choices[16]; };
struct zoib_type {
    zoib_string name;
    uint16_t code;
    uint8_t count;
    struct zoib_option options[ZOIB_OPTIONS];
};
typedef zoib_result (*zoib_type_fn)(void *, const struct zoib_type *);
ZOIB_API zoib_result zoib_patch_types(zoib_patch *, zoib_type_fn, void *);

/* Match a node to its type by code, its jacks by page and key, and the
 * ends of a wire by the full port triple. options holds the current raw
 * values in menu order. strength uses the same units as a cable parameter. */
struct zoib_node {
    zoib_string name;
    uint32_t id; /* instance lifetime only */
    uint16_t code;
    uint8_t page, key, color, options[ZOIB_OPTIONS];
};
struct zoib_jack {
    zoib_string name;
    struct zoib_port port;
    uint8_t input, audio; /* 0 = output, CV respectively */
};
struct zoib_wire { struct zoib_port source, target; uint16_t strength; };
struct zoib_graph {
    uint32_t revision;
    size_t node_count, jack_count, wire_count;
    const struct zoib_node *nodes;
    const struct zoib_jack *jacks;
    const struct zoib_wire *wires;
};
/* One visit with the whole graph, even if empty. The three arrays are
 * borrowed too. Copying just the struct zoib_graph won't keep them alive. */
typedef zoib_result (*zoib_graph_fn)(void *, const struct zoib_graph *);
ZOIB_API zoib_result zoib_patch_graph(zoib_patch *, zoib_graph_fn, void *);

/* Read just the nonzero revision. Pass the revision you observed to edits,
 * set_at and CV reads. ZOIB_EREVISION: fetch the graph again and check your
 * addresses. Don't just substitute the new revision and retry. */
ZOIB_API zoib_result zoib_patch_revision(zoib_patch *, uint32_t *out);

/* PATCHMID: features, graph edits and CV readings */

/* Returns a bit mask. Check COLOR before specifying a colour, STRENGTH
 * before connect_at and CV before sampling a jack. */
enum zoib_patch_feature {
    ZOIB_PATCH_COLOR = 1u, ZOIB_PATCH_STRENGTH = 2u, ZOIB_PATCH_CV = 4u,
    ZOIB_PATCH_METER = 8u, ZOIB_PATCH_CHECKED_SET = 16u
};
ZOIB_API zoib_result zoib_patch_features(zoib_patch *, uint32_t *out);

/* Optional v3 extensions. Check the corresponding feature before use.
 * The meter does not inspect the patch or supply a guard for editing. */
struct zoib_meter {
    uint32_t slot;
    uint16_t dsp_tenths;
    uint8_t dsp_source;
};
ZOIB_API zoib_result zoib_patch_meter(zoib_patch *, struct zoib_meter *);
/* Compare slot, revision, values and the old control in one transaction.
 * On success only the values fingerprint changes. Re-read on any error. */
ZOIB_API zoib_result zoib_patch_checked_set(zoib_patch *, const struct zoib_address *,
    uint16_t value, uint16_t expected, uint32_t slot, uint32_t revision, uint32_t values,
    uint32_t *new_values);

enum zoib_operation {
    ZOIB_INSERT, ZOIB_DELETE, ZOIB_MOVE, ZOIB_CONFIGURE, ZOIB_CONNECT, ZOIB_DISCONNECT
};
/* Start with a zeroed edit. Set revision and operation, then:
 *
 * INSERT      first = location, code = module type
 * DELETE      first = module to remove
 * MOVE        first = module, second = new location
 * CONFIGURE   first = module, supply options and/or colour
 * CONNECT     first = output, second = input, at unity gain
 * DISCONNECT  same ports as CONNECT
 *
 * Module operations use page 0..63 and key only. For INSERT and CONFIGURE
 * set bit i in mask to supply options[i]. Omitted options get their default
 * on insert and keep their current value on configure. ZOIB_ECONNECTED:
 * disconnect cables from jacks you're about to remove. For cables use full
 * ports of the same kind (audio or CV). Structural edits clear Undo. */
struct zoib_edit {
    uint32_t revision;
    int operation;
    struct zoib_port first, second;
    uint16_t code; /* INSERT only */
    uint8_t mask, options[ZOIB_OPTIONS];
    uint8_t color; /* INSERT/CONFIGURE: 1..15, zero keeps panel/current colour */
};
ZOIB_API zoib_result zoib_patch_edit(zoib_patch *, const struct zoib_edit *);

/* Connect at the given strength from the start, without a moment at unity. */
ZOIB_API zoib_result zoib_patch_connect_at(zoib_patch *, const struct zoib_wire *, uint32_t revision);

/* Sample one CV jack. The signal and the input's knob setting are separate.
 * This is a single reading, not a stream. */
struct zoib_cv {
    int32_t signal; /* signed Q31: incoming sum before bias, or output */
    uint16_t knob; /* raw base, zero for outputs */
    uint8_t input;
};
ZOIB_API zoib_result zoib_patch_cv(zoib_patch *, const struct zoib_port *, uint32_t revision,
                                   struct zoib_cv *);

/* PATCHMID: patch transfer */

#define ZOIB_PATCH_SIZE 32768u

/* Both get and put require the patch grid. Exit lists and jack views first
 * and leave the controls alone until the transfer completes.
 *
 * Native 5.41 patch files. Get the live patch, including unsaved edits,
 * into a buffer of at least ZOIB_PATCH_SIZE bytes. Get writes exactly that
 * many bytes, padding with zeroes. Put requires exactly that size. Use only
 * trusted files and load any required modules first.
 *
 * Put replaces the live patch in the current slot, losing unsaved edits,
 * DSP history and Undo. It does NOT write to the card. An accepted load
 * can finish even if the MIDI link goes down.
 *
 * ZOIB_ESTALE       patch changed during upload; inspect it again
 * ZOIB_ESUPERSEDED  a patch load on the pedal took precedence
 * ZOIB_ERESTORED    load failed, old patch rebuilt, DSP and Undo reset
 * ZOIB_ELOST        recovery failed. Do NOT save. Reload a stored patch. */
ZOIB_API zoib_result zoib_patch_get(zoib_patch *, void *image, size_t capacity);
ZOIB_API zoib_result zoib_patch_put(zoib_patch *, const void *image, size_t size);


/* PANEL: read the front panel
 * ======================================================================== */

/* Panel snapshot needs MONITOR and PANEL. version is the firmware version.
 * mode, LED colour codes and levels, and handler addresses are raw firmware
 * values, read in separate requests. Not an atomic snapshot, and no OLED
 * contents. Output is unchanged on failure. */
struct zoib_panel_state {
    zoib_string version;
    uint16_t mode;
    struct { uint8_t code, level; } leds[44];
    uint32_t handlers[4];
};
ZOIB_API zoib_result zoib_panel_snapshot(zoib_session *, struct zoib_panel_state *);

/* MONITOR and PANEL supply OLED updates. Poll before requesting a frame or
 * text. A successful poll sets *changed when the reconstructed screen
 * changes. Frame and text can return ZOIB_ESTALE until a complete redraw
 * or ZOIB_ENOTSUP for an unknown screen. Copy borrowed text in the visitor
 * if you need it after the callback returns. */
typedef struct zoib_display zoib_display;
struct zoib_frame { uint8_t pixels[64][128]; };

enum zoib_text_role {
    ZOIB_TEXT_ROLE_TITLE, ZOIB_TEXT_ROLE_LABEL, ZOIB_TEXT_ROLE_VALUE,
    ZOIB_TEXT_ROLE_ITEM, ZOIB_TEXT_ROLE_SELECTED, ZOIB_TEXT_ROLE_MESSAGE
};
struct zoib_text {
    enum zoib_text_role role;
    const char *text;
};
typedef zoib_result (*zoib_text_fn)(void *, const struct zoib_text *);

ZOIB_API zoib_result zoib_display_create(zoib_session *, zoib_display **out);
ZOIB_API void zoib_display_destroy(zoib_display *);
ZOIB_API zoib_result zoib_display_poll(zoib_display *, int *changed);
ZOIB_API zoib_result zoib_display_frame(const zoib_display *, struct zoib_frame *out);
ZOIB_API zoib_result zoib_display_text(const zoib_display *, zoib_text_fn visit, void *context);


/* Stock MIDI CCs: operate the front panel (no ZoiB service required)
 * ======================================================================== */

/* Check your port and channel (1..16). Success means sent, not acknowledged.
 *
 * Keys: 0..39 grid, starting top left and going across, 40 page left,
 * 41 page right, 42 back, 43 shift, 124 right stomp, 125 middle stomp,
 * 126 left stomp, 127 encoder push. Pair each down=1 with a down=0. */
ZOIB_API zoib_result zoib_panel_key(zoib_session *, unsigned channel, unsigned key, int down);

/* Press a chord of 1..48 distinct keys in order (shift first). Attempt
 * to release them in reverse order, even after a send error. */
ZOIB_API zoib_result zoib_panel_press(zoib_session *, unsigned channel, const uint8_t *keys,
                                      size_t count);

/* Turn the encoder by -64..63 detents. Zero sends nothing. */
ZOIB_API zoib_result zoib_panel_turn(zoib_session *, unsigned channel, int detents);

/* Pass one of these as mode. Use BYPASS or ENGAGE if you know what state
 * you want. TOGGLE depends on the state the box is in at the time. */
enum zoib_bypass { ZOIB_BYPASS, ZOIB_ENGAGE, ZOIB_TOGGLE };
ZOIB_API zoib_result zoib_panel_bypass(zoib_session *, unsigned channel, int mode);

#ifdef __cplusplus
}
#endif
#endif
