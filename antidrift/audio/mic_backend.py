"""PipeWire virtual microphone DSP, WebRTC noise suppression, and monitoring backend."""

from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

from .mic_config import (
    MIC_EQ_FREQS,
    MIC_EQ_Q,
    MIC_EQ_TYPES,
    MicConsoleConfig,
    compute_mic_dsp_params,
)

MIC_SOURCE_NAME = "antidrift_mic_source"
MIC_SOURCE_DESC = "Anti-Drift V8S Mic"
MIC_AEC_SOURCE_NAME = "antidrift_mic_aec_src"
MIC_AEC_CAP_NAME = "antidrift_mic_raw_cap"
MIC_CAP_NAME = "antidrift_mic_cap"
MIC_MON_CAP_NAME = "antidrift_mic_monitor_in"
MIC_MON_OUT_NAME = "antidrift_mic_monitor_out"

MIC_DIR = Path.home() / ".config" / "antidrift-studio"
MIC_CONF_PATH = MIC_DIR / "mic-filter-chain.conf"
MIC_PID_PATH = MIC_DIR / "mic-pipewire.pid"
MIC_SERVICE_NAME = "antidrift-mic.service"
MIC_SERVICE_PATH = Path.home() / ".config" / "systemd" / "user" / MIC_SERVICE_NAME

_NATIVE_LADSPA_DIR = Path(__file__).resolve().parent / "native"
_LADSPA_DIRS = (
    str(_NATIVE_LADSPA_DIR),
    "/usr/lib/ladspa",
    "/usr/lib64/ladspa",
    "/usr/lib/x86_64-linux-gnu/ladspa",
)


@dataclass
class AudioSourceInfo:
    """One physical or virtual audio input microphone source."""

    name: str
    description: str
    volume_pct: int = 100
    muted: bool = False
    is_default: bool = False
    is_console_source: bool = False


@dataclass
class MicBackendStatus:
    """Live runtime state of the virtual V8S microphone console."""

    active: bool
    backend: str  # pipewire | unavailable
    source_name: str
    target_source: str
    message: str


def _run(cmd: list[str], timeout: float = 4.0) -> tuple[int, str, str]:
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return res.returncode, res.stdout.strip(), res.stderr.strip()
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError) as exc:
        return 1, "", str(exc)


_AUTO_BUILD_PLUGINS: dict[str, tuple[str, tuple[str, ...]]] = {
    "obs_speex_ladspa.so": ("obs_speex_ladspa.c", ("-ldl", "-lm")),
    "obs_gate_ladspa.so": ("obs_gate_ladspa.c", ("-lm",)),
}


def _find_ladspa_plugin(filename: str) -> str | None:
    if filename in _AUTO_BUILD_PLUGINS:
        target_so = _NATIVE_LADSPA_DIR / filename
        src_name, libs = _AUTO_BUILD_PLUGINS[filename]
        src_c = _NATIVE_LADSPA_DIR / src_name
        if not target_so.exists() and src_c.exists() and shutil.which("gcc"):
            _run(
                ["gcc", "-O3", "-shared", "-fPIC", str(src_c), *libs, "-o", str(target_so)],
                timeout=10.0,
            )
    for base in _LADSPA_DIRS:
        cand = Path(base) / filename
        if cand.exists():
            return str(cand)
    return None


def _is_pipewire_session() -> bool:
    rc, out, _ = _run(["pactl", "info"])
    return rc == 0 and "PipeWire" in out


def get_default_source_name() -> str:
    """Return current default PulseAudio/PipeWire source name."""
    rc, out, _ = _run(["pactl", "get-default-source"])
    if rc == 0 and out:
        return out.strip()
    rc, out, _ = _run(["pactl", "info"])
    if rc == 0:
        for line in out.splitlines():
            if line.startswith("Default Source:"):
                return line.split(":", 1)[1].strip()
    return ""


def _parse_volume_pct(raw_vol: dict) -> int:
    if not isinstance(raw_vol, dict) or not raw_vol:
        return 100
    vals: list[int] = []
    for ch in raw_vol.values():
        if isinstance(ch, dict) and isinstance(ch.get("value_percent"), str):
            num = ch["value_percent"].strip().rstrip("%")
            try:
                vals.append(int(num))
            except ValueError:
                pass
    return round(sum(vals) / len(vals)) if vals else 100


