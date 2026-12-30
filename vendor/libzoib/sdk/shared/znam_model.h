#ifndef NAM_MODEL_H
#define NAM_MODEL_H
#include "zint.h"
#include "zoib_result.h"

/* ZNA1 is a fixed little-endian coefficient stream. No addresses, sizes,
 * tap schedules or instructions from SD are admitted to the renderer. */
enum { BLOCK = 64, LAYERS = 23, HISTORY = 7168 };
struct row {
    int shift, pos, neg;
    int16_t mix[4];
    int residual_shift, skip_shift;
};
struct nam_file {
    uint32_t magic, crc;
    int initial[3];
    struct row rows[LAYERS][3];
    int16_t weights[156*3*4], head[16*4];
    int head_shift[3], out_shift, dc;
};
ZOIB_ASSERT(sizeof(struct nam_file) == 5844, nam_file_size);
/* A layer uses the Q12 kernels if all three rows fit. Bit c of direct
 * selects a fractional MAC with direct rounding for residual row c. */
struct layer {
    int offset, ring, blocks, taps, dilation;
    uint8_t q12, direct;
};
ZOIB_ASSERT(sizeof(struct row)==28, nam_asm_layout);

#if defined(__bfin__) || defined(ZNAM_TEST_POOLS)
#include "znam_l1.h"
/* History is a packed stream: six bytes for each frame (h0,h1,h2). A ring
 * holds the bytes of its lag, rounded up to a word. TAIL rings are shorter
 * than one block and linear. FAR layers (dilation > 64) gather five
 * blocks, not the whole lag.
 *
 * One SDRAM cache line costs about 77 cycles to fill; PREFETCH does not
 * hide it. In each audio block a RING layer reads its whole ring and
 * writes one block; a FAR layer reads five blocks and writes one. Bus
 * bytes for each ring byte: 512-byte RING 1.75, 1232-byte RING 1.31,
 * 3032-byte FAR 0.76, 7172-byte FAR 0.32. TAIL rings sit in aux and layer
 * 15 in work. The eight FAST rings follow in that rank, one fast allocation
 * each; equal ranks go by layer. The three 7172-byte rings and layer 21
 * stay in SDRAM. */
enum { TAIL, RING, FAR, BLOCK_BYTES = 6*BLOCK, COOK = 1290 };
enum { FAST_RINGS = 8 };
enum pool { AUX, WORK, SDRAM, FAST, POOLS = FAST+FAST_RINGS };
enum { AUX_RINGS = 1092, WORK_RINGS = 1092, SD_RINGS = 24548 };
/* nam_copy reads two words past its source. Each block that ends in a ring
 * gets that much more: a heap can end at the end of L1 data B. */
enum { COPY_PAD = 8 };
/* The layer and the bytes of each FAST ring, most bus time saved first. */
static const struct { uint8_t layer; uint16_t bytes; } nam_fast[FAST_RINGS] = {
    {3, 512}, {10, 512}, {19, 512}, {4, 1232}, {11, 1232}, {20, 1232}, {5, 3032}, {12, 3032}
};
struct plan {
    uint16_t cook, ring, bytes;     /* word offset, byte offset, ring length */
    uint8_t mono, mix;              /* word offsets of the second and third stream */
    uint8_t kernel, mixer, kind, pool;
    int geo[4];                     /* oldest tap before the block, then M0..M2 */
};
struct model {
    const struct nam_file *file;
    struct layer layers[LAYERS];
    struct plan plan[LAYERS];
    uint32_t cook[COOK];
};
/* Each block of struct work, struct aux and the FAST rings is one fast
 * allocation. A block that gets SDRAM runs from SDRAM, more slowly. */
struct aux {
    uint8_t rings[AUX_RINGS];
    int16_t head[15][4];
    uint16_t wptr[LAYERS+1];
};
struct work {
    uint8_t *pool[POOLS];
    uint32_t scratch;
    int32_t cur[BLOCK][2], aout[BLOCK], skab[BLOCK][2], skc[BLOCK];
    int16_t dry[BLOCK];
    uint32_t win[587];
    uint8_t rings[WORK_RINGS];
};
#ifdef __bfin__
#define NAM_AT(field) __builtin_offsetof(struct work, field)
ZOIB_ASSERT(NAM_AT(scratch) == NAM_HOT && NAM_AT(cur) == NAM_CUR && NAM_AT(aout) == NAM_AOUT &&
            NAM_AT(skab) == NAM_SKAB && NAM_AT(skc) == NAM_SKC && NAM_AT(dry) == NAM_DRY &&
            NAM_AT(win) == NAM_WIN && NAM_AT(rings) == NAM_RINGS &&
            sizeof(struct work) == NAM_WORK, nam_work_layout);
