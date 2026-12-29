/* WAV impulse response -> ZIR1. Local and pure: no session, no I/O. */
#include "ir.h"
#include "asset.h"
#include "zir.h"
#include <math.h>
#include <stdlib.h>
#include <string.h>

enum {
    MIN_RATE = 8000, MAX_RATE = 192000, MAX_SECONDS = 30,
    LOBES = 64, STEPS = 1024,       /* kernel half width in zero crossings, table steps per crossing */
    WINDOW = ZIR_RATE / 100,       /* 10 ms energy windows */
    SMOOTH = 2,                     /* +-2 windows: 50 ms average for the crossing */
    FADE = ZIR_RATE / 20,          /* 50 ms */
    MIN_TAIL = 50, MIN_FLOOR = 25   /* windows */
};
static const double TARGET = 1; /* loudness gain of every result: 0 dB, wet about as loud as the send */
ZOIB_ASSERT(IR_FILE_LIMIT == sizeof(struct zir_file) + 8u * ZIR_FRAMES, ir_limit);

static unsigned le16(const uint8_t *p) { return p[0] | p[1] << 8; }
static uint32_t le32(const uint8_t *p) { return le16(p) | (uint32_t)le16(p + 2) << 16; }
static void put32(uint8_t *p, uint32_t v)
{
    for (int i = 0; i < 4; ++i) p[i] = (uint8_t)(v >> 8*i);
}

struct pcm {
    const uint8_t *data;
    unsigned rate, channels, width, frames;
    int real;
};

/* Format tag 1 or 3, or WAVE_FORMAT_EXTENSIBLE with the PCM or float GUID. */
static int format(const uint8_t *fmt, unsigned n, int *real)
{
    static const uint8_t guid[12] = {0,0,0x10,0,0x80,0,0,0xaa,0,0x38,0x9b,0x71};
    unsigned tag = le16(fmt);
    if (tag == 0xfffe) {
        if (n < 40 || le16(fmt + 16) < 22 || le16(fmt + 18) > le16(fmt + 14) ||
            memcmp(fmt + 28, guid, 12) || fmt[25] || fmt[26] || fmt[27]) return 0;
        tag = fmt[24];
    }
    *real = tag == 3;
    return tag == 1 || tag == 3;
}

static zoib_result parse(const uint8_t *p, size_t bytes, struct pcm *out)
{
    const uint8_t *fmt = 0, *data = 0;
    size_t size = 0;
    unsigned fmt_size = 0;
    if (bytes < 12 || memcmp(p, "RIFF", 4) || memcmp(p + 8, "WAVE", 4)) return ZOIB_EBADMSG;
    for (size_t i = 12; bytes - i >= 8;) {
        uint32_t n = le32(p + i + 4);
        const uint8_t *chunk = p + i + 8;
        i += 8;
        if (n > bytes - i) return ZOIB_EBADMSG;
        if (!memcmp(chunk - 8, "fmt ", 4)) {
            if (fmt || n < 16) return ZOIB_EBADMSG;
            fmt = chunk;
            fmt_size = n;
        } else if (!memcmp(chunk - 8, "data", 4)) {
            if (data) return ZOIB_EBADMSG;
            data = chunk;
            size = n;
        }
        i += n + (n & 1);
        if (i > bytes) break;
    }
    if (!fmt || !data) return ZOIB_EBADMSG;
    int real;
    unsigned channels = le16(fmt + 2), rate = le32(fmt + 4), bits = le16(fmt + 14);
    if (!channels || le16(fmt + 12) != channels * (bits / 8) || (bits & 7)) return ZOIB_EBADMSG;
    if (!format(fmt, fmt_size, &real) || rate < MIN_RATE || rate > MAX_RATE ||
        (real ? bits != 32 : bits != 16 && bits != 24 && bits != 32)) return ZOIB_ENOTSUP;
    size_t frames = size / (channels * (bits / 8));
    if (!frames) return ZOIB_EBADMSG;
    if (frames > (size_t)MAX_SECONDS * rate) return ZOIB_ENOTSUP;
    *out = (struct pcm){data, rate, channels, bits / 8, (unsigned)frames, real};
    return ZOIB_OK;
}

static double sample(const uint8_t *p, unsigned width, int real)
{
    if (real) {
        float f;
        uint32_t u = le32(p);
        memcpy(&f, &u, 4);
        return f;
    }
    uint32_t x = 0;
    for (unsigned j = 0; j < width; ++j) x = x >> 8 | (uint32_t)p[j] << 24;
    return (int32_t)x * 0x1p-31;
}