def _friendly_source_description(item: dict, fallback_name: str) -> str:
    props = item.get("properties") if isinstance(item.get("properties"), dict) else {}
    raw_desc = str(item.get("description") or "").strip()
    if raw_desc in ("", "(null)", "null"):
        raw_desc = ""
    return (
        raw_desc
        or str(props.get("node.description") or "").strip()
        or str(props.get("device.description") or "").strip()
        or str(props.get("alsa.card_name") or "").strip()
        or str(props.get("node.nick") or "").strip()
        or fallback_name
    )


def list_physical_sources() -> list[AudioSourceInfo]:
    """Enumerate real hardware microphone inputs (excluding monitors & internal nodes)."""
    default_source = get_default_source_name()
    rc, out, _ = _run(["pactl", "-f", "json", "list", "sources"])
    if rc != 0 or not out:
        return []
    try:
        raw_sources = json.loads(out)
    except json.JSONDecodeError:
        return []

    sources: list[AudioSourceInfo] = []
    for item in raw_sources:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name", ""))
        if (
            not name
            or name.endswith(".monitor")
            or name.startswith("antidrift_mic_")
            or name == MIC_SOURCE_NAME
        ):
            continue
        desc = _friendly_source_description(item, name)
        sources.append(
            AudioSourceInfo(
                name=name,
                description=desc,
                volume_pct=_parse_volume_pct(item.get("volume", {})),
                muted=bool(item.get("mute", False)),
                is_default=(name == default_source),
                is_console_source=(name == MIC_SOURCE_NAME),
            )
        )
    return sources


def resolve_target_source(cfg: MicConsoleConfig) -> str:
    """Pick hardware mic target: configured source, then previous default, then V8S/first mic."""
    phys = list_physical_sources()
    if not phys:
        return ""
    names = {s.name for s in phys}
    if cfg.target_source and cfg.target_source in names:
        return cfg.target_source
    if cfg.previous_default_source and cfg.previous_default_source in names:
        return cfg.previous_default_source
    for s in phys:
        if "v8s" in s.name.lower() or "v8s" in s.description.lower():
            return s.name
    for s in phys:
        if s.is_default:
            return s.name
    return phys[0].name


def move_all_source_outputs_to(source_name: str) -> None:
    """Route external recording apps (Discord, OBS, browser) to source_name cleanly."""
    if not source_name:
        return
    rc, out, _ = _run(["pactl", "-f", "json", "list", "source-outputs"])
    if rc == 0 and out:
        try:
            outputs = json.loads(out)
        except json.JSONDecodeError:
            outputs = None
        if isinstance(outputs, list):
            for item in outputs:
                if not isinstance(item, dict):
                    continue
                idx = item.get("index")
                props = item.get("properties") if isinstance(item.get("properties"), dict) else {}
                node_name = str(props.get("node.name") or "")
                media_name = str(props.get("media.name") or "")
                # Never hijack our own capture nodes or VU meter streams
                if (
                    node_name.startswith("antidrift_")
                    or node_name.startswith("echo-cancel")
                    or "Anti-Drift" in media_name
                ):
                    continue
                if isinstance(idx, int):
                    _run(["pactl", "move-source-output", str(idx), source_name])
            return
    rc, out, _ = _run(["pactl", "list", "short", "source-outputs"])
    if rc != 0:
        return
    for line in out.splitlines():
        if "antidrift_" in line or "echo-cancel" in line:
            continue
        parts = line.split("\t")
        if parts and parts[0].strip().isdigit():
            _run(["pactl", "move-source-output", parts[0].strip(), source_name])


def console_source_exists() -> bool:
    """Check whether antidrift_mic_source is currently live in PipeWire."""
    rc, out, _ = _run(["pactl", "list", "short", "sources"])
    if rc != 0:
        return False
    return any(MIC_SOURCE_NAME in line for line in out.splitlines())


def unmute_physical_source(source_name: str) -> None:
    """Ensure underlying physical mic is not hardware-muted at ALSA/PipeWire level."""
    if source_name:
        _run(["pactl", "set-source-mute", source_name, "0"])


def get_source_volume_pct(source_name: str) -> int:
    """Read current PipeWire/PulseAudio volume % for the selected physical mic."""
    if not source_name:
        return 100
    rc, out, _ = _run(["pactl", "get-source-volume", source_name])
    if rc == 0 and "%" in out:
        for tok in out.split():
            if tok.endswith("%"):
                try:
                    return max(0, min(150, int(tok.rstrip("%"))))
                except ValueError:
                    pass
    return 100


