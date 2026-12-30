/* A2-Lite. Zero mutable storage at each capture change.
 *
 * Host: the integer reference, one frame of four lanes for each sample.
 * Blackfin: the same arithmetic on a packed history. A layer gathers its
 * taps from its ring into the window of struct work before it runs. Set
 * the pool pointers of struct work before the first render. */
#include "znam_model.h"

#ifdef __bfin__
void nam_copy(void *dst, const void *src, int words);
void nam_expand(struct work *, const int32_t *, const int *);
typedef void nam_kernel(struct work *, const int *geo, const uint32_t *stream);
typedef void nam_mix(struct work *, const uint32_t *stream);
extern nam_kernel nam_pair6, nam_pair6s, nam_pair15, nam_pair15s;
extern nam_kernel nam_mono6, nam_mono6s, nam_mono15, nam_mono15s;
extern nam_mix nam_mix0, nam_mix1, nam_mix2, nam_mix3;

static inline int narrow(int v)
{
    __asm__("%0 = %0 << 16 (S); %0 >>>= 16;" : "+d"(v));
    return v;
}

static inline int head_dot(const struct nam_file *f, const void *x)
{
    const int16_t *w = f->head;
    int v;
    __asm__("A1 = A0 = 0 || R0 = [%[x]++] || R1 = [%[w]++];"
            "LSETUP (1f, 1f) LC1 = %[count];"
            "1: A1 += R0.H * R1.H, A0 += R0.L * R1.L (IS) || R0 = [%[x]++] || R1 = [%[w]++];"
            "A1 += R0.H * R1.H, A0 += R0.L * R1.L (IS);"
            "A0 += A1; A0 = ASHIFT A0 BY %[s].L; R0 = A0; %[v] = R0;"
            : [v] "=d"(v), [x] "+&b"(x), [w] "+&b"(w)
            : [count] "a"(31), [s] "d"(f->out_shift)
            : "R0", "R1", "A0", "A1", "LC1", "LT1", "LB1", "memory");
    return v;
}

/* Copy from a ring in stream order. pos and bytes are multiples of four. */
static void fetch(void *dst, const uint8_t *ring, int size, int pos, int bytes)
{
    int first = size-pos < bytes ? size-pos : bytes;
    nam_copy(dst, ring+pos, first >> 2);
    nam_copy((uint8_t *)dst+first, ring, (bytes-first) >> 2);
}

static void run_layer(const struct model *m, int i, struct work *w, uint16_t *wptr)
{
    static nam_kernel *const pair[] = {nam_pair6, nam_pair6s, nam_pair15, nam_pair15s};
    static nam_kernel *const mono[] = {nam_mono6, nam_mono6s, nam_mono15, nam_mono15s};
    static nam_mix *const mix[] = {nam_mix0, nam_mix1, nam_mix2, nam_mix3};
    const struct plan *p = m->plan+i;
    const uint32_t *cook = m->cook+p->cook;
    uint8_t *ring = w->pool[p->pool]+p->ring;
    uint8_t *cur = (uint8_t *)w+NAM_WCUR;
    int size = p->bytes, at = wptr[i];
    if (p->kind == TAIL) {
        nam_copy(cur-size, ring, size >> 2);
        nam_copy(ring, cur+BLOCK_BYTES-size, size >> 2);
    } else {
        if (p->kind == RING) fetch(cur-size, ring, size, at, size);
        else for (int k = 1; k < 6; ++k) {
            /* An odd tap starts two bytes after a word in both places. */
            int odd = 2*(k&1), pos = at-6*k*m->layers[i].dilation-odd;
            fetch(cur-390*k-odd, ring, size, pos < 0 ? pos+size : pos, BLOCK_BYTES+2*odd);
        }
        int first = size-at < BLOCK_BYTES ? size-at : BLOCK_BYTES;
        nam_copy(ring+at, cur, first >> 2);
        nam_copy(ring, cur+first, (BLOCK_BYTES-first) >> 2);
        wptr[i] = at+BLOCK_BYTES >= size ? at+BLOCK_BYTES-size : at+BLOCK_BYTES;
    }
    pair[p->kernel](w, p->geo, cook);
    mono[p->kernel](w, p->geo, cook+p->mono);
    /* The head uses only skip sums: the last layer has no residual. */
    if (i != LAYERS-1) mix[p->mixer](w, cook+p->mix);
}