/* Stereo doubles at the source rate. Mono feeds both sides. */
static zoib_result unpack(const struct pcm *src, double *x)
{
    unsigned stride = src->channels * src->width;
    for (unsigned n = 0; n < src->frames; ++n) {
        const uint8_t *p = src->data + (size_t)n * stride;
        x[2*n] = sample(p, src->width, src->real);
        x[2*n+1] = src->channels > 1 ? sample(p + src->width, src->width, src->real) : x[2*n];
        if (!isfinite(x[2*n]) || !isfinite(x[2*n+1])) return ZOIB_EBADMSG;
    }
    return ZOIB_OK;
}

static double bessel_i0(double x)
{
    double sum = 1, term = 1;
    for (int k = 1; k < 64 && term > 1e-17 * sum; ++k) {
        term *= (x / (2*k)) * (x / (2*k));
        sum += term;
    }
    return sum;
}

/* Kaiser-windowed sinc over |u| zero crossings of the lower rate. Cutoff
 * at 0.955 of its Nyquist frequency, stopband (about -90 dB) from Nyquist. */
static void kernel(double *table)
{
    const double rho = 0.955, beta = 9, pi = 3.14159265358979323846;
    for (int i = 0; i <= LOBES * STEPS; ++i) {
        double u = (double)i / STEPS, r = u / LOBES, a = pi * rho * u;
        double sinc = i ? sin(a) / a : 1;
        table[i] = rho * sinc * bessel_i0(beta * sqrt(1 - r*r)) / bessel_i0(beta);
    }
    table[LOBES * STEPS + 1] = 0;
}

/* Band-limited resampling to 48 kHz. These are filter coefficients, not a
 * waveform: scale by rate/48000 so that the passband gain is preserved. */
static double *resample(const double *x, unsigned frames, unsigned rate, unsigned *length)
{
    uint64_t out = ((uint64_t)frames * ZIR_RATE + rate - 1) / rate;
    double *y = malloc(out * 2 * sizeof *y);
    if (!y) return 0;
    *length = (unsigned)out;
    if (rate == ZIR_RATE) {
        memcpy(y, x, out * 2 * sizeof *y);
        return y;
    }
    double *table = malloc((LOBES * STEPS + 2) * sizeof *table);
    if (!table) {
        free(y);
        return 0;
    }
    kernel(table);
    double c = rate > ZIR_RATE ? (double)ZIR_RATE / rate : 1, radius = LOBES / c;
    double gain = c * rate / ZIR_RATE;
    for (uint64_t n = 0; n < out; ++n) {
        uint64_t whole = n * rate / ZIR_RATE;
        double t = whole + (double)(n * rate % ZIR_RATE) / ZIR_RATE;
        long first = (long)ceil(t - radius), last = (long)floor(t + radius);
        if (first < 0) first = 0;
        if (last > (long)frames - 1) last = (long)frames - 1;
        double l = 0, r = 0;
        for (long k = first; k <= last; ++k) {
            double u = fabs(t - k) * c * STEPS;
            unsigned i = (unsigned)u;
            if (i >= LOBES * STEPS) continue;
            double h = table[i] + (u - i) * (table[i+1] - table[i]);
            l += x[2*k] * h;
            r += x[2*k+1] * h;
        }
        y[2*n] = l * gain;
        y[2*n+1] = r * gain;
    }
    free(table);
    return y;
}

/* Pinking (Paul Kellett's economy filter, about -3 dB/octave), then the
 * ITU-R BS.1770 K-weighting biquads for 48 kHz. */
struct weighting { double p[3], x[2][2], y[2][2]; };

static double weigh(struct weighting *w, double x)
{
    static const double b[2][3] = {{1.53512485958697, -2.69169618940638, 1.19839281085285},
                                   {1, -2, 1}};
    static const double a[2][2] = {{-1.69065929318241, 0.73248077421585},
                                   {-1.99004745483398, 0.99007225036621}};
    w->p[0] = 0.99765 * w->p[0] + x * 0.0990460;
    w->p[1] = 0.96300 * w->p[1] + x * 0.2965164;
    w->p[2] = 0.57000 * w->p[2] + x * 1.0526913;
    x = w->p[0] + w->p[1] + w->p[2] + x * 0.1848;
    for (int i = 0; i < 2; ++i) {
        double v = b[i][0]*x + b[i][1]*w->x[i][0] + b[i][2]*w->x[i][1] - a[i][0]*w->y[i][0] - a[i][1]*w->y[i][1];
        w->x[i][1] = w->x[i][0];
        w->x[i][0] = x;
        w->y[i][1] = w->y[i][0];
        w->y[i][0] = v;
        x = v;
    }
    return x;
}