def set_source_volume_pct(source_name: str, pct: int) -> None:
    """Adjust hardware input volume % cleanly (helps reduce analog headset boost echo)."""
    if not source_name:
        return
    clamped = max(0, min(150, int(pct)))
    _run(["pactl", "set-source-volume", source_name, f"{clamped}%"])


def generate_pipewire_mic_conf(cfg: MicConsoleConfig, target_source: str = "") -> str:
    """Generate PipeWire filter-chain config with OBS RNNoise, Speex, OBS Gate, EQ & Monitor."""
    dsp = compute_mic_dsp_params(cfg)

    rnnoise_so = _find_ladspa_plugin("librnnoise_ladspa.so")
    speex_so = _find_ladspa_plugin("obs_speex_ladspa.so")
    obs_gate_so = _find_ladspa_plugin("obs_gate_ladspa.so")
    gate_so = None if obs_gate_so else _find_ladspa_plugin("gate_1410.so")
    comp_so = _find_ladspa_plugin("sc4m_1916.so")
    limit_so = _find_ladspa_plugin("fast_lookahead_limiter_1913.so")

    # ── Build linear voice DSP graph nodes ──
    nodes: list[str] = [
        '                    { type = builtin name = mic_in label = copy }',
        f'                    {{ type = builtin name = mic_pre label = linear control = {{ "Mult" = {dsp["pre_gain_mult"]:.4f} }} }}',
        f'                    {{ type = builtin name = mic_hp label = bq_highpass control = {{ "Freq" = {dsp["hp_freq"]:.1f} "Q" = 0.707 }} }}',
    ]
    chain_ports: list[tuple[str, str]] = [
        ("mic_in:In", "mic_in:Out"),
        ("mic_pre:In", "mic_pre:Out"),
        ("mic_hp:In", "mic_hp:Out"),
    ]

    if rnnoise_so:
        nodes.append(
            f'                    {{ type = ladspa name = mic_rnnoise plugin = "{rnnoise_so}" label = "noise_suppressor_mono" control = {{ '
            f'"VAD Threshold (%)" = {dsp["rnnoise_vad_pct"]:.1f} "VAD Grace Period (ms)" = 200.0 '
            f'"Retroactive VAD Grace (ms)" = 20.0 "Dry Mix" = {dsp["rnnoise_dry_mix"]:.2f} }} }}'
        )
        chain_ports.append(("mic_rnnoise:Input", "mic_rnnoise:Output"))

    if speex_so:
        nodes.append(
            f'                    {{ type = ladspa name = mic_speex plugin = "{speex_so}" label = "obs_speex_denoise" control = {{ '
            f'"Suppression Level (dB)" = {dsp["speex_suppress_db"]:.1f} "Bypass" = {dsp["speex_bypass"]:.1f} }} }}'
        )
        chain_ports.append(("mic_speex:Input", "mic_speex:Output"))

    if obs_gate_so:
        nodes.append(
            f'                    {{ type = ladspa name = mic_obs_gate plugin = "{obs_gate_so}" label = "obs_noise_gate" control = {{ '
            f'"Open Threshold (dB)" = {dsp["obs_gate_open_db"]:.1f} '
            f'"Close Threshold (dB)" = {dsp["obs_gate_close_db"]:.1f} '
            f'"Attack (ms)" = {dsp["obs_gate_attack_ms"]:.1f} '
            f'"Hold (ms)" = {dsp["obs_gate_hold_ms"]:.1f} '
            f'"Release (ms)" = {dsp["obs_gate_release_ms"]:.1f} '
            f'"Bypass" = {dsp["obs_gate_bypass"]:.1f} }} }}'
        )
        chain_ports.append(("mic_obs_gate:Input", "mic_obs_gate:Output"))
    elif gate_so:
        nodes.append(
            f'                    {{ type = ladspa name = mic_gate plugin = "{gate_so}" label = "gate" control = {{ '
            f'"Threshold (dB)" = {dsp["gate_thresh_db"]:.1f} "Attack (ms)" = 5.0 "Hold (ms)" = 180.0 '
            f'"Decay (ms)" = 160.0 "Range (dB)" = -90.0 '
            f'"Output select (-1 = key listen, 0 = gate, 1 = bypass)" = {dsp["gate_bypass"]:.1f} }} }}'
        )
        chain_ports.append(("mic_gate:Input", "mic_gate:Output"))

    if comp_so:
        nodes.append(
            f'                    {{ type = ladspa name = mic_comp plugin = "{comp_so}" label = "sc4m" control = {{ '
            f'"Threshold level (dB)" = {dsp["comp_thresh_db"]:.1f} "Ratio (1:n)" = {dsp["comp_ratio"]:.2f} '
            f'"Makeup gain (dB)" = {dsp["comp_makeup_db"]:.2f} }} }}'
        )
        chain_ports.append(("mic_comp:Input", "mic_comp:Output"))

    # 7-band vocal parametric EQ + pre-EQ auto-headroom trim AFTER compressor
    nodes.append(
        f'                    {{ type = builtin name = mic_eq_trim label = linear control = {{ "Mult" = {dsp["eq_trim_mult"]:.4f} }} }}'
    )
    chain_ports.append(("mic_eq_trim:In", "mic_eq_trim:Out"))

    for idx, (ftype, freq, q, gain_db) in enumerate(
        zip(MIC_EQ_TYPES, MIC_EQ_FREQS, MIC_EQ_Q, dsp["eq_bands"])
    ):
        node_name = f"mic_eq_{idx}"
        label = f"bq_{ftype}"
        nodes.append(
            f'                    {{ type = builtin name = {node_name} label = {label} control = {{ "Freq" = {float(freq):.1f} "Q" = {float(q):.3f} "Gain" = {float(gain_db):.2f} }} }}'
        )
        chain_ports.append((f"{node_name}:In", f"{node_name}:Out"))

    # Built-in PipeWire dual-tap V8S Vocal Echo (dry passthrough + warm lowpassed echo + room slap)
    nodes.extend([
        '                    { type = builtin name = mic_echo_in label = copy }',
        f'                    {{ type = builtin name = mic_echo_dly label = delay config = {{ "max-delay" = 1 }} control = {{ "Delay (s)" = {dsp["echo_delay_s"]:.4f} "Feedback" = {dsp["echo_feedback"]:.3f} "Feedforward" = 0.0 }} }}',
        '                    { type = builtin name = mic_echo_lp label = bq_lowpass control = { "Freq" = 3800.0 "Q" = 0.707 } }',
        f'                    {{ type = builtin name = mic_echo_slap label = delay config = {{ "max-delay" = 1 }} control = {{ "Delay (s)" = {dsp["echo_slap_s"]:.4f} "Feedback" = {dsp["echo_slap_fb"]:.3f} "Feedforward" = 0.0 }} }}',
        '                    { type = builtin name = mic_echo_lp2 label = bq_lowpass control = { "Freq" = 3200.0 "Q" = 0.707 } }',
        f'                    {{ type = builtin name = mic_echo_mix label = mixer control = {{ "Gain 1" = 1.000 "Gain 2" = {dsp["echo_wet"]:.3f} "Gain 3" = {dsp["echo_slap_wet"]:.3f} }} }}',
    ])
    chain_ports.append(("mic_echo_in:In", "mic_echo_mix:Out"))

    nodes.append(
        f'                    {{ type = builtin name = mic_gain label = linear control = {{ "Mult" = {dsp["output_mult"]:.4f} }} }}'
    )
    chain_ports.append(("mic_gain:In", "mic_gain:Out"))

    links: list[str] = []
    for idx in range(len(chain_ports) - 1):
        out_port = chain_ports[idx][1]
        in_port = chain_ports[idx + 1][0]
        links.append(f'                    {{ output = "{out_port}" input = "{in_port}" }}')

    # Wire internal parallel paths of mic_echo_in -> (dry + main delay + room slap) -> mic_echo_mix
    links.extend([
        '                    { output = "mic_echo_in:Out" input = "mic_echo_mix:In 1" }',
        '                    { output = "mic_echo_in:Out" input = "mic_echo_dly:In" }',
        '                    { output = "mic_echo_dly:Out" input = "mic_echo_lp:In" }',
        '                    { output = "mic_echo_lp:Out" input = "mic_echo_mix:In 2" }',
        '                    { output = "mic_echo_in:Out" input = "mic_echo_slap:In" }',
        '                    { output = "mic_echo_slap:Out" input = "mic_echo_lp2:In" }',
        '                    { output = "mic_echo_lp2:Out" input = "mic_echo_mix:In 3" }',
    ])

    last_out = chain_ports[-1][1]
    if limit_so:
        nodes.append(
            f'                    {{ type = ladspa name = mic_limit plugin = "{limit_so}" label = "fastLookaheadLimiter" '
            f'control = {{ "Limit (dB)" = -0.5 "Release time (s)" = 0.1 }} }}'
        )
        links.append(f'                    {{ output = "{last_out}" input = "mic_limit:Input 1" }}')
        links.append(f'                    {{ output = "{last_out}" input = "mic_limit:Input 2" }}')
        graph_outputs = '[ "mic_limit:Output 1" "mic_limit:Output 2" ]'
    else:
        nodes.append('                    { type = builtin name = mic_split_r label = copy }')
        links.append(f'                    {{ output = "{last_out}" input = "mic_split_r:In" }}')
        graph_outputs = f'[ "{last_out}" "mic_split_r:Out" ]'

    # ── Capture directly from physical mic (OBS RNNoise & Speex live inside filter-chain) ──
    modules: list[str] = [
        "    { name = libpipewire-module-rt\n        args = { nice.level = -11 }\n        flags = [ ifexists nofail ]\n    }",
        "    { name = libpipewire-module-protocol-native }",
        "    { name = libpipewire-module-client-node }",
        "    { name = libpipewire-module-adapter }",
    ]

    target_line = f'                target.object  = "{target_source}"\n' if target_source else ""
    nodes_block = "\n".join(nodes)
    links_block = "\n".join(links)

    modules.append(
        "    { name = libpipewire-module-filter-chain\n"
        "        args = {\n"
        f'            node.description = "{MIC_SOURCE_DESC}"\n'
        f'            media.name       = "{MIC_SOURCE_DESC}"\n'
        "            filter.graph = {\n"
        "                nodes = [\n"
        f"{nodes_block}\n"
        "                ]\n"
        "                links = [\n"
        f"{links_block}\n"
        "                ]\n"
        '                inputs  = [ "mic_in:In" ]\n'
        f"                outputs = {graph_outputs}\n"
        "            }\n"
        "            capture.props = {\n"
        f'                node.name      = "{MIC_CAP_NAME}"\n'
        "                node.passive   = true\n"
        "                node.dont-reconnect = true\n"
        "                audio.rate     = 48000\n"
        "                audio.channels = 1\n"
        "                audio.position = [ MONO ]\n"
        f"{target_line}"
        "            }\n"
        "            playback.props = {\n"
        f'                node.name        = "{MIC_SOURCE_NAME}"\n'
        f'                node.description = "{MIC_SOURCE_DESC}"\n'
        '                media.class      = "Audio/Source"\n'
        "                audio.rate       = 48000\n"
        "                audio.channels   = 2\n"
        "                audio.position   = [ FL FR ]\n"
        "            }\n"
        "        }\n"
        "    }"
    )

    if cfg.monitor_pct > 0:
        mon_mult = dsp["monitor_mult"]
        modules.append(
            "    { name = libpipewire-module-filter-chain\n"
            "        args = {\n"
            '            node.description = "Anti-Drift V8S Monitor"\n'
            '            media.name       = "Anti-Drift V8S Monitor"\n'
            "            filter.graph = {\n"
            "                nodes = [\n"
            f'                    {{ type = builtin name = mon_gain_l label = linear control = {{ "Mult" = {mon_mult:.4f} }} }}\n'
            f'                    {{ type = builtin name = mon_gain_r label = linear control = {{ "Mult" = {mon_mult:.4f} }} }}\n'
            "                ]\n"
            '                inputs  = [ "mon_gain_l:In" "mon_gain_r:In" ]\n'
            '                outputs = [ "mon_gain_l:Out" "mon_gain_r:Out" ]\n'
            "            }\n"
            "            capture.props = {\n"
            f'                node.name      = "{MIC_MON_CAP_NAME}"\n'
            "                node.passive   = true\n"
            "                audio.rate     = 48000\n"
            "                audio.channels = 2\n"
            "                audio.position = [ FL FR ]\n"
            f'                target.object  = "{MIC_SOURCE_NAME}"\n'
            "            }\n"
            "            playback.props = {\n"
            f'                node.name      = "{MIC_MON_OUT_NAME}"\n'
            '                media.name     = "Anti-Drift V8S Monitor"\n'
            "                node.passive   = true\n"
            "                audio.rate     = 48000\n"
            "                audio.channels = 2\n"
            "                audio.position = [ FL FR ]\n"
            "            }\n"
            "        }\n"
            "    }"
        )

    modules_block = "\n".join(modules)
    return (
        "# Auto-generated by Anti-Drift Studio V8S Mic Console\n"
        "context.properties = {\n"
        "    log.level = 0\n"
        "}\n"
        "context.spa-libs = {\n"
        "    audio.convert.* = audioconvert/libspa-audioconvert\n"
        "    support.*       = support/libspa-support\n"
        "}\n"
        "context.modules = [\n"
        f"{modules_block}\n"
        "]\n"
    )