#endif
struct history { uint8_t ring[SD_RINGS+16]; };
#else
struct model {
    const struct nam_file *file;
    struct layer layers[LAYERS];
};
typedef struct { int16_t v[4]; } frame __attribute__((aligned(4)));
struct work {
    frame window[6*BLOCK], a[BLOCK], head[15];
    int skip[3][BLOCK];
    unsigned cursor[LAYERS];
};
struct history { frame ring[HISTORY]; };
#endif

/* Host and pedal share one topology. No layout fields come from SD. */
static inline zoib_result nam_schedule(struct model *m)
{
    static const int dilation[LAYERS] = {1,3,7,17,41,101,239, 1,3,7,17,41,101,239,
                                         1,13, 1,3,7,17,41,101,239};
    int offset = 0, ring = 0;
#if defined(__bfin__) || defined(ZNAM_TEST_POOLS)
    int used[POOLS] = {0}, fast[LAYERS];
    for (int i = 0; i < LAYERS; ++i) fast[i] = SDRAM;
    for (int k = 0; k < FAST_RINGS; ++k) fast[nam_fast[k].layer] = FAST+k;
#endif
    for (int i = 0; i < LAYERS; ++i) {
        int taps = (i == 14 || i == 15) ? 15 : 6;
        int lag = (taps-1)*dilation[i], blocks = (lag+BLOCK-1)/BLOCK;
        m->layers[i] = (struct layer){offset, ring, blocks, taps, dilation[i], 0, 0};
        ring += blocks*BLOCK;
        offset += 3*taps*4;
#if defined(__bfin__) || defined(ZNAM_TEST_POOLS)
        /* A far layer uses a window stride of 65 frames: odd, as each real
         * dilation is, so that the packed tap layouts alternate. */
        int d = dilation[i], s6 = 6*(d < BLOCK ? d : 65), old = taps-1;
        struct plan *p = m->plan+i;
        p->bytes = 6*lag + 2*(lag&1);
        p->kind = d > BLOCK ? FAR : p->bytes < BLOCK_BYTES ? TAIL : RING;
        p->pool = p->kind == TAIL ? AUX : i == 15 ? WORK : fast[i];
        p->ring = used[p->pool];
        used[p->pool] += p->bytes;
        p->geo[0] = old*s6 + 2*(old&1);
        p->geo[1] = s6-2;
        p->geo[2] = s6-6;
        p->geo[3] = (old&1 ? 4 : 2) - (old-1)*s6;
#endif
    }
#if defined(__bfin__) || defined(ZNAM_TEST_POOLS)
    if (used[AUX] != AUX_RINGS || used[WORK] != WORK_RINGS || used[SDRAM] != SD_RINGS)
        return ZOIB_EGUARD;
    for (int k = 0; k < FAST_RINGS; ++k)
        if (used[FAST+k] != nam_fast[k].bytes) return ZOIB_EGUARD;
#endif
    return offset == 156*3*4 && ring == HISTORY ? ZOIB_OK : ZOIB_EGUARD;
}

static inline uint32_t nam_crc(const struct nam_file *f)
{
    const uint8_t *raw = (const uint8_t *)f;
    uint32_t crc = 0xffffffffu;
    for (unsigned i = 8; i < sizeof *f; ++i) {
        crc ^= raw[i];
        for (int j = 0; j < 8; ++j) crc = (crc >> 1) ^ (0xedb88320u & -(crc & 1u));
    }
    return ~crc;
}

/* With four extra low bits the dot must still fit a signed 32-bit register.
 * Bound every input lane by 32768, not by the calibration signal. The two
 * biases are shifted left four and the skip multiplier must fit int16.
 * Other valid rows use the Q8 kernels: same result, more instructions. */
static inline int fits_q12(const struct row *r, const int16_t *w, int taps)
{
    if (r->shift > -4 || r->pos < -134217728 || r->neg < -134217728 || r->skip_shift == 15)
        return 0;
    unsigned norm = 0;
    for (int j = 0; j < 4*taps; ++j) norm += w[j] < 0 ? -w[j] : w[j];
    return norm < (1u << (12-r->shift));
}

#ifdef __bfin__
static inline uint32_t nam_word(int low, int high)
{
    return (uint16_t)low | (uint32_t)(uint16_t)high << 16;
}

/* Put the coefficients of each layer in the order the kernels read them:
 * channels 0 and 1 together, then channel 2, then the residual rows.
 * Old taps come first for the pair; the mono pass starts with the newest.
 * layer.S documents each stream. */
