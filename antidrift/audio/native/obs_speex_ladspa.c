/*
 * OBS Studio "Speex (low CPU usage)" Noise Suppressor wrapped as a pure LADSPA plugin.
 * Dynamically loads libspeexdsp.so.1 at runtime (no speex-dev headers required) and runs
 * 10 ms frames identical to OBS noise-suppress-filter.c (SPEEX_PREPROCESS_SET_DENOISE +
 * SPEEX_PREPROCESS_SET_NOISE_SUPPRESS in -60..0 dB, default -30 dB).
 */

#include <dlfcn.h>
#include <math.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

/* Minimal LADSPA 1.1 ABI structs/flags (no ladspa.h dependency required) */
typedef float LADSPA_Data;
typedef int LADSPA_Properties;
typedef int LADSPA_PortDescriptor;
typedef void *LADSPA_Handle;

#define LADSPA_PROPERTY_HARD_RT_CAPABLE 0x4
#define LADSPA_PORT_INPUT   0x1
#define LADSPA_PORT_OUTPUT  0x2
#define LADSPA_PORT_CONTROL 0x4
#define LADSPA_PORT_AUDIO   0x8

#define LADSPA_HINT_BOUNDED_BELOW 0x1
#define LADSPA_HINT_BOUNDED_ABOVE 0x2
#define LADSPA_HINT_TOGGLED       0x4
#define LADSPA_HINT_INTEGER       0x20
#define LADSPA_HINT_DEFAULT_MINIMUM 0x40
#define LADSPA_HINT_DEFAULT_MIDDLE  0x100
#define LADSPA_HINT_DEFAULT_0       0x200

typedef struct {
    int HintDescriptor;
    LADSPA_Data LowerBound;
    LADSPA_Data UpperBound;
} LADSPA_PortRangeHint;

typedef struct _LADSPA_Descriptor {
    unsigned long UniqueID;
    const char *Label;
    LADSPA_Properties Properties;
    const char *Name;
    const char *Maker;
    const char *Copyright;
    unsigned long PortCount;
    const LADSPA_PortDescriptor *PortDescriptors;
    const char *const *PortNames;
    const LADSPA_PortRangeHint *PortRangeHints;
    void *ImplementationData;
    LADSPA_Handle (*instantiate)(const struct _LADSPA_Descriptor *Descriptor, unsigned long SampleRate);
    void (*connect_port)(LADSPA_Handle Instance, unsigned long Port, LADSPA_Data *DataLocation);
    void (*activate)(LADSPA_Handle Instance);
    void (*run)(LADSPA_Handle Instance, unsigned long SampleCount);
    void (*run_adding)(LADSPA_Handle Instance, unsigned long SampleCount);
    void (*set_run_adding_gain)(LADSPA_Handle Instance, LADSPA_Data Gain);
    void (*deactivate)(LADSPA_Handle Instance);
    void (*cleanup)(LADSPA_Handle Instance);
} LADSPA_Descriptor;

/* SpeexDSP runtime symbols (from speex_preprocess.h) */
#define SPEEX_PREPROCESS_SET_DENOISE        0
#define SPEEX_PREPROCESS_SET_NOISE_SUPPRESS 18

typedef void *(*fn_speex_init)(int frame_size, int sampling_rate);
typedef void (*fn_speex_destroy)(void *st);
typedef int (*fn_speex_run)(void *st, int16_t *x);
typedef int (*fn_speex_ctl)(void *st, int request, void *ptr);

static void *g_speex_lib = NULL;
static fn_speex_init g_speex_init = NULL;
static fn_speex_destroy g_speex_destroy = NULL;
static fn_speex_run g_speex_run = NULL;
static fn_speex_ctl g_speex_ctl = NULL;