def _dump_pw_nodes() -> list[dict]:
    rc, out, _ = _run(["pw-dump", "Node"], timeout=2.5)
    if rc != 0 or not out:
        return []
    try:
        nodes = json.loads(out)
        return nodes if isinstance(nodes, list) else []
    except json.JSONDecodeError:
        return []


def _find_node_by_name(node_name: str) -> dict | None:
    for node in _dump_pw_nodes():
        if not isinstance(node, dict):
            continue
        props = node.get("info", {}).get("props", {})
        if props.get("node.name") == node_name and isinstance(node.get("id"), int):
            return node
    return None


def _find_capture_target_object() -> str:
    """Return physical target object currently wired to mic capture."""
    cap_node = _find_node_by_name(MIC_CAP_NAME)
    if cap_node is None:
        return ""
    return str(cap_node.get("info", {}).get("props", {}).get("target.object") or "")


def _node_has_obs_nr_graph(cap_node: dict | None) -> bool:
    """Check whether live capture node already hosts OBS RNNoise, Speex & Noise Gate DSP."""
    if not isinstance(cap_node, dict):
        return False
    props_list = ((cap_node.get("info") or {}).get("params") or {}).get("Props") or []
    joined: set[str] = set()
    for entry in props_list:
        if isinstance(entry, dict):
            for p in entry.get("params") or []:
                if isinstance(p, str):
                    joined.add(p)
    need_rn = _find_ladspa_plugin("librnnoise_ladspa.so") is not None
    need_sp = _find_ladspa_plugin("obs_speex_ladspa.so") is not None
    need_gt = _find_ladspa_plugin("obs_gate_ladspa.so") is not None
    if need_rn and "mic_rnnoise:Dry Mix" not in joined:
        return False
    if need_sp and "mic_speex:Suppression Level (dB)" not in joined:
        return False
    if need_gt and "mic_obs_gate:Open Threshold (dB)" not in joined:
        return False
    if "mic_pre:Mult" not in joined or "mic_eq_trim:Mult" not in joined:
        return False
    if "mic_eq_0:Gain" not in joined or f"mic_eq_{len(MIC_EQ_FREQS) - 1}:Gain" not in joined:
        return False
    if "mic_echo_dly:Feedback" not in joined or "mic_echo_mix:Gain 2" not in joined:
        return False
    return True