static inline void nam_cook(struct model *m, const struct nam_file *f)
{
    uint32_t *o = m->cook;
    for (int i = 0; i < LAYERS; ++i) {
        const struct layer *l = m->layers+i;
        const struct row *r = f->rows[i];
        struct plan *p = m->plan+i;
        const int16_t *w = f->weights+l->offset, *w2 = w+8*l->taps;
        int old = l->taps-1, fine = l->q12 ? 4 : 0, bias = l->q12 ? 0 : 128, scale = l->q12 ? 16 : 1;
        uint32_t *base = o;
        for (int k = 0; k < l->taps; ++k)
            for (int j = 0; j < (k == old ? 4 : 3); ++j)
                *o++ = nam_word(w[4*k+j], w[4*l->taps+4*k+j]);
        *o++ = nam_word(r[0].shift+fine, 0);
        *o++ = nam_word(r[1].shift+fine, 656);
        for (int c = 0; c < 2; ++c) *o++ = r[c].pos*scale+bias;
        for (int c = 0; c < 2; ++c) *o++ = r[c].neg*scale+bias;
        if (l->q12) *o++ = nam_word(1 << r[0].skip_shift, 1 << r[1].skip_shift);
        else { *o++ = r[0].skip_shift; *o++ = r[1].skip_shift; }
        p->mono = o-base;
        *o++ = nam_word(w2[4*old], w2[4*old+1]);
        *o++ = nam_word(w2[4*old+2], w2[4*old+3]);
        for (int k = 0; k < old; ++k) {
            *o++ = nam_word(w2[4*k], w2[4*k+1]);
            *o++ = nam_word(w2[4*k+2], w2[4*k+1]);
        }
        *o++ = nam_word(r[2].shift+fine, 656);
        *o++ = r[2].pos*scale+bias;
        *o++ = r[2].neg*scale+bias;
        *o++ = l->q12 ? 1u << r[2].skip_shift : (uint32_t)r[2].skip_shift;
        p->mix = o-base;
        int both = (l->direct & 3) == 3, last = l->direct >> 2;
        for (int j = 0; j < 4; ++j) *o++ = nam_word(r[0].mix[j], r[1].mix[j]);
        if (!both) { *o++ = r[0].residual_shift; *o++ = r[1].residual_shift; }
        *o++ = nam_word(r[2].mix[0], r[2].mix[1]);
        *o++ = nam_word(r[2].mix[3], r[2].mix[2]);
        if (!last) *o++ = r[2].residual_shift;
        p->cook = base-m->cook;
        p->kernel = 2*(l->taps == 15) + !l->q12;
        p->mixer = both + 2*last;
    }
}
#endif

/* Call only while muted. The caller retains the file until the next mute. */
static inline zoib_result nam_prepare(struct model *m, const struct nam_file *f)
{
    if (f->magic != 0x31414e5a) return ZOIB_EBADMSG; /* ZNA1 */
    if (nam_crc(f) != f->crc) return ZOIB_EINTEGRITY;
    if (f->out_shift < -15 || f->out_shift > 0 || f->dc < -16777216 || f->dc > 16777216)
        return ZOIB_EBADMSG;
    zoib_result result = nam_schedule(m);
    if (result != ZOIB_OK) return result;
    int bound[3] = {0,0,0};
    for (int c = 0; c < 3; ++c)
        if (f->initial[c] < -32767 || f->initial[c] > 32767 ||
            f->head_shift[c] < 1 || f->head_shift[c] > 24) return ZOIB_EBADMSG;
    for (int i = 0; i < LAYERS; ++i) {
        struct layer *l = &m->layers[i];
        l->q12 = 1;
        for (int c = 0; c < 3; ++c) {
            const struct row *r = &f->rows[i][c];
            const int16_t *w = f->weights+l->offset+4*c*l->taps;
            if (r->shift < -15 || r->shift > 0 ||
                r->pos <= -1073741824 || r->pos > 0 || r->neg <= -1073741824 || r->neg > 0 ||
                (r->pos && r->neg) || r->residual_shift < -7 || r->residual_shift > 6 ||
                r->skip_shift < 0 || r->skip_shift > 15) return ZOIB_EBADMSG;
            /* Only the newest tap reads the dry lane. History does not keep it. */
            for (int k = 0; k < l->taps-1; ++k) if (w[4*k+3]) return ZOIB_EBADMSG;
            bound[c] += 1 << r->skip_shift;
            if (bound[c] >= 65000) return ZOIB_EBADMSG;
            l->q12 &= fits_q12(r, w, l->taps);
            /* Fractional multiplication doubles the product. Exclude the
             * exceptional (-32768)*(-32768) case from the shortcut. */
            int direct = r->residual_shift == 1;
            for (int j = 0; j < 4; ++j) direct &= r->mix[j] != -32768;
            l->direct |= direct << c;
        }
    }
    m->file = f;
#ifdef __bfin__
    nam_cook(m, f);
#endif
    return ZOIB_OK;
}
#endif
