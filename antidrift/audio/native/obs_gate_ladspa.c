/*
 * OBS Studio-style Hysteresis Noise Gate wrapped as a pure LADSPA plugin.
 * Matches OBS noise-gate-filter.c controls:
 *   - Open Threshold (dB): -80..0 (default -30 dB)
 *   - Close Threshold (dB): -85..-2 (default -38 dB, clamped <= Open Threshold)
 *   - Attack (ms): 1..250 (default 20 ms)
 *   - Hold (ms): 10..1000 (default 200 ms)
 *   - Release (ms): 10..1000 (default 160 ms)
 *   - Bypass: 0 = Active gate (true -inf digital zero when closed), 1 = Bypass
 */

#include <math.h>
#include <stdlib.h>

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
#define LADSPA_HINT_DEFAULT_MIDDLE 0x100
#define LADSPA_HINT_DEFAULT_0     0x200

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

enum {
    PORT_INPUT = 0,
    PORT_OUTPUT = 1,
    PORT_OPEN_DB = 2,
    PORT_CLOSE_DB = 3,
    PORT_ATTACK_MS = 4,
    PORT_HOLD_MS = 5,
    PORT_RELEASE_MS = 6,
    PORT_BYPASS = 7,
    PORT_COUNT = 8,
};

typedef struct {
    float sample_rate;
    float env;
    float gain;
    int is_open;
    float hold_timer_s;

    LADSPA_Data *in_port;
    LADSPA_Data *out_port;
    LADSPA_Data *open_db_port;
    LADSPA_Data *close_db_port;
    LADSPA_Data *attack_ms_port;
    LADSPA_Data *hold_ms_port;
    LADSPA_Data *release_ms_port;
    LADSPA_Data *bypass_port;
} ObsGateState;

static inline float clampf(float v, float lo, float hi) {
    return (v < lo) ? lo : ((v > hi) ? hi : v);
}

static LADSPA_Handle gate_instantiate(const LADSPA_Descriptor *desc, unsigned long sample_rate) {
    (void)desc;
    ObsGateState *s = (ObsGateState *)calloc(1, sizeof(ObsGateState));
    if (!s) return NULL;
    s->sample_rate = (sample_rate > 0) ? (float)sample_rate : 48000.0f;
    s->env = 0.0f;
    s->gain = 0.0f;
    s->is_open = 0;
    s->hold_timer_s = 0.0f;
    return (LADSPA_Handle)s;
}

static void gate_connect_port(LADSPA_Handle instance, unsigned long port, LADSPA_Data *data) {
    ObsGateState *s = (ObsGateState *)instance;
    if (!s) return;
    switch (port) {
        case PORT_INPUT: s->in_port = data; break;
        case PORT_OUTPUT: s->out_port = data; break;
        case PORT_OPEN_DB: s->open_db_port = data; break;
        case PORT_CLOSE_DB: s->close_db_port = data; break;
        case PORT_ATTACK_MS: s->attack_ms_port = data; break;
        case PORT_HOLD_MS: s->hold_ms_port = data; break;
        case PORT_RELEASE_MS: s->release_ms_port = data; break;
        case PORT_BYPASS: s->bypass_port = data; break;
        default: break;
    }
}

static void gate_activate(LADSPA_Handle instance) {
    ObsGateState *s = (ObsGateState *)instance;
    if (!s) return;
    s->env = 0.0f;
    s->gain = 0.0f;
    s->is_open = 0;
    s->hold_timer_s = 0.0f;
}