def apply_mic_live_params(cfg: MicConsoleConfig) -> bool:
    """Push knob/toggle parameter updates live via pw-cli without dropping Discord audio."""
    if os.environ.get("QT_QPA_PLATFORM") == "offscreen":
        return False

    # PipeWire filter-chain attaches DSP graph Props to the capture.props node.
    mic_node = _find_node_by_name(MIC_CAP_NAME) or _find_node_by_name(MIC_SOURCE_NAME)
    if mic_node is None:
        return False
    nid = mic_node["id"]
    dsp = compute_mic_dsp_params(cfg)

    tokens = [
        f'"mic_pre:Mult" {dsp["pre_gain_mult"]:.4f}',
        f'"mic_hp:Freq" {dsp["hp_freq"]:.1f}',
        f'"mic_eq_trim:Mult" {dsp["eq_trim_mult"]:.4f}',
        f'"mic_gain:Mult" {dsp["output_mult"]:.4f}',
    ]
    for idx, (freq, q, gain_db) in enumerate(zip(MIC_EQ_FREQS, MIC_EQ_Q, dsp["eq_bands"])):
        node_name = f"mic_eq_{idx}"
        tokens.extend([
            f'"{node_name}:Freq" {float(freq):.1f}',
            f'"{node_name}:Q" {float(q):.3f}',
            f'"{node_name}:Gain" {float(gain_db):.2f}',
        ])
    if _find_ladspa_plugin("librnnoise_ladspa.so"):
        tokens.extend([
            f'"mic_rnnoise:VAD Threshold (%)" {dsp["rnnoise_vad_pct"]:.1f}',
            f'"mic_rnnoise:Dry Mix" {dsp["rnnoise_dry_mix"]:.2f}',
        ])
    if _find_ladspa_plugin("obs_speex_ladspa.so"):
        tokens.extend([
            f'"mic_speex:Suppression Level (dB)" {dsp["speex_suppress_db"]:.1f}',
            f'"mic_speex:Bypass" {dsp["speex_bypass"]:.1f}',
        ])
    if _find_ladspa_plugin("obs_gate_ladspa.so"):
        tokens.extend([
            f'"mic_obs_gate:Open Threshold (dB)" {dsp["obs_gate_open_db"]:.1f}',
            f'"mic_obs_gate:Close Threshold (dB)" {dsp["obs_gate_close_db"]:.1f}',
            f'"mic_obs_gate:Attack (ms)" {dsp["obs_gate_attack_ms"]:.1f}',
            f'"mic_obs_gate:Hold (ms)" {dsp["obs_gate_hold_ms"]:.1f}',
            f'"mic_obs_gate:Release (ms)" {dsp["obs_gate_release_ms"]:.1f}',
            f'"mic_obs_gate:Bypass" {dsp["obs_gate_bypass"]:.1f}',
        ])
    elif _find_ladspa_plugin("gate_1410.so"):
        tokens.extend([
            f'"mic_gate:Threshold (dB)" {dsp["gate_thresh_db"]:.1f}',
            f'"mic_gate:Output select (-1 = key listen, 0 = gate, 1 = bypass)" {dsp["gate_bypass"]:.1f}',
        ])
    if _find_ladspa_plugin("sc4m_1916.so"):
        tokens.extend([
            f'"mic_comp:Threshold level (dB)" {dsp["comp_thresh_db"]:.1f}',
            f'"mic_comp:Ratio (1:n)" {dsp["comp_ratio"]:.2f}',
            f'"mic_comp:Makeup gain (dB)" {dsp["comp_makeup_db"]:.2f}',
        ])
    tokens.extend([
        f'"mic_echo_dly:Delay (s)" {dsp["echo_delay_s"]:.4f}',
        f'"mic_echo_dly:Feedback" {dsp["echo_feedback"]:.3f}',
        f'"mic_echo_slap:Delay (s)" {dsp["echo_slap_s"]:.4f}',
        f'"mic_echo_slap:Feedback" {dsp["echo_slap_fb"]:.3f}',
        f'"mic_echo_mix:Gain 2" {dsp["echo_wet"]:.3f}',
        f'"mic_echo_mix:Gain 3" {dsp["echo_slap_wet"]:.3f}',
    ])

    pod = "{ params = [ " + " ".join(tokens) + " ] }"
    rc, _, _ = _run(["pw-cli", "s", str(nid), "Props", pod], timeout=1.5)

    mon_node = _find_node_by_name(MIC_MON_CAP_NAME)
    if mon_node is not None:
        mon_pod = (
            "{ params = [ "
            f'"mon_gain_l:Mult" {dsp["monitor_mult"]:.4f} '
            f'"mon_gain_r:Mult" {dsp["monitor_mult"]:.4f} '
            "] }"
        )
        _run(["pw-cli", "s", str(mon_node["id"]), "Props", mon_pod], timeout=1.0)

    return rc == 0