/* Weighted energy of one channel (stride 2), with 1 s for the filters to ring out. */
static double weighted(const double *x, unsigned frames)
{
    struct weighting w;
    memset(&w, 0, sizeof w);
    double sum = 0;
    for (unsigned n = 0; n < frames + ZIR_RATE; ++n) {
        double v = weigh(&w, n < frames ? x[2*n] : 0);
        sum += v * v;
    }
    return sum;
}

/* Loudness gain for a pink-like program: weighted energy against that of
 * a unit impulse, mean of both channels. */
static double loudness(const double *y, unsigned frames)
{
    static const double impulse[2] = {1, 1};
    return sqrt((weighted(y, frames) + weighted(y + 1, frames)) / 2 / weighted(impulse, 1));
}

static int ascending(const void *a, const void *b)
{
    double x = *(const double *)a, y = *(const double *)b;
    return (x > y) - (x < y);
}

static double median(const double *v, unsigned n, double *scratch)
{
    memcpy(scratch, v, n * sizeof *v);
    qsort(scratch, n, sizeof *v, ascending);
    return n & 1 ? scratch[n/2] : (scratch[n/2-1] + scratch[n/2]) / 2;
}

/* Least squares slope in dB per second. */
static double slope(const double *v, unsigned n)
{
    double mean = (n - 1) / 2.0, sum = 0, mt = 0, tt = 0;
    for (unsigned i = 0; i < n; ++i) sum += v[i];
    sum /= n;
    for (unsigned i = 0; i < n; ++i) {
        mt += (i - mean) * (v[i] - sum);
        tt += (i - mean) * (i - mean);
    }
    return tt ? mt / tt * (ZIR_RATE / WINDOW) : 0;
}

static unsigned crossing(const double *smooth, unsigned from, unsigned end, double level)
{
    while (from < end && smooth[from] > level) ++from;
    return from;
}

/* Find where the decay meets a flat noise floor. Returns the first frame
 * of the floor, 0 if there is none. See zoib.h for the rule. */
static unsigned knee(const double *y, unsigned frames, double *floor_db)
{
    unsigned n = frames / WINDOW, p = 0, end = n, k = 0;
    double *e = malloc(n * 4 * sizeof *e + 1), peak = 0;
    if (!e) return 0;
    double *db = e + n, *smooth = db + n, *scratch = smooth + n;
    for (unsigned i = 0; i < n; ++i) {
        double sum = 0;
        for (unsigned j = 2 * i * WINDOW; j < 2 * (i + 1) * WINDOW; ++j) sum += y[j] * y[j];
        e[i] = sum;
        if (sum > peak) {
            peak = sum;
            p = i;
        }
    }
    /* Digital silence at the end is not a noise floor. */
    while (end > p && e[end-1] < peak * 1e-12) --end;
    if (end - p < MIN_TAIL) goto none;
    for (unsigned i = 0; i < end; ++i) {
        double sum = 0;
        unsigned count = 0;
        for (unsigned j = i >= SMOOTH ? i - SMOOTH : 0; j <= i + SMOOTH && j < end; ++j, ++count)
            sum += e[j];
        db[i] = 10 * log10(fmax(e[i] / peak, 1e-15));
        smooth[i] = 10 * log10(fmax(sum / count / peak, 1e-15));
    }
    /* Start from the last quarter. The floor is the median level after the
     * smoothed envelope first comes within 3 dB of it. Iterate to settle. */
    double floor = median(db + p + 3 * (end - p) / 4, end - p - 3 * (end - p) / 4, scratch);
    for (int pass = 0; pass < 5; ++pass) {
        k = crossing(smooth, p, end, floor + 3);
        if (end - k < MIN_FLOOR) goto none;
        if (pass < 4) floor = median(db + k, end - k, scratch);
    }
    /* A floor is well under the peak and flat: it falls at most a quarter
     * as fast as the decay before it, and at most 10 dB/s. A decay that
     * runs to the end of the file falls as fast as before. */
    unsigned top = crossing(smooth, p, k, -5), bottom = crossing(smooth, top, k, floor + 10);
    double decay = bottom - top >= 5 ? slope(db + top, bottom - top) : 0;
    double tail = slope(db + k, end - k);
    if (floor > -30 || tail < -10 || tail < 0.25 * decay) goto none;
    *floor_db = floor;
    free(e);
    return k * WINDOW;
none:
    free(e);
    return 0;
}

