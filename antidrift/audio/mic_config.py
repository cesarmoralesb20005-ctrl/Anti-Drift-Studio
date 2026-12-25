"""Configuration, V8S presets, and 7-band vocal parametric EQ math for the Microphone Console."""

from __future__ import annotations

import json
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .eq_config import biquad_coefficients, evaluate_biquad_filters_db


def default_mic_config_path() -> Path:
    """Return persistent JSON config path for the microphone console."""
    return Path.home() / ".config" / "antidrift-studio" / "mic_console.json"


# 7-band vocal parametric EQ calibrated specifically for spoken voice & headsets/V8S:
# Sub rumble/body, chest warmth, boxiness cut, nasal midrange, clarity presence, sibilance, air.
MIC_EQ_FREQS: tuple[int, ...] = (100, 180, 350, 950, 2800, 6000, 11000)
MIC_EQ_LABELS: tuple[str, ...] = ("100", "180", "350", "950", "2.8k", "6k", "11k")
MIC_EQ_ROLES: tuple[str, ...] = (
    "Sub",
    "Cuerpo",
    "Caja",
    "Nasal",
    "Pres.",
    "Sibil.",
    "Aire",
)
MIC_EQ_TYPES: tuple[str, ...] = (
    "lowshelf",
    "peaking",
    "peaking",
    "peaking",
    "peaking",
    "peaking",
    "highshelf",
)
MIC_EQ_Q: tuple[float, ...] = (0.707, 1.00, 1.35, 1.10, 1.10, 1.40, 0.707)

MIC_EQ_MIN_DB = -12.0
MIC_EQ_MAX_DB = 12.0


def _clamp_band_db(val: float) -> float:
    return round(max(MIC_EQ_MIN_DB, min(MIC_EQ_MAX_DB, float(val))), 1)


def clamp_mic_eq_bands(raw: object) -> list[float]:
    """Clamp and normalize a 7-band vocal EQ gain list."""
    if not isinstance(raw, (list, tuple)):
        return [0.0] * len(MIC_EQ_FREQS)
    out = [_clamp_band_db(v) for v in raw[: len(MIC_EQ_FREQS)]]
    while len(out) < len(MIC_EQ_FREQS):
        out.append(0.0)
    return out


def macro_to_eq_bands(bass_db: float, mid_db: float, treble_db: float) -> list[float]:
    """Project 3 coarse V8S tone knobs (Bass/Mid/Treble) onto the 7 vocal bands."""
    b = _clamp_band_db(bass_db)
    m = _clamp_band_db(mid_db)
    t = _clamp_band_db(treble_db)
    raw = [
        b * 0.70,
        b * 1.00,
        m * 0.55,
        m * 1.00,
        m * 0.35 + t * 0.60,
        t * 0.80,
        t * 1.00,
    ]
    return [_clamp_band_db(v) for v in raw]


def sync_macros_from_eq_bands(bands: list[float]) -> tuple[float, float, float]:
    """Summarize 7-band vocal EQ into Bass/Mid/Treble macro knob values."""
    g = clamp_mic_eq_bands(bands)
    bass = _clamp_band_db((g[0] + g[1]) * 0.5)
    mid = _clamp_band_db((g[2] + g[3]) * 0.5)
    treble = _clamp_band_db((g[4] + g[5] + g[6]) / 3.0)
    return bass, mid, treble