def _ensure_mic_systemd_unit(pipewire_bin: str) -> bool:
    if not shutil.which("systemctl"):
        return False
    unit_text = (
        "[Unit]\n"
        "Description=Anti-Drift Studio V8S Microphone Console (PipeWire)\n"
        "After=pipewire.service pipewire-pulse.service wireplumber.service\n"
        "Wants=wireplumber.service\n"
        "PartOf=pipewire.service\n"
        "StartLimitIntervalSec=30\n"
        "StartLimitBurst=10\n\n"
        "[Service]\n"
        f"ExecStart={pipewire_bin} -c {MIC_CONF_PATH}\n"
        "Restart=on-failure\n"
        "RestartSec=2\n\n"
        "[Install]\n"
        "WantedBy=default.target\n"
    )
    MIC_SERVICE_PATH.parent.mkdir(parents=True, exist_ok=True)
    if not MIC_SERVICE_PATH.exists() or MIC_SERVICE_PATH.read_text(encoding="utf-8") != unit_text:
        MIC_SERVICE_PATH.write_text(unit_text, encoding="utf-8")
        _run(["systemctl", "--user", "daemon-reload"])
    return True


def _stop_fallback_pid() -> None:
    if not MIC_PID_PATH.exists():
        return
    try:
        pid = int(MIC_PID_PATH.read_text(encoding="utf-8").strip())
        os.kill(pid, signal.SIGTERM)
    except (OSError, ValueError):
        pass
    try:
        MIC_PID_PATH.unlink(missing_ok=True)
    except OSError:
        pass