static int ensure_speex_loaded(void) {
    if (g_speex_init && g_speex_run && g_speex_ctl && g_speex_destroy) {
        return 1;
    }
    const char *candidates[] = {
        "libspeexdsp.so.1",
        "/usr/lib/x86_64-linux-gnu/libspeexdsp.so.1",
        "/usr/lib64/libspeexdsp.so.1",
        "/usr/lib/libspeexdsp.so.1",
        NULL,
    };
    for (int i = 0; candidates[i] != NULL; ++i) {
        void *h = dlopen(candidates[i], RTLD_NOW | RTLD_LOCAL);
        if (!h) continue;
        fn_speex_init p_init = (fn_speex_init)dlsym(h, "speex_preprocess_state_init");
        fn_speex_destroy p_dest = (fn_speex_destroy)dlsym(h, "speex_preprocess_state_destroy");
        fn_speex_run p_run = (fn_speex_run)dlsym(h, "speex_preprocess_run");
        fn_speex_ctl p_ctl = (fn_speex_ctl)dlsym(h, "speex_preprocess_ctl");
        if (p_init && p_dest && p_run && p_ctl) {
            g_speex_lib = h;
            g_speex_init = p_init;
            g_speex_destroy = p_dest;
            g_speex_run = p_run;
            g_speex_ctl = p_ctl;
            return 1;
        }
        dlclose(h);
    }
    return 0;
}

enum {
    PORT_INPUT = 0,
    PORT_OUTPUT = 1,
    PORT_SUPPRESS_DB = 2,
    PORT_BYPASS = 3,
    PORT_LATENCY = 4,
    PORT_COUNT = 5,
};

#define MAX_FRAME_SAMPLES 960

typedef struct {
    unsigned long sample_rate;
    int frame_size; /* 10 ms frame: sample_rate / 100 */
    void *speex_st;
    int last_suppress_db;
    int pos;
    float in_buf[MAX_FRAME_SAMPLES];
    float out_buf[MAX_FRAME_SAMPLES];
    int16_t pcm_buf[MAX_FRAME_SAMPLES];

    LADSPA_Data *in_port;
    LADSPA_Data *out_port;
    LADSPA_Data *suppress_port;
    LADSPA_Data *bypass_port;
    LADSPA_Data *latency_port;
} ObsSpeexState;

static LADSPA_Handle speex_instantiate(const LADSPA_Descriptor *desc, unsigned long sample_rate) {
    (void)desc;
    if (!ensure_speex_loaded()) {
        return NULL;
    }
    ObsSpeexState *s = (ObsSpeexState *)calloc(1, sizeof(ObsSpeexState));
    if (!s) return NULL;
    s->sample_rate = sample_rate > 0 ? sample_rate : 48000;
    int fs = (int)(s->sample_rate / 100); /* 480 @ 48kHz (10 ms) */
    if (fs < 80) fs = 80;
    if (fs > MAX_FRAME_SAMPLES) fs = MAX_FRAME_SAMPLES;
    s->frame_size = fs;
    s->last_suppress_db = -30;
    s->speex_st = g_speex_init(fs, (int)s->sample_rate);
    if (s->speex_st) {
        int on = 1;
        g_speex_ctl(s->speex_st, SPEEX_PREPROCESS_SET_DENOISE, &on);
        g_speex_ctl(s->speex_st, SPEEX_PREPROCESS_SET_NOISE_SUPPRESS, &s->last_suppress_db);
    }
    return (LADSPA_Handle)s;
}

static void speex_connect_port(LADSPA_Handle instance, unsigned long port, LADSPA_Data *data) {
    ObsSpeexState *s = (ObsSpeexState *)instance;
    if (!s) return;
    switch (port) {
        case PORT_INPUT: s->in_port = data; break;
        case PORT_OUTPUT: s->out_port = data; break;
        case PORT_SUPPRESS_DB: s->suppress_port = data; break;
        case PORT_BYPASS: s->bypass_port = data; break;
        case PORT_LATENCY: s->latency_port = data; break;
        default: break;
    }
}

static void speex_activate(LADSPA_Handle instance) {
    ObsSpeexState *s = (ObsSpeexState *)instance;
    if (!s) return;
    s->pos = 0;
    memset(s->in_buf, 0, sizeof(s->in_buf));
    memset(s->out_buf, 0, sizeof(s->out_buf));
    if (s->latency_port) {
        *(s->latency_port) = (LADSPA_Data)s->frame_size;
    }
}