# V8S-inspired voice presets (Bass/Mid/Treble + crafted 7-band Vocal EQ + Echo/Comp/Gate)
MIC_PRESETS: dict[str, dict[str, Any]] = {
    "Primal Sound": {
        "label": "Primal Sound (Original)",
        "bass_db": 0.0,
        "mid_db": 0.0,
        "treble_db": 0.0,
        "eq_bands": [0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
        "eq_hpf_hz": 0,
        "echo_pct": 0,
        "comp_pct": 20,
        "gate_threshold_db": -46,
    },
    "Pro": {
        "label": "Pro (Voz Estudio / Discord)",
        "bass_db": 1.5,
        "mid_db": -1.5,
        "treble_db": 1.5,
        "eq_bands": [0.0, 2.5, -3.5, 0.0, 4.0, -1.5, 2.5],
        "eq_hpf_hz": 85,
        "echo_pct": 5,
        "comp_pct": 48,
        "gate_threshold_db": -42,
    },
    "Pop": {
        "label": "Pop (Streaming Brillante)",
        "bass_db": 1.0,
        "mid_db": -0.5,
        "treble_db": 3.5,
        "eq_bands": [0.5, 1.5, -2.0, 0.5, 4.0, 1.5, 4.5],
        "eq_hpf_hz": 80,
        "echo_pct": 18,
        "comp_pct": 35,
        "gate_threshold_db": -45,
    },
    "Karaoke": {
        "label": "Karaoke (Eco / Canto)",
        "bass_db": 1.5,
        "mid_db": -0.5,
        "treble_db": 2.0,
        "eq_bands": [1.0, 2.0, -1.5, 0.5, 2.5, 0.0, 3.5],
        "eq_hpf_hz": 75,
        "echo_pct": 52,
        "comp_pct": 32,
        "gate_threshold_db": -48,
    },
    "EMC": {
        "label": "EMC (Locución / Radio)",
        "bass_db": 3.5,
        "mid_db": -1.0,
        "treble_db": 1.5,
        "eq_bands": [2.5, 4.5, -3.5, 1.0, 4.5, -2.0, 2.0],
        "eq_hpf_hz": 75,
        "echo_pct": 12,
        "comp_pct": 62,
        "gate_threshold_db": -40,
    },
}

# Dedicated 7-band Vocal EQ quick presets (update EQ curve without overwriting Echo/Comp)
MIC_VOCAL_EQ_PRESETS: dict[str, dict[str, Any]] = {
    "Plano": {
        "bands": [0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
        "hpf_hz": 0,
        "desc": "Sin coloración tonal (solo reducción de ruido/dinámica).",
    },
    "Podcast Cálido": {
        "bands": [1.5, 4.0, -3.5, -1.0, 2.5, -2.0, 1.5],
        "hpf_hz": 80,
        "desc": "Realza cuerpo grave y presencia suave de micrófono de estudio.",
    },
    "Discord Nítido": {
        "bands": [-2.0, 0.5, -4.0, 0.5, 5.0, -1.5, 2.0],
        "hpf_hz": 95,
        "desc": "Corta encajonamiento y resalta la claridad vocal en llamadas.",
    },
    "Anti-Caja": {
        "bands": [-2.0, 0.0, -6.5, -2.5, 3.5, 0.0, 2.5],
        "hpf_hz": 90,
        "desc": "Elimina el tono hueco/nasal típico de diademas y micros económicos.",
    },
    "Suave / Anti-S": {
        "bands": [0.0, 2.5, -2.0, 0.0, 1.5, -5.5, -1.5],
        "hpf_hz": 75,
        "desc": "Controla sibilancias duras (6 kHz) manteniendo calidez natural.",
    },
}


@dataclass
class MicConsoleConfig:
    """Persistent state for the V8S Microphone Console, 7-band Vocal EQ & Noise Isolation."""

    enabled: bool = False
    target_source: str = ""
    previous_default_source: str = ""
    voice_mode: str = "Primal Sound"

    mic_gain_pct: int = 100       # 0..200%
    echo_pct: int = 0             # 0..100%
    treble_db: float = 0.0        # -12..+12 dB (macro summary / tilt)
    mid_db: float = 0.0           # -12..+12 dB
    bass_db: float = 0.0          # -12..+12 dB
    eq_bands: list[float] = field(default_factory=lambda: [0.0] * len(MIC_EQ_FREQS))
    eq_hpf_hz: int = 0            # 0 = Auto (65 Hz with NR/Gate, 25 Hz raw) | 40..160 Hz
    eq_bypass: bool = False
    auto_headroom: bool = True

    record_pct: int = 100         # 0..150%
    monitor_pct: int = 0          # 0..100%
    gate_threshold_db: int = -45  # -70..-15 dB
    comp_pct: int = 20            # 0..100%

    noise_reduction: bool = True
    nr_mode: str = "rnnoise"       # "rnnoise" (OBS Avanzado) | "speex" (OBS Normal)
    speex_level_db: int = -30      # -60..0 dB (OBS Speex default = -30 dB)
    rnnoise_vad_pct: int = 45      # 0..95 % (RNNoise VAD voice isolation)

    # OBS-style Hysteresis Noise Gate (Puerta Antirruidos)
    gate_enabled: bool = True
    gate_open_db: int = -30        # -80..0 dB (threshold to open mic)
    gate_close_db: int = -38       # -85..-2 dB (threshold to close mic)
    gate_attack_ms: int = 20       # 1..250 ms
    gate_hold_ms: int = 200        # 0..1000 ms
    gate_release_ms: int = 160     # 5..1000 ms

    muted: bool = False

    def sanitized(self) -> "MicConsoleConfig":
        """Clamp all parameters to safe audio ranges."""
        self.mic_gain_pct = max(0, min(200, int(self.mic_gain_pct)))
        self.echo_pct = max(0, min(100, int(self.echo_pct)))
        self.treble_db = _clamp_band_db(self.treble_db)
        self.mid_db = _clamp_band_db(self.mid_db)
        self.bass_db = _clamp_band_db(self.bass_db)
        self.eq_bands = clamp_mic_eq_bands(self.eq_bands)
        hpf = int(self.eq_hpf_hz or 0)
        self.eq_hpf_hz = 0 if hpf <= 0 else max(40, min(160, hpf))
        self.eq_bypass = bool(self.eq_bypass)
        self.auto_headroom = bool(self.auto_headroom)
        self.record_pct = max(0, min(150, int(self.record_pct)))
        self.monitor_pct = max(0, min(100, int(self.monitor_pct)))
        self.gate_threshold_db = max(-70, min(-15, int(self.gate_threshold_db)))
        self.comp_pct = max(0, min(100, int(self.comp_pct)))
        self.noise_reduction = bool(self.noise_reduction)
        if self.nr_mode not in ("rnnoise", "speex"):
            self.nr_mode = "rnnoise"
        self.speex_level_db = max(-60, min(0, int(self.speex_level_db)))
        self.rnnoise_vad_pct = max(0, min(95, int(self.rnnoise_vad_pct)))
        self.gate_enabled = bool(self.gate_enabled)
        self.gate_open_db = max(-80, min(0, int(self.gate_open_db)))
        self.gate_close_db = max(-85, min(-2, int(self.gate_close_db)))
        if self.gate_close_db > self.gate_open_db - 2:
            self.gate_close_db = max(-85, self.gate_open_db - 2)
        self.gate_attack_ms = max(1, min(250, int(self.gate_attack_ms)))
        self.gate_hold_ms = max(0, min(1000, int(self.gate_hold_ms)))
        self.gate_release_ms = max(5, min(1000, int(self.gate_release_ms)))
        self.muted = bool(self.muted)
        if not self.voice_mode:
            self.voice_mode = "Primal Sound"
        return self


def effective_mic_hpf_hz(cfg: MicConsoleConfig) -> float:
    """Return active high-pass cutoff frequency (Hz) honoring manual override or auto mode."""
    if cfg.eq_hpf_hz > 0:
        return float(max(40, min(160, int(cfg.eq_hpf_hz))))
    return 65.0 if (cfg.noise_reduction or cfg.gate_enabled) else 25.0


def compute_mic_eq_headroom_db(
    eq_bands: list[float], auto_headroom: bool, bypass: bool = False
) -> float:
    """Return pre-EQ headroom attenuation (dB) so EQ boosts don't slam the brickwall limiter."""
    if bypass or not auto_headroom or not eq_bands:
        return 0.0
    peak_pos = max(0.0, *(float(g) for g in eq_bands))
    if peak_pos <= 0.1:
        return 0.0
    # 65% peak compensation preserves natural perceived loudness while keeping peaks below 0 dBFS.
    return round(max(-8.0, -0.65 * peak_pos), 2)


def compute_mic_eq_curve_db(
    eq_bands: list[float],
    hpf_hz: float = 65.0,
    auto_headroom: bool = True,
    freqs_hz: list[float] | None = None,
    bypass: bool = False,
    sample_rate: float = 48000.0,
) -> list[float]:
    """Evaluate total 7-band vocal EQ + high-pass frequency response (dB)."""
    if freqs_hz is None:
        freqs_hz = [20.0 * (1000.0 ** (i / 119.0)) for i in range(120)]
    filters: list[tuple[float, float, float, float, float, float]] = []
    if hpf_hz >= 30.0:
        filters.append(biquad_coefficients("highpass", float(hpf_hz), 0.707, 0.0, sample_rate))
    if not bypass:
        gains = clamp_mic_eq_bands(eq_bands)
        for ftype, f0, q, g in zip(MIC_EQ_TYPES, MIC_EQ_FREQS, MIC_EQ_Q, gains):
            if abs(g) >= 1e-6:
                filters.append(biquad_coefficients(ftype, float(f0), q, g, sample_rate))
    trim_db = compute_mic_eq_headroom_db(eq_bands, auto_headroom, bypass=bypass)
    return evaluate_biquad_filters_db(filters, freqs_hz, trim_db, sample_rate)


def compute_mic_dsp_params(cfg: MicConsoleConfig) -> dict[str, Any]:
    """Compute PipeWire filter-chain & LADSPA parameters with studio gain staging."""
    c = MicConsoleConfig(**asdict(cfg)).sanitized()

    hp_freq = effective_mic_hpf_hz(c)

    # OBS Noise Suppression modes:
    # - "rnnoise" (OBS Avanzado): neural net active (Dry Mix = 0.0), Speex bypassed
    # - "speex"   (OBS Normal):   SpeexDSP active (Bypass = 0.0), RNNoise dry passthrough
    rnnoise_active = c.noise_reduction and c.nr_mode == "rnnoise"
    speex_active = c.noise_reduction and c.nr_mode == "speex"
    rnnoise_dry_mix = 0.0 if rnnoise_active else 1.0
    rnnoise_vad = float(c.rnnoise_vad_pct) if rnnoise_active else 0.0
    speex_bypass = 0.0 if speex_active else 1.0
    speex_suppress_db = float(c.speex_level_db)

    obs_gate_bypass = 0.0 if c.gate_enabled else 1.0
    gate_bypass = 0.0 if c.gate_enabled else 1.0
    gate_thresh = float(c.gate_close_db)

    # Pre-gain before compressor/Speex prevents starving low-output mics while avoiding int16 clipping
    mic_lin = c.mic_gain_pct / 100.0
    rec_lin = c.record_pct / 100.0
    if c.muted or mic_lin <= 0.0 or rec_lin <= 0.0:
        pre_gain_mult = 0.0
    else:
        # Mild pre-stage drive up to 1.45x (+3.2 dB) so Speex int16 doesn't clip before compression
        pre_gain_mult = round(
            mic_lin if mic_lin <= 1.0 else (1.0 + 0.45 * (mic_lin - 1.0)),
            4,
        )

    # Compressor (sc4m_1916.so): gentle voice leveling without squashing EQ contrast
    comp_t = max(0.0, min(1.0, c.comp_pct / 100.0))
    comp_thresh_db = round(-8.0 - 16.0 * comp_t, 1)  # -8..-24 dB
    comp_ratio = round(1.0 + 3.5 * comp_t, 2)        # 1.0..4.5:1
    comp_makeup_db = round(3.2 * comp_t, 2)          # 0..+3.2 dB (leaves headroom for EQ)

    # 7-band vocal EQ gains (0 dB when eq_bypass=True for instant A/B listening)
    eq_gains = [0.0] * len(MIC_EQ_FREQS) if c.eq_bypass else list(c.eq_bands)
    eq_headroom_db = compute_mic_eq_headroom_db(eq_gains, c.auto_headroom, bypass=c.eq_bypass)
    eq_trim_mult = round(10.0 ** (eq_headroom_db / 20.0), 4)

    # Dual-tap V8S Vocal Echo (early room slap + warm lowpassed feedback repeat)
    echo_t = max(0.0, min(1.0, c.echo_pct / 100.0))
    if echo_t <= 0.001:
        echo_wet = 0.0
        echo_slap_wet = 0.0
        echo_delay_s = 0.190
        echo_feedback = 0.0
        echo_slap_s = 0.068
        echo_slap_fb = 0.0
        echo_time = 0.35
    else:
        echo_wet = round(0.10 + 0.55 * (echo_t ** 0.9), 3)
        echo_slap_wet = round(0.06 + 0.24 * echo_t, 3)
        echo_delay_s = round(0.175 + 0.095 * echo_t, 4)
        echo_feedback = round(0.14 + 0.42 * (echo_t ** 0.85), 3)
        echo_slap_s = 0.068
        echo_slap_fb = round(0.12 + 0.18 * echo_t, 3)
        echo_time = round(0.35 + 2.35 * echo_t, 2)
    echo_damp = 0.38

    # Post-EQ output multiplier: divide out pre_gain_mult when >1 so total gain doesn't double-boost
    # into fastLookaheadLimiter and flatten the EQ curve.
    if c.muted or mic_lin <= 0.0 or rec_lin <= 0.0:
        output_mult = 0.0
    else:
        combined = mic_lin * rec_lin
        post_gain = combined / max(1.0, pre_gain_mult)
        output_mult = round(min(2.4, post_gain), 4)

    return {
        "hp_freq": hp_freq,
        "pre_gain_mult": pre_gain_mult,
        "rnnoise_dry_mix": rnnoise_dry_mix,
        "rnnoise_vad_pct": rnnoise_vad,
        "speex_bypass": speex_bypass,
        "speex_suppress_db": speex_suppress_db,
        "obs_gate_bypass": obs_gate_bypass,
        "obs_gate_open_db": float(c.gate_open_db),
        "obs_gate_close_db": float(c.gate_close_db),
        "obs_gate_attack_ms": float(c.gate_attack_ms),
        "obs_gate_hold_ms": float(c.gate_hold_ms),
        "obs_gate_release_ms": float(c.gate_release_ms),
        "gate_bypass": gate_bypass,
        "gate_thresh_db": gate_thresh,
        "eq_trim_mult": eq_trim_mult,
        "eq_headroom_db": eq_headroom_db,
        "eq_bands": eq_gains,
        "bass_db": float(c.bass_db),
        "mid_db": float(c.mid_db),
        "treble_db": float(c.treble_db),
        "comp_thresh_db": comp_thresh_db,
        "comp_ratio": comp_ratio,
        "comp_makeup_db": comp_makeup_db,
        "echo_wet": echo_wet,
        "echo_slap_wet": echo_slap_wet,
        "echo_delay_s": echo_delay_s,
        "echo_feedback": echo_feedback,
        "echo_slap_s": echo_slap_s,
        "echo_slap_fb": echo_slap_fb,
        "echo_time": echo_time,
        "echo_damp": echo_damp,
        "output_mult": output_mult,
        "monitor_mult": round(c.monitor_pct / 100.0, 4) if (c.enabled and not c.muted) else 0.0,
    }


def apply_preset_to_config(cfg: MicConsoleConfig, mode_name: str) -> MicConsoleConfig:
    """Apply one of the V8S voice modes onto cfg in place."""
    preset = MIC_PRESETS.get(mode_name)
    if not preset:
        return cfg
    cfg.voice_mode = mode_name
    cfg.bass_db = float(preset["bass_db"])
    cfg.mid_db = float(preset["mid_db"])
    cfg.treble_db = float(preset["treble_db"])
    cfg.eq_bands = clamp_mic_eq_bands(preset.get("eq_bands"))
    cfg.eq_hpf_hz = int(preset.get("eq_hpf_hz", 0))
    cfg.eq_bypass = False
    cfg.echo_pct = int(preset["echo_pct"])
    cfg.comp_pct = int(preset["comp_pct"])
    cfg.gate_threshold_db = int(preset["gate_threshold_db"])
    return cfg.sanitized()


def load_mic_config(path: Path | None = None) -> MicConsoleConfig:
    """Load persisted microphone console config from disk, migrating legacy 3-band configs."""
    target = path or default_mic_config_path()
    if not target.exists():
        return MicConsoleConfig()
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return MicConsoleConfig()
    except (OSError, json.JSONDecodeError):
        return MicConsoleConfig()

    cfg = MicConsoleConfig()
    for field_name in asdict(cfg):
        if field_name in raw:
            setattr(cfg, field_name, raw[field_name])

    # Migrate legacy 3-band configs that don't yet store eq_bands
    if "eq_bands" not in raw:
        preset = MIC_PRESETS.get(cfg.voice_mode)
        if preset and "eq_bands" in preset:
            cfg.eq_bands = clamp_mic_eq_bands(preset["eq_bands"])
        else:
            cfg.eq_bands = macro_to_eq_bands(cfg.bass_db, cfg.mid_db, cfg.treble_db)
    return cfg.sanitized()


def save_mic_config(cfg: MicConsoleConfig, path: Path | None = None) -> None:
    """Atomically persist microphone console configuration."""
    target = path or default_mic_config_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    clean = MicConsoleConfig(**asdict(cfg)).sanitized()
    payload = json.dumps(asdict(clean), indent=2, ensure_ascii=False)
    fd, tmp_name = tempfile.mkstemp(prefix=".mic_cfg_", suffix=".tmp", dir=str(target.parent))
    try:
        with open(fd, "w", encoding="utf-8") as handle:
            handle.write(payload)
        Path(tmp_name).replace(target)
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise
