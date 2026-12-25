"""Privacy-first anonymous mouse hardware telemetry for Anti-Drift Studio.

Strict privacy and safety guarantees:
- Opt-in ONLY and strictly disabled (``enabled=False``) by default.
- Never reads or transmits serial numbers (``HID_UNIQ``), USB topology (``HID_PHYS``),
  ``/dev/hidraw*`` paths, usernames, hostnames, home paths, or IP addresses.
- Passive sysfs scan works for ALL mice (supported or unknown) without writing to any HID device.
- Optional read-only ``CID/MID`` / firmware probe ONLY runs on already-verified
  ``x8se``, ``atk_compx``, or ``atk_bitmouse`` feature endpoints (never unknown/bootloader hardware).
- Supports hybrid GitHub submission: silent HTTPS relay (Cloudflare Worker) OR
  pre-filled GitHub Issue URL targeting ``cesarmoralesb20005-ctrl/Anti-Drift-Studio``.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from .drivers.common import _ATK_HIDRAW_IO_LOCK, acquire_flock, release_flock
from .drivers.bitmouse import BITMOUSE_VENDOR_IDS, CMD_GET_DEVICE_TYPE, CMD_MOUSE_CID_MID, ATKBitMouseClient
from .drivers.compx import CMD_GET_CID_MID, CMD_GET_DONGLE_VERSION, CMD_GET_MOUSE_ONLINE, CMD_GET_VERSION, COMPX_VENDOR_IDS, ATKCompxClient
from .registry import (
    BLOCKED_BOOTLOADER_VID_PIDS,
    BLOCKED_NON_MOUSE_VID_PIDS,
    _DONGLES_BY_VIDPID,
    _SPECS_BY_VIDPID,
    _read_hidraw_props,
    extract_hid_usage_pairs,
    is_hid_mouse_rdesc,
    is_vendor_feature_rdesc,
)
from .x8se import _HIDRAW_IO_LOCK, X8SEClient

TELEMETRY_SCHEMA_VERSION = 1
GITHUB_ISSUES_OWNER = "cesarmoralesb20005-ctrl"
GITHUB_ISSUES_REPO = "Anti-Drift-Studio"
GITHUB_TELEMETRY_LABEL = "mouse-telemetry"

# Optional default HTTPS Cloudflare Worker relay URL. Leave empty until deployed,
# or override via env ANTIDRIFT_TELEMETRY_RELAY_URL / telemetry settings JSON.
DEFAULT_TELEMETRY_RELAY_URL = ""

_MAC_RE = re.compile(r"\b(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}\b")
_EMAIL_RE = re.compile(r"\S+@\S+\.\S+")
_PATH_RE = re.compile(r"(?:/home/[^\s/]+|/Users/[^\s/]+|[A-Za-z]:\\[^\s]+)")
_LONG_HEX_RE = re.compile(r"\b[0-9A-Fa-f]{12,}\b")


def _default_telemetry_config_path() -> Path:
    cfg_root = Path(os.environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config"))
    return cfg_root / "xbox-antidrift-telemetry.json"


def _effective_relay_url(saved_url: str = "") -> str:
    env_url = str(os.environ.get("ANTIDRIFT_TELEMETRY_RELAY_URL", "") or "").strip()
    if env_url:
        return env_url
    cleaned = str(saved_url or "").strip()
    return cleaned or DEFAULT_TELEMETRY_RELAY_URL


def sanitize_hid_name(raw_name: str) -> str:
    """Strip any serial/MAC/email/path-like fragments from a USB HID product string."""
    txt = str(raw_name or "").strip()
    if not txt:
        return "Unknown HID Mouse"
    txt = _EMAIL_RE.sub("[redacted]", txt)
    txt = _PATH_RE.sub("[redacted]", txt)
    txt = _MAC_RE.sub("[mac]", txt)
    txt = _LONG_HEX_RE.sub("[hex]", txt)
    txt = re.sub(r"\s+", " ", txt).strip()
    return txt[:96] or "Unknown HID Mouse"


def parse_rdesc_report_summary(rdesc: bytes) -> dict[str, list[int]]:
    """Extract declared HID Report IDs grouped by input/output/feature items."""
    out: dict[str, list[int]] = {"input": [], "output": [], "feature": []}
    if not rdesc:
        return out
    seen = {k: set() for k in out}
    cur_rid = 0
    i = 0
    n = len(rdesc)
    size_map = (0, 1, 2, 4)
    while i < n:
        b = rdesc[i]
        if b == 0xFE:
            if i + 1 >= n:
                break
            i += 3 + rdesc[i + 1]
            continue
        b_size = size_map[b & 0x03]
        b_type = (b >> 2) & 0x03
        b_tag = (b >> 4) & 0x0F
        if i + 1 + b_size > n:
            break
        val = int.from_bytes(rdesc[i + 1 : i + 1 + b_size], "little") if b_size else 0
        if b_type == 1 and b_tag == 8:  # Global: Report ID
            cur_rid = val & 0xFF
        elif b_type == 0:  # Main item
            kind = None
            if b_tag == 8:
                kind = "input"
            elif b_tag == 9:
                kind = "output"
            elif b_tag == 11:
                kind = "feature"
            if kind is not None and cur_rid not in seen[kind]:
                seen[kind].add(cur_rid)
                out[kind].append(cur_rid)
        i += 1 + b_size
    for k in out:
        out[k].sort()
    return out


@dataclass
class MouseTelemetryConfig:
    """Persisted opt-in settings and VID:PID deduplication cache."""

    enabled: bool = False
    relay_url: str = ""
    sent_signatures: dict[str, str] = field(default_factory=dict)

    def normalized(self) -> "MouseTelemetryConfig":
        clean_sigs: dict[str, str] = {}
        for k, v in (self.sent_signatures or {}).items():
            if isinstance(k, str) and k and len(k) <= 80:
                clean_sigs[k] = str(v or "")[:40]
        url = str(self.relay_url or "").strip()
        if url and not (url.startswith("https://") or url.startswith("http://127.0.0.1") or url.startswith("http://localhost")):
            url = ""
        return MouseTelemetryConfig(
            enabled=bool(self.enabled),
            relay_url=url[:256],
            sent_signatures=clean_sigs,
        )


def load_telemetry_config(path: Path | None = None) -> MouseTelemetryConfig:
    """Load opt-in telemetry state safely; defaults strictly to ``enabled=False``."""
    target = path or _default_telemetry_config_path()
    if not target.exists():
        return MouseTelemetryConfig()
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return MouseTelemetryConfig()
    if not isinstance(raw, dict):
        return MouseTelemetryConfig()
    enabled = bool(raw.get("enabled", False)) if isinstance(raw.get("enabled", False), bool) else False
    relay_url = str(raw.get("relay_url", "") or "") if isinstance(raw.get("relay_url", ""), str) else ""
    sigs = raw.get("sent_signatures", {}) if isinstance(raw.get("sent_signatures"), dict) else {}
    return MouseTelemetryConfig(enabled=enabled, relay_url=relay_url, sent_signatures=sigs).normalized()


def save_telemetry_config(cfg: MouseTelemetryConfig, path: Path | None = None) -> None:
    """Persist telemetry settings atomically."""
    target = path or _default_telemetry_config_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    norm = cfg.normalized()
    tmp = target.with_suffix(".tmp")
    tmp.write_text(json.dumps(asdict(norm), indent=2) + "\n", encoding="utf-8")
    tmp.replace(target)


def _probe_safe_readonly_identity(
    *,
    driver_id: str,
    model_id: str,
    hidraw_path: str,
    vid: int,
    pid: int,
    sysfs_root: Path | None = None,
) -> dict[str, str]:
    """Perform a strictly read-only hardware identity probe ONLY on verified safe interfaces.

    Never writes EEPROM, never probes unknown/unsupported or bootloader endpoints.
    """
    info: dict[str, str] = {}
    if not os.access(hidraw_path, os.R_OK | os.W_OK):
        return info

    try:
        if driver_id == "atk_compx" and vid in COMPX_VENDOR_IDS:
            cli = ATKCompxClient(model_id, hidraw_path, sysfs_root=sysfs_root)
            with _ATK_HIDRAW_IO_LOCK:
                fd, _ = cli._open_fd()
                acquire_flock(fd)
                try:
                    rx_on = cli._send_cmd(fd, CMD_GET_MOUSE_ONLINE)
                    online = rx_on[5] == 1
                    info["wireless_online"] = "true" if online else "false"
                    if online:
                        rx_id = cli._send_cmd(fd, CMD_GET_CID_MID)
                        info["cid_mid"] = f"{int(rx_id[5])},{int(rx_id[6])}"
                        try:
                            rx_ver = cli._send_cmd(fd, CMD_GET_VERSION)
                            info["fw_version"] = f"v{int(rx_ver[5])}.{int(rx_ver[6]):02d}"
                        except Exception:
                            pass
                    try:
                        rx_dv = cli._send_cmd(fd, CMD_GET_DONGLE_VERSION)
                        info["dongle_version"] = f"v{int(rx_dv[5])}.{int(rx_dv[6]):02d}"
                    except Exception:
                        pass
                finally:
                    release_flock(fd)
                    os.close(fd)
        elif driver_id == "atk_bitmouse" and vid in BITMOUSE_VENDOR_IDS:
            cli_bm = ATKBitMouseClient(model_id, hidraw_path, sysfs_root=sysfs_root)
            with _ATK_HIDRAW_IO_LOCK:
                fd, _ = cli_bm._open_fd()
                acquire_flock(fd)
                try:
                    online, cid_mid = cli_bm._check_online_and_cid_mid(fd, pid)
                    info["wireless_online"] = "true" if online else "false"
                    if cid_mid:
                        info["cid_mid"] = cid_mid
                    try:
                        vt = cli_bm._send_cmd(fd, CMD_GET_DEVICE_TYPE, param_len=2, cmd_len=1)
                        info["device_type_code"] = str(int(vt[7]))
                    except Exception:
                        pass
                finally:
                    release_flock(fd)
                    os.close(fd)
        elif driver_id == "x8se" and vid == 0x1D57:
            cli_x8 = X8SEClient(hidraw_path, sysfs_root=sysfs_root)
            with _HIDRAW_IO_LOCK:
                fd = cli_x8._open_fd()
                cli_x8._acquire_flock(fd)
                try:
                    if cli_x8._cmd_a0(fd, 0x0B, 8, flag=0, retries=2):
                        b_resp = cli_x8._get_feature(fd, 0x0B, 8)
                        word = ((b_resp[2] & 0xFF) << 8) | (b_resp[3] & 0xFF)
                        info["wireless_online"] = "true" if word != 0 else "false"
                        if word:
                            info["x8se_hw_word"] = f"0x{word:04X}"
                finally:
                    cli_x8._release_flock(fd)
                    os.close(fd)
    except Exception:
        return info
    return info


def _app_version_tag() -> str:
    try:
        repo_root = Path(__file__).resolve().parent.parent.parent
        res = subprocess.run(
            ["git", "-C", str(repo_root), "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            timeout=1.5,
        )
        if res.returncode == 0 and res.stdout.strip():
            return res.stdout.strip()[:16]
    except Exception:
        pass
    return "local"


def collect_anonymous_mouse_diagnostics(
    *,
    sysfs_root: Path | None = None,
    include_supported: bool = True,
    allow_safe_hw_probe: bool = True,
    max_rdesc_bytes: int = 1024,
) -> dict[str, Any]:
    """Collect anonymized HID descriptors grouped by (VID, PID) with zero PII."""
    root = sysfs_root or Path("/sys/class/hidraw")
    grouped: dict[tuple[int, int], dict[str, Any]] = {}

    if root.exists():
        for entry in sorted(root.iterdir(), key=lambda p: p.name):
            if not entry.name.startswith("hidraw"):
                continue
            parsed = _read_hidraw_props(entry)
            if parsed is None:
                continue
            vid, pid, raw_name, _phys, _uniq, rdesc = parsed
            vp = (vid, pid)

            if vp in BLOCKED_NON_MOUSE_VID_PIDS:
                continue

            usages = sorted(extract_hid_usage_pairs(rdesc))
            is_boot_mouse = is_hid_mouse_rdesc(rdesc)
            candidate_specs = _SPECS_BY_VIDPID.get(vp, [])
            dongle_entries = _DONGLES_BY_VIDPID.get(vp, [])

            classification = "ignore"
            matched_models: list[str] = []
            matched_drivers: list[str] = []
            feature_match_model: tuple[str, str] | None = None

            if vp in BLOCKED_BOOTLOADER_VID_PIDS:
                classification = "bootloader_blocked"
            elif candidate_specs or dongle_entries:
                vendor_specs = [sp for sp in candidate_specs if is_vendor_feature_rdesc(sp.model_id, rdesc)]
                if vendor_specs:
                    classification = "compatible_mouse"
                    matched_models = [sp.model_id for sp in vendor_specs[:6]]
                    matched_drivers = sorted({sp.driver_id for sp in vendor_specs})
                    controllable = next((sp for sp in vendor_specs if sp.supports_native_control), None)
                    if controllable is not None:
                        feature_match_model = (controllable.driver_id, controllable.model_id)
                elif dongle_entries and any((int(d["usage_page"]), int(d["usage"])) in usages for d in dongle_entries):
                    classification = "compatible_dongle"
                    matched_drivers = sorted({str(d["driver_id"]) for d in dongle_entries})
                    d0 = dongle_entries[0]
                    for sp_list in _SPECS_BY_VIDPID.values():
                        for sp in sp_list:
                            if sp.driver_id == str(d0["driver_id"]) and sp.supports_native_control:
                                feature_match_model = (sp.driver_id, sp.model_id)
                                break
                        if feature_match_model:
                            break
                elif is_boot_mouse:
                    classification = "compatible_mouse" if candidate_specs else "compatible_dongle"
            elif is_boot_mouse or any(up >= 0xFF00 for up, _us in usages):
                # Keep vendor HID siblings only if this (vid, pid) also has a mouse interface;
                # pure keyboards/controllers are skipped unless a mouse interface exists under same VID:PID.
                classification = "unsupported_mouse" if is_boot_mouse else "vendor_sibling_candidate"

            if classification == "ignore":
                continue

            grp = grouped.setdefault(
                vp,
                {
                    "vid": f"0x{vid:04X}",
                    "pid": f"0x{pid:04X}",
                    "vid_pid": f"{vid:04X}:{pid:04X}",
                    "hid_name": sanitize_hid_name(raw_name),
                    "classification": classification,
                    "matched_models": [],
                    "matched_drivers": [],
                    "interfaces": [],
                    "hw_probe": {},
                    "_has_mouse_iface": False,
                    "_rdesc_hashes": [],
                },
            )
            if is_boot_mouse:
                grp["_has_mouse_iface"] = True
            # Upgrade group classification precedence
            rank = {
                "vendor_sibling_candidate": 0,
                "unsupported_mouse": 1,
                "compatible_dongle": 2,
                "compatible_mouse": 3,
                "bootloader_blocked": 4,
            }
            if rank[classification] > rank[grp["classification"]]:
                grp["classification"] = classification
            for m in matched_models:
                if m not in grp["matched_models"]:
                    grp["matched_models"].append(m)
            for drv in matched_drivers:
                if drv not in grp["matched_drivers"]:
                    grp["matched_drivers"].append(drv)

            rdesc_sha = hashlib.sha256(rdesc).hexdigest()[:16] if rdesc else ""
            if rdesc_sha:
                grp["_rdesc_hashes"].append(rdesc_sha)
            clipped_rdesc = rdesc[:max_rdesc_bytes]
            grp["interfaces"].append(
                {
                    "is_boot_mouse": is_boot_mouse,
                    "usage_pairs": [f"0x{up:04X}:0x{us:04X}" for up, us in usages],
                    "report_ids": parse_rdesc_report_summary(rdesc),
                    "rdesc_len": len(rdesc),
                    "rdesc_sha16": rdesc_sha,
                    "rdesc_hex": clipped_rdesc.hex(),
                    "rdesc_truncated": len(rdesc) > max_rdesc_bytes,
                }
            )

            if allow_safe_hw_probe and feature_match_model is not None and not grp["hw_probe"]:
                drv_id, mdl_id = feature_match_model
                probe = _probe_safe_readonly_identity(
                    driver_id=drv_id,
                    model_id=mdl_id,
                    hidraw_path=f"/dev/{entry.name}",
                    vid=vid,
                    pid=pid,
                    sysfs_root=sysfs_root,
                )
                if probe:
                    grp["hw_probe"] = probe

    devices: list[dict[str, Any]] = []
    for _vp, grp in sorted(grouped.items(), key=lambda kv: kv[0]):
        if not grp["_has_mouse_iface"] and grp["classification"] == "vendor_sibling_candidate":
            continue
        if not include_supported and grp["classification"] in ("compatible_mouse", "compatible_dongle"):
            # Still include pending-only ATK models so users can submit diagnostics for them!
            if all(d in ("x8se", "atk_compx", "atk_bitmouse") for d in grp["matched_drivers"]):
                continue
        rhash_cat = "|".join(sorted(set(grp["_rdesc_hashes"])))
        r_digest = hashlib.sha256(rhash_cat.encode("utf-8")).hexdigest()[:12] if rhash_cat else "no_rdesc"
        cid_mid = grp["hw_probe"].get("cid_mid", "")
        sig = f"{grp['vid_pid'].lower()}:{r_digest}" + (f":{cid_mid}" if cid_mid else "")
        grp.pop("_has_mouse_iface", None)
        grp.pop("_rdesc_hashes", None)
        grp["signature"] = sig
        devices.append(grp)

    return {
        "schema_version": TELEMETRY_SCHEMA_VERSION,
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "app_commit": _app_version_tag(),
        "devices": devices,
    }


def unseen_auto_telemetry_devices(
    report: dict[str, Any],
    cfg: MouseTelemetryConfig,
) -> list[dict[str, Any]]:
    """Return unknown/pending mouse device entries not yet sent in ``cfg.sent_signatures``."""
    out: list[dict[str, Any]] = []
    for dev in report.get("devices", ()):
        sig = str(dev.get("signature", ""))
        if not sig or sig in cfg.sent_signatures:
            continue
        cls = dev.get("classification", "")
        drivers = dev.get("matched_drivers", [])
        is_pending_atk = bool(drivers) and any(d not in ("x8se", "atk_compx", "atk_bitmouse") for d in drivers)
        if cls == "unsupported_mouse" or is_pending_atk:
            out.append(dev)
    return out


def format_github_issue_title(report: dict[str, Any]) -> str:
    devs = report.get("devices", [])
    if not devs:
        return "[Mouse Support] Diagnóstico HID anónimo"
    if len(devs) == 1:
        d = devs[0]
        return f"[Mouse Support] {d['vid_pid']} — {d['hid_name']}"
    first = devs[0]
    return f"[Mouse Support] {first['vid_pid']} ({first['hid_name']}) +{len(devs) - 1}"


def format_github_issue_body(report: dict[str, Any], *, max_chars: int = 5800) -> str:
    devs = report.get("devices", [])
    lines = [
        "### Diagnóstico anónimo de hardware HID (Anti-Drift Studio)",
        "",
        "| VID:PID | Nombre HID | Clasificación | Usage Pages | Report IDs | Probe (CID,MID / FW) |",
        "|---|---|---|---|---|---|",
    ]
    for d in devs:
        usages = sorted({u for iface in d.get("interfaces", []) for u in iface.get("usage_pairs", [])})
        rids = []
        for iface in d.get("interfaces", []):
            ri = iface.get("report_ids", {})
            for k in ("input", "output", "feature"):
                if ri.get(k):
                    rids.append(f"{k[0].upper()}:{','.join(hex(x) for x in ri[k])}")
        probe = d.get("hw_probe") or {}
        probe_str = ", ".join(f"{k}={v}" for k, v in probe.items()) if probe else "—"
        lines.append(
            f"| `{d.get('vid_pid', '')}` | {d.get('hid_name', '')} | `{d.get('classification', '')}` | "
            f"`{', '.join(usages) or '—'}` | `{'; '.join(rids) or '—'}` | `{probe_str}` |"
        )
    lines.extend(["", "<details>", "<summary>Payload JSON anónimo</summary>", "", "```json"])
    payload_str = json.dumps(report, indent=2, ensure_ascii=False)
    footer = "\n```\n</details>\n"
    header = "\n".join(lines) + "\n"
    if len(header) + len(payload_str) + len(footer) > max_chars:
        # Trim rdesc_hex fields when generating URL-encoded body fallback so browsers never choke
        compact = json.loads(payload_str)
        for d in compact.get("devices", []):
            for iface in d.get("interfaces", []):
                hx = iface.get("rdesc_hex", "")
                if len(hx) > 256:
                    iface["rdesc_hex"] = hx[:256] + "...(truncated_for_url)"
                    iface["rdesc_truncated"] = True
        payload_str = json.dumps(compact, indent=2, ensure_ascii=False)
    return header + payload_str + footer


def build_github_issue_url(
    report: dict[str, Any],
    *,
    owner: str = GITHUB_ISSUES_OWNER,
    repo: str = GITHUB_ISSUES_REPO,
) -> str:
    """Build a 1-click pre-filled GitHub Issue URL with zero personal identifiers."""
    title = format_github_issue_title(report)
    body = format_github_issue_body(report)
    params = urllib.parse.urlencode(
        {
            "title": title,
            "labels": GITHUB_TELEMETRY_LABEL,
            "body": body,
        }
    )
    return f"https://github.com/{owner}/{repo}/issues/new?{params}"


@dataclass(frozen=True)
class TelemetrySubmitResult:
    ok: bool
    method: str  # "relay" | "github_issue_url" | "error"
    message: str
    issue_url: str = ""
    signatures_sent: tuple[str, ...] = ()


def submit_report_via_relay(
    report: dict[str, Any],
    relay_url: str,
    *,
    timeout_s: float = 6.0,
) -> TelemetrySubmitResult:
    """POST anonymized JSON report to the configured Cloudflare Worker GitHub relay."""
    url = str(relay_url or "").strip()
    if not (url.startswith("https://") or url.startswith("http://127.0.0.1") or url.startswith("http://localhost")):
        return TelemetrySubmitResult(
            ok=False,
            method="error",
            message="URL de relay inválida (debe usar HTTPS).",
        )
    if not report.get("devices"):
        return TelemetrySubmitResult(
            ok=False,
            method="error",
            message="No hay dispositivos HID de ratón para enviar.",
        )

    body_bytes = json.dumps(report, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body_bytes,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "Anti-Drift-Studio-Telemetry/1.0",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            issue_url = ""
            try:
                parsed = json.loads(raw)
                issue_url = str(parsed.get("issue_url", "") or "")
            except Exception:
                pass
            sigs = tuple(str(d.get("signature", "")) for d in report.get("devices", []) if d.get("signature"))
            return TelemetrySubmitResult(
                ok=True,
                method="relay",
                message="Diagnóstico anónimo enviado correctamente a GitHub.",
                issue_url=issue_url,
                signatures_sent=sigs,
            )
    except urllib.error.HTTPError as exc:
        return TelemetrySubmitResult(
            ok=False,
            method="error",
            message=f"El relay respondió HTTP {exc.code}.",
        )
    except Exception as exc:
        return TelemetrySubmitResult(
            ok=False,
            method="error",
            message=f"Error conectando con el relay: {exc}",
        )


def submit_report_hybrid(
    report: dict[str, Any],
    cfg: MouseTelemetryConfig,
    *,
    allow_issue_url_fallback: bool = True,
    timeout_s: float = 6.0,
) -> TelemetrySubmitResult:
    """Send via configured HTTPS relay when available, otherwise build GitHub Issue URL."""
    if not report.get("devices"):
        return TelemetrySubmitResult(
            ok=False,
            method="error",
            message="No se detectó ningún ratón/receptor para generar diagnóstico.",
        )

    relay = _effective_relay_url(cfg.relay_url)
    if relay:
        res = submit_report_via_relay(report, relay, timeout_s=timeout_s)
        if res.ok or not allow_issue_url_fallback:
            return res

    if allow_issue_url_fallback:
        sigs = tuple(str(d.get("signature", "")) for d in report.get("devices", []) if d.get("signature"))
        return TelemetrySubmitResult(
            ok=True,
            method="github_issue_url",
            message="Relay no configurado o no disponible; usa el Issue pre-llenado en GitHub.",
            issue_url=build_github_issue_url(report),
            signatures_sent=sigs,
        )
    return TelemetrySubmitResult(
        ok=False,
        method="error",
        message="No hay relay HTTPS configurado para envío en segundo plano.",
    )