static void speex_run(LADSPA_Handle instance, unsigned long sample_count) {
    ObsSpeexState *s = (ObsSpeexState *)instance;
    if (!s || !s->in_port || !s->out_port) return;

    int bypass = (s->bypass_port && *(s->bypass_port) >= 0.5f) ? 1 : 0;
    if (s->latency_port) {
        *(s->latency_port) = bypass ? 0.0f : (LADSPA_Data)s->frame_size;
    }

    int target_db = s->suppress_port ? (int)lroundf(*(s->suppress_port)) : -30;
    if (target_db < -60) target_db = -60;
    if (target_db > 0) target_db = 0;
    if (s->speex_st && target_db != s->last_suppress_db) {
        s->last_suppress_db = target_db;
        g_speex_ctl(s->speex_st, SPEEX_PREPROCESS_SET_NOISE_SUPPRESS, &target_db);
    }

    const LADSPA_Data *in = s->in_port;
    LADSPA_Data *out = s->out_port;
    const int fs = s->frame_size;

    for (unsigned long i = 0; i < sample_count; ++i) {
        float x = in[i];
        float delayed = s->out_buf[s->pos];
        s->in_buf[s->pos] = x;
        s->pos++;

        if (s->pos >= fs) {
            if (s->speex_st) {
                for (int k = 0; k < fs; ++k) {
                    float v = s->in_buf[k] * 32767.0f;
                    if (v > 32767.0f) v = 32767.0f;
                    else if (v < -32768.0f) v = -32768.0f;
                    s->pcm_buf[k] = (int16_t)v;
                }
                g_speex_run(s->speex_st, s->pcm_buf);
                for (int k = 0; k < fs; ++k) {
                    s->out_buf[k] = (float)s->pcm_buf[k] / 32768.0f;
                }
            } else {
                memcpy(s->out_buf, s->in_buf, (size_t)fs * sizeof(float));
            }
            s->pos = 0;
        }

        out[i] = bypass ? x : delayed;
    }
}

static void speex_cleanup(LADSPA_Handle instance) {
    ObsSpeexState *s = (ObsSpeexState *)instance;
    if (!s) return;
    if (s->speex_st && g_speex_destroy) {
        g_speex_destroy(s->speex_st);
    }
    free(s);
}

static const LADSPA_PortDescriptor g_ports[PORT_COUNT] = {
    LADSPA_PORT_INPUT | LADSPA_PORT_AUDIO,
    LADSPA_PORT_OUTPUT | LADSPA_PORT_AUDIO,
    LADSPA_PORT_INPUT | LADSPA_PORT_CONTROL,
    LADSPA_PORT_INPUT | LADSPA_PORT_CONTROL,
    LADSPA_PORT_OUTPUT | LADSPA_PORT_CONTROL,
};

static const char *const g_port_names[PORT_COUNT] = {
    "Input",
    "Output",
    "Suppression Level (dB)",
    "Bypass",
    "latency",
};

static const LADSPA_PortRangeHint g_port_hints[PORT_COUNT] = {
    {0, 0.0f, 0.0f},
    {0, 0.0f, 0.0f},
    {LADSPA_HINT_BOUNDED_BELOW | LADSPA_HINT_BOUNDED_ABOVE | LADSPA_HINT_INTEGER | LADSPA_HINT_DEFAULT_MIDDLE, -60.0f, 0.0f},
    {LADSPA_HINT_BOUNDED_BELOW | LADSPA_HINT_BOUNDED_ABOVE | LADSPA_HINT_TOGGLED | LADSPA_HINT_DEFAULT_0, 0.0f, 1.0f},
    {0, 0.0f, 0.0f},
};

static LADSPA_Descriptor g_desc = {
    9354881UL,
    "obs_speex_denoise",
    LADSPA_PROPERTY_HARD_RT_CAPABLE,
    "OBS Speex Noise Suppression (Mono)",
    "Anti-Drift Studio (SpeexDSP)",
    "BSD",
    PORT_COUNT,
    g_ports,
    g_port_names,
    g_port_hints,
    NULL,
    speex_instantiate,
    speex_connect_port,
    speex_activate,
    speex_run,
    NULL,
    NULL,
    NULL,
    speex_cleanup,
};

const LADSPA_Descriptor *ladspa_descriptor(unsigned long index) {
    return (index == 0) ? &g_desc : NULL;
}
