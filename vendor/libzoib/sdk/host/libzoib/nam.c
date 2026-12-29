/* Offline A2-Lite compiler. The probes set internal binary points, never
 * input/output gain. Keep the synthetic verification tail out of calibration. */
#include "nam.h"
#include "asset.h"
#include "znam_engine.h"
#include <math.h>
#include <stdlib.h>
#include <string.h>

#if __BYTE_ORDER__ != __ORDER_LITTLE_ENDIAN__
#error ZNA requires little-endian serialization
#endif
ZOIB_ASSERT(sizeof(struct nam_file) == NAM_FILE_SIZE, zna_layout);
enum { SEG = 12000, CAL = 256 + 9*SEG + 6400, TEST = 16384, N = CAL + TEST };
typedef double vec[3];
struct signals { double x[N]; vec h[N], a[N], skip[N]; };

/* NumPy PCG64 streams (seeds 7 and 23) from the independent converter.
 * Start after seed expansion. XSL-RR emits the high 53 bits of each draw. */
#define U128(hi, lo) (((__uint128_t)UINT64_C(hi) << 64) | UINT64_C(lo))
static double uniform(__uint128_t *state, __uint128_t increment)
{
    *state = *state * U128(0x2360ed051fc65da4, 0x4385df649fccf645) + increment;
    uint64_t x = (uint64_t)(*state >> 64) ^ (uint64_t)*state;
    unsigned rot = *state >> 122;
    return (double)(((x >> rot) | (x << ((0u-rot)&63))) >> 11) * 0x1p-53;
}
static void probe(double *x, double peak)
{
    const double tau = 6.2831853071795864769;
    __uint128_t a = U128(0x9d0aecc4e7b18891, 0x9ae2415a6b292038);
    __uint128_t b = U128(0xeaa62a9bc6ee4cf4, 0xa61e92284ad7b490);
    for (int i = 0; i < SEG; ++i) {
        double t = i/48000.0, *v = x+256+i;
        v[0] = sin(tau*(37*t+2200*t*t));
        v[SEG] = 2*uniform(&a, U128(0xc4751896ce8acebf, 0x66887f5ac070d959))-1;
        v[2*SEG] = 1.5*uniform(&b, U128(0x0ddf242bc1619242, 0x5df10a68c6d2ed93))-.75;
        v[3*SEG] = !i ? 0 : sin(tau*87*t) > 0 ? 1 : -1;
        v[4*SEG] = .5*sin(tau*25*(pow(400, 4*t)-1)/(4*log(400)));
        v[5*SEG] = .33*sin(tau*55*t);
        v[6*SEG] = .6*sin(tau*82*t);
        v[7*SEG] = .2*sin(tau*220*t);
        v[8*SEG] = .5*sin(tau*147*t);
    }
    /* Fit the internal fixed-point ranges to the expected input peak.
     * Leave the weights, dry input scale and output gain alone. */
    for (int i = 0; i < CAL; ++i) x[i] *= peak;
    /* A different, decaying chord at two levels after >6331 silent frames. */
    for (int i = 0; i < TEST; ++i) {
        double t = (i % (TEST/2))/48000.0;
        double chord = sin(tau*110*t) + .7*sin(tau*164.81*t) + .4*sin(tau*277.18*t);
        x[CAL+i] = nearbyint(peak * chord * exp(-12*t) * (i < TEST/2 ? .18 : .018) * 0x1p31) * 0x1p-31;
    }
}
static int quantize(int16_t *dst, const double *src, int n, int min_q)
{
    double max = 1e-12;
    for (int j = 0; j < n; ++j) {
        if (!isfinite(src[j])) return -1;
        if (fabs(src[j]) > max) max = fabs(src[j]);
    }
    int q = 23;
    while (q >= min_q && ldexp(max, q) > 32767) --q;
    if (q < min_q) return -1;
    for (int j = 0; j < n; ++j) dst[j] = (int16_t)nearbyint(ldexp(src[j], q));
    return q;
}
static int exponent(double peak, int target, int min, int max)
{
    int s = min;
    while (s <= max && peak > ldexp(target, s-17)) ++s;
    return s;
}
static double leaky(double x) { return x < 0 ? .01*x : x; }
static double dot3(const double *x, const double *y) { return x[0]*y[0] + x[1]*y[1] + x[2]*y[2]; }

/* h and a are deviations from the settled zero-input trajectory h0 and a0.
 * Accumulate the three skip channels before updating the residual in place. */
