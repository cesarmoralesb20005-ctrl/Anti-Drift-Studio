"""Configuration, V8S presets, and DSP math for the V8S Microphone Console."""

from __future__ import annotations

import json
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any


def default_mic_config_path() -> Path:
    """Return persistent JSON config path for the microphone console."""
    return Path.home() / ".config" / "antidrift-studio" / "mic_console.json"


# V8S-inspired voice presets (Bass/Mid/Treble in dB, Echo/Comp in %, Gate in dB)
MIC_PRESETS: dict[str, dict[str, Any]] = {
    "Primal Sound": {
        "label": "Primal Sound (Original)",
        "bass_db": 0.0,
        "mid_db": 1.0,
        "treble_db": 1.0,
        "echo_pct": 0,
        "comp_pct": 20,
        "gate_threshold_db": -46,
    },
    "Pro": {
        "label": "Pro (Voz Estudio / Discord)",
        "bass_db": 3.5,
        "mid_db": 2.0,
        "treble_db": 3.0,
        "echo_pct": 5,
        "comp_pct": 48,
        "gate_threshold_db": -42,
    },
    "Pop": {
        "label": "Pop (Streaming Brillante)",
        "bass_db": 2.0,
        "mid_db": 3.0,
        "treble_db": 5.0,
        "echo_pct": 18,
        "comp_pct": 35,
        "gate_threshold_db": -45,
    },
    "Karaoke": {
        "label": "Karaoke (Eco / Canto)",
        "bass_db": 1.5,
        "mid_db": 1.0,
        "treble_db": 3.5,
        "echo_pct": 52,
        "comp_pct": 32,
        "gate_threshold_db": -48,
    },
    "EMC": {
        "label": "EMC (Locución / Animador)",
        "bass_db": 4.5,
        "mid_db": 4.0,
        "treble_db": 2.5,
        "echo_pct": 12,
        "comp_pct": 62,
        "gate_threshold_db": -40,
    },
}


@dataclass
class MicConsoleConfig:
    """Persistent state for the V8S Microphone Console & Noise Isolation."""

    enabled: bool = False
    target_source: str = ""
    previous_default_source: str = ""
    voice_mode: str = "Primal Sound"

    mic_gain_pct: int = 100       # 0..200%
    echo_pct: int = 0             # 0..100%
    treble_db: float = 1.0        # -12..+12 dB
    mid_db: float = 1.0           # -12..+12 dB
    bass_db: float = 0.0          # -12..+12 dB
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
        self.treble_db = round(max(-12.0, min(12.0, float(self.treble_db))), 1)
        self.mid_db = round(max(-12.0, min(12.0, float(self.mid_db))), 1)
        self.bass_db = round(max(-12.0, min(12.0, float(self.bass_db))), 1)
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


def compute_mic_dsp_params(cfg: MicConsoleConfig) -> dict[str, float]:
    """Compute exact PipeWire filter-chain & LADSPA parameters from MicConsoleConfig."""
    c = MicConsoleConfig(**asdict(cfg)).sanitized()

    # High-pass filter cuts sub-bass desk thumps / AC hum without thinning male voice fundamentals (~80-120 Hz)
    hp_freq = 65.0 if (c.noise_reduction or c.gate_enabled) else 25.0

    # OBS Noise Suppression modes:
    # - "rnnoise" (OBS Avanzado): neural net active (Dry Mix = 0.0), Speex bypassed
    # - "speex"   (OBS Normal):   SpeexDSP active (Bypass = 0.0), RNNoise dry passthrough
    rnnoise_active = c.noise_reduction and c.nr_mode == "rnnoise"
    speex_active = c.noise_reduction and c.nr_mode == "speex"
    rnnoise_dry_mix = 0.0 if rnnoise_active else 1.0
    rnnoise_vad = float(c.rnnoise_vad_pct) if rnnoise_active else 0.0
    speex_bypass = 0.0 if speex_active else 1.0
    speex_suppress_db = float(c.speex_level_db)

    # OBS Hysteresis Noise Gate (obs_gate_ladspa.so -> digital zero silence when closed)
    obs_gate_bypass = 0.0 if c.gate_enabled else 1.0

    # Legacy gate_1410 fallback parameters (only used if obs_gate_ladspa.so missing)
    gate_bypass = 0.0 if c.gate_enabled else 1.0
    gate_thresh = float(c.gate_close_db)

    # Compressor (sc4m_1916.so): gentle voice leveling + presence makeup
    comp_t = max(0.0, min(1.0, c.comp_pct / 100.0))
    comp_thresh_db = round(-6.0 - 18.0 * comp_t, 1)  # -6..-24 dB
    comp_ratio = round(1.0 + 4.5 * comp_t, 2)        # 1.0..5.5:1
    comp_makeup_db = round(5.5 * comp_t, 2)          # 0..+5.5 dB

    # Echo / Reverb (plate_1423.so): smooth vocal reverb
    echo_t = max(0.0, min(1.0, c.echo_pct / 100.0))
    echo_wet = round(0.45 * (echo_t ** 1.15), 3)     # 0.0..0.45 so voice stays intelligible
    echo_time = round(0.35 + 2.35 * echo_t, 2)       # 0.35..2.70 s
    echo_damp = 0.38

    # Master output multiplier = Mic knob * Record knob (0 when muted)
    if c.muted:
        output_mult = 0.0
    else:
        mic_lin = c.mic_gain_pct / 100.0
        rec_lin = c.record_pct / 100.0
        output_mult = round(min(3.0, mic_lin * rec_lin), 4)

    return {
        "hp_freq": hp_freq,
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
        "bass_db": float(c.bass_db),
        "mid_db": float(c.mid_db),
        "treble_db": float(c.treble_db),
        "comp_thresh_db": comp_thresh_db,
        "comp_ratio": comp_ratio,
        "comp_makeup_db": comp_makeup_db,
        "echo_wet": echo_wet,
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
    cfg.echo_pct = int(preset["echo_pct"])
    cfg.comp_pct = int(preset["comp_pct"])
    cfg.gate_threshold_db = int(preset["gate_threshold_db"])
    return cfg.sanitized()


def load_mic_config(path: Path | None = None) -> MicConsoleConfig:
    """Load persisted microphone console config from disk."""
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