zoib_result ir_cook(const struct zoib_blob *wav, void *out, size_t capacity,
                    size_t *size, struct ir_info *info)
{
    struct pcm src;
    if (!wav || !wav->bytes || !out || !size || !info) return ZOIB_EINVAL;
    if (wav->size > IR_WAV_LIMIT) return ZOIB_ELIMIT;
    zoib_result rc = parse(wav->bytes, wav->size, &src);
    if (rc != ZOIB_OK) return rc;
    double *x = malloc((size_t)src.frames * 2 * sizeof *x);
    if (!x) return ZOIB_ENOMEM;
    rc = unpack(&src, x);
    unsigned frames = 0;
    double *y = rc == ZOIB_OK ? resample(x, src.frames, src.rate, &frames) : 0;
    free(x);
    if (rc != ZOIB_OK) return rc;
    if (!y) return ZOIB_ENOMEM;

    struct ir_info r = {src.rate, src.channels, src.frames, 0, 0, 0, 0, 0};
    unsigned limit = frames < ZIR_FRAMES ? frames : ZIR_FRAMES;
    r.knee = knee(y, frames, &r.floor);
    r.cut = r.knee && r.knee < limit;
    r.length = r.cut ? r.knee : limit;
    /* Raised cosine to zero at the new end. */
    if (r.length < frames) {
        unsigned fade = r.length < FADE ? r.length : FADE;
        for (unsigned i = 0; i < fade; ++i) {
            double g = 0.5 - 0.5 * cos(3.14159265358979323846 * i / fade);
            y[2 * (r.length - 1 - i)] *= g;
            y[2 * (r.length - 1 - i) + 1] *= g;
        }
    }

    /* Same loudness gain for every IR, so switching IRs keeps the level. */
    double peak = 0, norm = TARGET / loudness(y, r.length);
    if (!isfinite(norm) || !(norm > 0)) {
        free(y);
        return ZOIB_ENOTSUP;
    }
    r.gain = 20 * log10(norm);
    for (unsigned i = 0; i < 2 * r.length; ++i) {
        y[i] *= norm;
        peak = fmax(peak, fabs(y[i]));
    }
    int shift;
    frexp(peak, &shift);
    size_t bytes = sizeof(struct zir_file) + 8u * r.length;
    rc = shift > ZIR_SHIFT ? ZOIB_ENOTSUP : capacity < bytes ? ZOIB_ELIMIT : ZOIB_OK;
    if (rc != ZOIB_OK) {
        free(y);
        return rc;
    }
    if (shift < -ZIR_SHIFT) shift = -ZIR_SHIFT;
    uint8_t *o = out;
    put32(o, ZIR_MAGIC);
    put32(o + 8, r.length);
    put32(o + 12, (uint32_t)shift);
    double scale = ldexp(1, 31 - shift);
    for (unsigned i = 0; i < 2 * r.length; ++i) {
        double v = nearbyint(y[i] * scale);
        put32(o + 16 + 4*i, v >= 0x1p31 ? INT32_MAX : v <= -0x1p31 ? -INT32_MAX : (int32_t)v);
    }
    free(y);
    put32(o + 4, ~zir_crc(~0u, o + 8, (unsigned)bytes - 8));
    *size = bytes;
    *info = r;
    return ZOIB_OK;
}

static zoib_result plug(const struct zoib_blob *src, const double *values, void *out, size_t *size,
                        struct asset_log *log)
{
    (void)values;
    struct ir_info info;
    zoib_result rc = ir_cook(src, out, IR_FILE_LIMIT, size, &info);
    if (rc != ZOIB_OK) return rc;
    if (info.knee)
        asset_line(log, ASSET_SUMMARY,
                   "%.2f s 48 kHz, gain %+.1f dB, from %u Hz %u ch %.2f s, floor %.0f dB at %.2f s%s",
                   info.length / 48000.0, info.gain, info.rate, info.channels,
                   (double)info.frames / info.rate, info.floor, info.knee / 48000.0,
                   info.cut ? ", cut" : "");
    else
        asset_line(log, ASSET_SUMMARY, "%.2f s 48 kHz, gain %+.1f dB, from %u Hz %u ch %.2f s",
                   info.length / 48000.0, info.gain, info.rate, info.channels,
                   (double)info.frames / info.rate);
    return ZOIB_OK;
}

static const struct zoib_asset_option options[] = {{ .name = NULL }};
const struct asset_compiler ir_compiler = {
    .kind = { .name = "ir", .extension = "ZIR", .input_limit = IR_WAV_LIMIT, .options = options },
    .output_limit = IR_FILE_LIMIT,
    .compile = plug,
};