static const char *compile(const double *w, struct signals *s, struct model *m, struct nam_file *f,
                           int margin)
{
    vec scale, h0 = {0}, skip0 = {0};
    for (int c = 0; c < 3; ++c) {
        scale[c] = fmax(fabs(w[c]), .001)/32767;
        f->initial[c] = (int)nearbyint(w[c]/scale[c]);
        for (int n = 0; n < N; ++n) s->h[n][c] = s->x[n]*w[c];
    }
    w += 3;
    for (int i = 0; i < LAYERS; ++i) {
        const struct layer *l = m->layers+i;
        int k = l->taps;
        const double *bias = w+9*k, *mix = bias+3, *r = mix+3, *br = r+9;
        vec z0, a0, peak = {.01,.01,.01}, next = {.001,.001,.001}, unit;
        for (int c = 0; c < 3; ++c) {
            const double *wc = w+3*c*k;
            z0[c] = bias[c];
            for (int j = 0; j < 3; ++j) {
                double sum = 0;
                for (int t = 0; t < k; ++t) sum += wc[j*k+t];
                z0[c] += sum*h0[j];
            }
            a0[c] = leaky(z0[c]);
            skip0[c] += a0[c];
            for (int n = 0; n < N; ++n) s->a[n][c] = mix[c]*s->x[n];
            for (int t = 0; t < k; ++t) {
                int lag = (k-1-t)*l->dilation;
                vec tap = {wc[t], wc[k+t], wc[2*k+t]};
                for (int n = lag; n < N; ++n) s->a[n][c] += dot3(s->h[n-lag], tap);
            }
            for (int n = 0; n < N; ++n) {
                double a = leaky(s->a[n][c]+z0[c])-a0[c];
                if (!isfinite(a)) return "non-finite activation";
                s->a[n][c] = a;
                s->skip[n][c] += a;
                if (n < CAL && fabs(a) > peak[c]) peak[c] = fabs(a);
            }
        }
        double floor_peak = .5*fmax(peak[0], fmax(peak[1], peak[2]));
        for (int c = 0; c < 3; ++c) {
            h0[c] += dot3(r+3*c, a0) + br[c];
            for (int n = 0; n < N; ++n) {
                double h = s->h[n][c] + dot3(r+3*c, s->a[n]);
                if (!isfinite(h)) return "non-finite residual";
                s->h[n][c] = h;
                if (n < CAL && fabs(h) > next[c]) next[c] = fabs(h);
            }
            next[c] /= 28000-margin;
            int sh = exponent(fmax(peak[c], floor_peak), 28000-margin, 0, 15);
            if (sh > 15) return "activation exceeds fixed-point range";
            unit[c] = ldexp(1, sh-17);
            f->rows[i][c].skip_shift = sh;
        }
        for (int c = 0; c < 3; ++c) {
            struct row *row = &f->rows[i][c];
            double filter[15*4] = {0}, residual[4];
            for (int j = 0; j < 3; ++j) {
                for (int t = 0; t < k; ++t) filter[4*t+j] = w[(3*c+j)*k+t]*scale[j]/unit[c];
                residual[j] = r[3*c+j]*unit[j]/next[c];
            }
            filter[4*k-1] = mix[c]/32768/unit[c];
            residual[3] = scale[c]/next[c];
            int q = quantize(f->weights+l->offset+4*k*c, filter, 4*k, 8);
            int rs = quantize(row->mix, residual, 4, 10);
            double bend = nearbyint(.99*z0[c]/unit[c]*256);
            if (q < 0 || rs < 0 || !(fabs(bend) < 0x1p30)) return "layer exceeds fixed-point range";
            row->shift = 8-q;
            row->residual_shift = 16-rs;
            row->pos = bend < 0 ? (int)bend : 0;
            row->neg = bend > 0 ? -(int)bend : 0;
        }
        memcpy(scale, next, sizeof scale);
        w = br+3;
    }
    double dc = w[48]*w[49], head[64] = {0};
    for (int c = 0; c < 3; ++c) {
        double peak = .001, sum = 0;
        for (int n = 0; n < CAL; ++n) if (fabs(s->skip[n][c]) > peak) peak = fabs(s->skip[n][c]);
        int sh = exponent(peak, 27000-margin, 1, 24);
        if (sh > 24) return "head exceeds fixed-point range";
        f->head_shift[c] = sh;
        for (int t = 0; t < 16; ++t) {
            double y = w[16*c+t]*w[49];
            sum += y;
            head[4*t+c] = ldexp(y, sh-1);
        }
        dc += sum*skip0[c];
    }
    int q = quantize(f->head, head, 64, 8);
    if (q < 0 || !(fabs(dc) < 1)) return "invalid head or silence offset";
    f->out_shift = 8-q;
    f->dc = (int)nearbyint(dc*0x1p24);
    f->crc = nam_crc(f);
    if (nam_prepare(m, f) != ZOIB_OK) return "unsafe fixed-point coefficients";

    /* Floating reference for the held-out tail, after the last residual. */
    for (int n = CAL; n < N; ++n) {
        double y = dc;
        for (int c = 0; c < 3; ++c)
            for (int t = 0; t < 16; ++t) y += w[16*c+t]*w[49]*s->skip[n-15+t][c];
        s->h[n][0] = fmin(1-0x1p-31, fmax(-1, y));
    }
    return NULL;
}