static void gate_run(LADSPA_Handle instance, unsigned long sample_count) {
    ObsGateState *s = (ObsGateState *)instance;
    if (!s || !s->in_port || !s->out_port) return;

    const int bypass = (s->bypass_port && *(s->bypass_port) >= 0.5f) ? 1 : 0;
    const LADSPA_Data *in = s->in_port;
    LADSPA_Data *out = s->out_port;

    if (bypass) {
        for (unsigned long i = 0; i < sample_count; ++i) {
            out[i] = in[i];
        }
        return;
    }

    const float sr = s->sample_rate;
    const float dt = 1.0f / sr;
    const float open_db = s->open_db_port ? clampf(*(s->open_db_port), -80.0f, 0.0f) : -30.0f;
    float close_db = s->close_db_port ? clampf(*(s->close_db_port), -85.0f, 0.0f) : -38.0f;
    if (close_db > open_db - 2.0f) {
        close_db = open_db - 2.0f;
    }
    const float attack_ms = s->attack_ms_port ? clampf(*(s->attack_ms_port), 1.0f, 250.0f) : 20.0f;
    const float hold_s = (s->hold_ms_port ? clampf(*(s->hold_ms_port), 0.0f, 1000.0f) : 200.0f) * 0.001f;
    const float release_ms = s->release_ms_port ? clampf(*(s->release_ms_port), 5.0f, 1000.0f) : 160.0f;

    const float open_lin = powf(10.0f, open_db / 20.0f);
    const float close_lin = powf(10.0f, close_db / 20.0f);

    /* Fast attack peak detector (~2 ms rise, ~35 ms decay) */
    const float det_att = expf(-1.0f / (0.002f * sr));
    const float det_rel = expf(-1.0f / (0.035f * sr));
    const float gain_att_step = dt / (attack_ms * 0.001f);
    const float gain_rel_step = dt / (release_ms * 0.001f);

    float env = s->env;
    float gain = s->gain;
    int is_open = s->is_open;
    float hold_timer = s->hold_timer_s;

    for (unsigned long i = 0; i < sample_count; ++i) {
        const float x = in[i];
        const float ax = fabsf(x);
        if (ax > env) {
            env = det_att * env + (1.0f - det_att) * ax;
        } else {
            env = det_rel * env + (1.0f - det_rel) * ax;
        }

        if (env >= open_lin) {
            is_open = 1;
            hold_timer = hold_s;
        } else if (is_open) {
            if (env >= close_lin) {
                hold_timer = hold_s;
            } else if (hold_timer > 0.0f) {
                hold_timer -= dt;
            } else {
                is_open = 0;
            }
        }

        if (is_open) {
            gain += gain_att_step;
            if (gain > 1.0f) gain = 1.0f;
        } else {
            gain -= gain_rel_step;
            if (gain < 0.0f) gain = 0.0f;
        }

        out[i] = x * gain;
    }

    s->env = (env < 1e-12f) ? 0.0f : env;
    s->gain = gain;
    s->is_open = is_open;
    s->hold_timer_s = hold_timer;
}

static void gate_cleanup(LADSPA_Handle instance) {
    free(instance);
}

static const LADSPA_PortDescriptor g_ports[PORT_COUNT] = {
    LADSPA_PORT_INPUT | LADSPA_PORT_AUDIO,
    LADSPA_PORT_OUTPUT | LADSPA_PORT_AUDIO,
    LADSPA_PORT_INPUT | LADSPA_PORT_CONTROL,
    LADSPA_PORT_INPUT | LADSPA_PORT_CONTROL,
    LADSPA_PORT_INPUT | LADSPA_PORT_CONTROL,
    LADSPA_PORT_INPUT | LADSPA_PORT_CONTROL,
    LADSPA_PORT_INPUT | LADSPA_PORT_CONTROL,
    LADSPA_PORT_INPUT | LADSPA_PORT_CONTROL,
};

static const char *const g_port_names[PORT_COUNT] = {
    "Input",
    "Output",
    "Open Threshold (dB)",
    "Close Threshold (dB)",
    "Attack (ms)",
    "Hold (ms)",
    "Release (ms)",
    "Bypass",
};

static const LADSPA_PortRangeHint g_port_hints[PORT_COUNT] = {
    {0, 0.0f, 0.0f},
    {0, 0.0f, 0.0f},
    {LADSPA_HINT_BOUNDED_BELOW | LADSPA_HINT_BOUNDED_ABOVE | LADSPA_HINT_INTEGER | LADSPA_HINT_DEFAULT_MIDDLE, -80.0f, 0.0f},
    {LADSPA_HINT_BOUNDED_BELOW | LADSPA_HINT_BOUNDED_ABOVE | LADSPA_HINT_INTEGER | LADSPA_HINT_DEFAULT_MIDDLE, -85.0f, -2.0f},
    {LADSPA_HINT_BOUNDED_BELOW | LADSPA_HINT_BOUNDED_ABOVE | LADSPA_HINT_INTEGER | LADSPA_HINT_DEFAULT_MIDDLE, 1.0f, 250.0f},
    {LADSPA_HINT_BOUNDED_BELOW | LADSPA_HINT_BOUNDED_ABOVE | LADSPA_HINT_INTEGER | LADSPA_HINT_DEFAULT_MIDDLE, 0.0f, 1000.0f},
    {LADSPA_HINT_BOUNDED_BELOW | LADSPA_HINT_BOUNDED_ABOVE | LADSPA_HINT_INTEGER | LADSPA_HINT_DEFAULT_MIDDLE, 5.0f, 1000.0f},
    {LADSPA_HINT_BOUNDED_BELOW | LADSPA_HINT_BOUNDED_ABOVE | LADSPA_HINT_TOGGLED | LADSPA_HINT_DEFAULT_0, 0.0f, 1.0f},
};

static LADSPA_Descriptor g_desc = {
    9354882UL,
    "obs_noise_gate",
    LADSPA_PROPERTY_HARD_RT_CAPABLE,
    "OBS Hysteresis Noise Gate (Mono)",
    "Anti-Drift Studio",
    "BSD",
    PORT_COUNT,
    g_ports,
    g_port_names,
    g_port_hints,
    NULL,
    gate_instantiate,
    gate_connect_port,
    gate_activate,
    gate_run,
    NULL,
    NULL,
    NULL,
    gate_cleanup,
};

const LADSPA_Descriptor *ladspa_descriptor(unsigned long index) {
    return (index == 0) ? &g_desc : NULL;
}