/* Return the one-based layer that exhausted the pedal budget, or zero. */
static int render(const struct model *model, struct work *work, struct history *state,
                  const int32_t *in, int32_t *out, unsigned start)
{
    const struct nam_file *f = model->file;
    struct aux *aux = (struct aux *)work->pool[AUX];
    (void)start, (void)state;
    nam_expand(work, in, f->initial);
    int *p = work->skab[0];
    __asm__ volatile("LSETUP (1f, 1f) LC1 = %1; 1: [%0++] = %2;"
                     : "+&a"(p) : "a"(3*BLOCK), "d"(0) : "LC1", "LT1", "LB1", "memory");
    for (int i = 0; i < LAYERS; ++i) {
        run_layer(model, i, work, aux->wptr);
#ifdef NAM_PEDAL
        if (cycles()-start > 405000) return i+1;
#endif
    }
    /* Reuse the dead window for the output convolution. */
    int16_t (*head)[4] = (void *)work->win;
    nam_copy(head, aux->head, sizeof aux->head >> 2);
    int s0 = f->head_shift[0], s1 = f->head_shift[1], s2 = f->head_shift[2];
    for (int n = 0; n < BLOCK; ++n) {
        int16_t *x = head[n+15];
        x[0] = narrow((work->skab[n][0]+(1<<(s0-1))) >> s0);
        x[1] = narrow((work->skab[n][1]+(1<<(s1-1))) >> s1);
        x[2] = narrow((work->skc[n]+(1<<(s2-1))) >> s2);
        x[3] = 0;
    }
    for (int n = 0; n < BLOCK; ++n) {
        int y = head_dot(f, head+n);
        out[n] = y >= 16777216-f->dc ? 2147483647 :
                 y < -16777216-f->dc ? -2147483647-1 : (y+f->dc)*128;
    }
    nam_copy(aux->head, head+BLOCK, sizeof aux->head >> 2);
    return 0;
}
#else
static unsigned clips;
static inline int narrow(int v)
{
    if (v > 32767 || v < -32768) ++clips;
    return v > 32767 ? 32767 : v < -32768 ? -32768 : v;
}
static int sat(int64_t v)
{
    return v > INT32_MAX ? INT32_MAX : v < INT32_MIN ? INT32_MIN : (int)v;
}
static int dot(const frame *x, const int16_t *w, int taps, int step, int shift)
{
    int64_t sum = 0;
    for (int k = 0; k < taps; ++k)
        for (int j = 0; j < 4; ++j) sum += x[k*step].v[j]*w[k*4+j];
    return sat(sum >> -shift);
}
static void channel(const struct layer *l, const frame *x, const int16_t *w,
                    frame *a, int c, int *skip, const struct row *r)
{
    for (int n = 0; n < BLOCK; ++n) {
        /* LeakyReLU(z0+z)-LeakyReLU(z0), in Q8 activation units. The
         * negative slope is 41/4096: one 16-bit multiply on the Blackfin. */
        int step = l->dilation < BLOCK ? l->dilation : BLOCK;
        int z = dot(x+n, w, l->taps, step, r->shift);
        int p = sat((int64_t)z+r->pos+128), neg = (z >> 12)*41+r->neg+128;
        int y = narrow((p > neg ? p : neg) >> 8);
        a[n].v[c] = y;
        skip[n] += y*(1 << r->skip_shift);
    }
}
static void mix_rows(frame *h, const frame *a, const struct row *row, frame *save)
{
    __builtin_memcpy(save, h, BLOCK*sizeof(frame));
    for (int n = 0; n < BLOCK; ++n)
        for (int c = 0; c < 3; ++c) {
            const int16_t *w = row[c].mix;
            int64_t v = h[n].v[c]*w[3];
            for (int j = 0; j < 3; ++j) v += a[n].v[j]*w[j];
            int s = 16-row[c].residual_shift;
            h[n].v[c] = narrow((v+(1<<(s-1))) >> s);
        }
}

static void gather(frame *dst, const frame *ring, int size, int pos, int count)
{
    if (pos < 0) pos += size;
    int first = size-pos < count ? size-pos : count;
    __builtin_memcpy(dst, ring+pos, first*sizeof(frame));
    __builtin_memcpy(dst+first, ring, (count-first)*sizeof(frame));
}

static void run_layer(const struct layer *l, const struct row *rows, const int16_t *weights,
                      struct work *work, struct history *state, unsigned block)
{
    /* Adjacent taps share frames for d < 64. For the two long dilations,
     * fetch just the five nonoverlapping blocks, making the stride 64.
     * The current frame block is always the last one in the window. */
    int d = l->dilation, lag = (l->taps-1)*d;
    frame *h = work->window + 5*BLOCK;
    frame *start = h - (l->taps-1)*(d < BLOCK ? d : BLOCK);
    frame *ring = state->ring+l->ring;
    int size = l->blocks*BLOCK, pos = block*BLOCK;
    if (d < BLOCK) gather(start, ring, size, pos-lag, lag);
    else for (int k = 1; k < l->taps; ++k)
        gather(h-k*BLOCK, ring, size, pos-k*d, BLOCK);
    for (int c = 0; c < 3; ++c)
        channel(l, start, weights+l->offset+4*c*l->taps, work->a, c, work->skip[c], rows+c);
    mix_rows(h, work->a, rows, ring+pos);
}

static int render(const struct model *model, struct work *work, struct history *state,
                  const int32_t *in, int32_t *out, unsigned start)
{
    const struct nam_file *f = model->file;
    (void)start;
    frame *h = work->window + 5*BLOCK;
    for (int n = 0; n < BLOCK; ++n) {
        int x = narrow(((in[n] >> 15)+1) >> 1);
        for (int c = 0; c < 3; ++c) {
            h[n].v[c] = (x*f->initial[c]+16384) >> 15;
            work->skip[c][n] = 0;
        }
        h[n].v[3] = x;
    }
    for (int i = 0; i < LAYERS; ++i) {
        const struct layer *l = model->layers+i;
        unsigned b = work->cursor[i];
        run_layer(l, f->rows[i], f->weights, work, state, b);
        work->cursor[i] = b+1 == (unsigned)l->blocks ? 0 : b+1;
    }
    frame *head = work->window;
    __builtin_memcpy(head, work->head, sizeof work->head);
    for (int c = 0; c < 3; ++c) {
        int s = f->head_shift[c];
        for (int n = 0; n < BLOCK; ++n)
            head[n+15].v[c] = narrow((work->skip[c][n]+(1<<(s-1))) >> s);
    }
    for (int n = 0; n < BLOCK; ++n) {
        head[n+15].v[3] = 0;
        int y = dot(head+n, f->head, 16, 1, f->out_shift);
        out[n] = y >= 16777216-f->dc ? 2147483647 :
                 y < -16777216-f->dc ? -2147483647-1 : (y+f->dc)*128;
    }
    __builtin_memcpy(work->head, head+BLOCK, sizeof work->head);
    return 0;
}
#endif