static void verify(const struct signals *s, const struct model *m, struct nam_info *out)
{
    struct work work = {0};
    struct history history = {0};
    double signal = 0, error = 0;
    clips = 0;
    for (int i = CAL; i < N; i += BLOCK) {
        int32_t x[BLOCK], y[BLOCK];
        for (int n = 0; n < BLOCK; ++n) x[n] = (int32_t)(s->x[i+n]*0x1p31);
        render(m, &work, &history, x, y, 0);
        for (int n = 0; n < BLOCK; ++n) {
            double actual = y[n]*0x1p-31, want = s->h[i+n][0];
            signal += want*want;
            error += (actual-want)*(actual-want);
        }
    }
    out->snr = signal > 0 ? 10*log10(signal/error) : NAN;
    out->clips = clips;
}

static zoib_result run(const struct zoib_blob *nam, double peak_db, struct nam_file *file,
                       struct nam_info *info)
{
    struct model model;
    double weights[NAM_PARAMS];
    zoib_result rc = nam_schedule(&model);
    if (rc != ZOIB_OK) {
        info->detail = "invalid layer schedule";
        return rc;
    }
    rc = nam_decode(nam->bytes, nam->size, &model, weights, &info->detail);
    if (rc != ZOIB_OK) return rc;
    struct signals *s = calloc(1, sizeof *s);
    if (!s) {
        info->detail = "out of memory";
        return ZOIB_ENOMEM;
    }
    probe(s->x, pow(10, peak_db/20));
    /* Filtered transients can exceed the probe's internal peaks. Reserve
     * another 4000 counts (about 1.3 dB) once the input range halves.
     * Ramp in the margin to retain the original full-scale calibration. */
    int margin = (int)nearbyint(4000*fmin(1, -peak_db/6));
    info->detail = compile(weights, s, &model, file, margin);
    if (!info->detail) verify(s, &model, info);
    free(s);
    return info->detail ? ZOIB_ELIMIT : ZOIB_OK;
}

zoib_result nam_compile(const struct zoib_blob *nam, double peak_db, void *out, size_t capacity,
                        size_t *size, struct nam_info *info)
{
    struct nam_info result = {0};
    struct nam_file file = { .magic = 0x31414e5a };
    zoib_result rc = ZOIB_ELIMIT;
    *size = 0;
    if (!(peak_db >= -18 && peak_db <= 0)) rc = ZOIB_EINVAL;
    else if (nam->size <= NAM_INPUT_LIMIT && capacity >= sizeof file)
        rc = run(nam, peak_db, &file, &result);
    if (rc == ZOIB_OK) {
        memcpy(out, &file, sizeof file);
        *size = sizeof file;
    }
    if (info) *info = result;
    return rc;
}

static zoib_result plug(const struct zoib_blob *src, const double *values, void *out, size_t *size,
                        struct asset_log *log)
{
    double peak_db = values[0];
    struct nam_info info;
    zoib_result rc = nam_compile(src, peak_db, out, NAM_FILE_SIZE, size, &info);
    if (rc == ZOIB_OK) {
        asset_line(log, ASSET_SUMMARY, "A2-Lite 48 kHz, probe SNR %.1f dB, %u internal clips",
                   info.snr, info.clips);
        if (peak_db < 0)
            asset_line(log, ASSET_WARNING,
                       "Calibrated for %g dBFS peaks. Louder inputs may clip internally.", peak_db);
    } else if (info.detail)
        asset_line(log, ASSET_ERROR, "%s", info.detail);
    return rc;
}

static const struct zoib_asset_option options[] = {
    { .name = "peak-db", .unit = "dBFS", .lo = -18, .hi = 0, .fallback = 0,
      .help = "Expected input peak. Lower values trade headroom for quiet-signal precision." },
    { .name = NULL }
};
const struct asset_compiler nam_compiler = {
    .kind = { .name = "nam", .extension = "ZNA", .input_limit = NAM_INPUT_LIMIT, .options = options },
    .output_limit = NAM_FILE_SIZE,
    .compile = plug,
};