def start_or_update_mic(cfg: MicConsoleConfig, *, force_restart: bool = False) -> MicBackendStatus:
    """Start, live-update, or stop the virtual V8S microphone console cleanly."""
    if not shutil.which("pactl"):
        return MicBackendStatus(
            active=False,
            backend="unavailable",
            source_name="",
            target_source="",
            message="Falta pactl/pipewire en el sistema.",
        )

    if not cfg.enabled:
        target = resolve_target_source(cfg)
        if target:
            _run(["pactl", "set-default-source", target])
            move_all_source_outputs_to(target)
        if MIC_SERVICE_PATH.exists():
            _run(["systemctl", "--user", "disable", "--now", MIC_SERVICE_NAME], timeout=6.0)
        _stop_fallback_pid()
        return MicBackendStatus(
            active=False,
            backend="pipewire" if _is_pipewire_session() else "unavailable",
            source_name="",
            target_source=target,
            message="Consola de micrófono apagada · Micrófono directo al sistema.",
        )

    pipewire_bin = shutil.which("pipewire")
    if not pipewire_bin or not _is_pipewire_session():
        return MicBackendStatus(
            active=False,
            backend="unavailable",
            source_name="",
            target_source="",
            message="Se requiere PipeWire activo para la Consola de Micrófono V8S.",
        )

    cur_default = get_default_source_name()
    if cur_default and cur_default != MIC_SOURCE_NAME and not cur_default.startswith("antidrift_mic_"):
        cfg.previous_default_source = cur_default

    target_source = resolve_target_source(cfg)
    if not target_source:
        return MicBackendStatus(
            active=False,
            backend="pipewire",
            source_name="",
            target_source="",
            message="No se detectó ningún micrófono físico.",
        )

    # Make sure hardware input isn't muted at ALSA level (common cause of silent Discord)
    unmute_physical_source(target_source)

    MIC_DIR.mkdir(parents=True, exist_ok=True)
    MIC_CONF_PATH.write_text(generate_pipewire_mic_conf(cfg, target_source), encoding="utf-8")

    already_up = console_source_exists()
    cap_node = _find_node_by_name(MIC_CAP_NAME) if already_up else None
    cur_target = _find_capture_target_object() if already_up else ""
    has_obs_nr = _node_has_obs_nr_graph(cap_node) if already_up else False
    legacy_aec_up = _find_node_by_name(MIC_AEC_CAP_NAME) is not None
    mon_live = _find_node_by_name(MIC_MON_OUT_NAME) is not None
    want_mon = cfg.monitor_pct > 0

    needs_restart = (
        force_restart
        or not already_up
        or legacy_aec_up
        or not has_obs_nr
        or (target_source and cur_target != target_source)
        or (mon_live != want_mon)
    )

    if not needs_restart:
        apply_mic_live_params(cfg)
    else:
        _stop_fallback_pid()
        systemd_ok = False
        if _ensure_mic_systemd_unit(pipewire_bin):
            rc, _, _ = _run(["systemctl", "--user", "enable", "--now", MIC_SERVICE_NAME], timeout=6.0)
            if rc == 0 and already_up:
                rc, _, _ = _run(["systemctl", "--user", "restart", MIC_SERVICE_NAME], timeout=6.0)
            systemd_ok = rc == 0
        if not systemd_ok and not console_source_exists():
            proc = subprocess.Popen(
                [pipewire_bin, "-c", str(MIC_CONF_PATH)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            MIC_PID_PATH.write_text(str(proc.pid), encoding="utf-8")
        for _ in range(25):
            if console_source_exists():
                break
            time.sleep(0.08)

    if not console_source_exists():
        return MicBackendStatus(
            active=False,
            backend="pipewire",
            source_name="",
            target_source=target_source,
            message="No se pudo iniciar la Consola Virtual de Micrófono.",
        )

    _run(["pactl", "set-default-source", MIC_SOURCE_NAME])
    move_all_source_outputs_to(MIC_SOURCE_NAME)
    apply_mic_live_params(cfg)

    if not cfg.noise_reduction:
        nr_tag = " · Directo (NR OFF)"
    elif cfg.nr_mode == "speex":
        nr_tag = f" · OBS Normal Speex ({cfg.speex_level_db} dB)"
    else:
        nr_tag = f" · OBS Avanzado RNNoise (VAD {cfg.rnnoise_vad_pct}%)"
    mute_tag = " [SILENCIADO]" if cfg.muted else ""
    return MicBackendStatus(
        active=True,
        backend="pipewire",
        source_name=MIC_SOURCE_NAME,
        target_source=target_source,
        message=f"Consola V8S Activa{nr_tag}{mute_tag} <- {target_source}",
    )
