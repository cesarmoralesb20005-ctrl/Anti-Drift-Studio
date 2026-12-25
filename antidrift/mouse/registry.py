"""Extensible mouse compatibility registry and strict hardware-safety verifier."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import os
from pathlib import Path


@dataclass(frozen=True)
class MouseModelSpec:
    """Declarative specification and hardware signature for a supported mouse model."""

    model_id: str
    brand: str
    display_name: str
    short_name: str
    vid_pids: tuple[tuple[int, int], ...]
    max_dpi: int
    polling_rates: tuple[int, ...]
    mesh_qml: str
    tagline: str
    preview_preset: str = "Stealth Matte"
    supports_native_control: bool = True
    driver_id: str = "x8se"
    usage_page: int = 0
    usage: int = 0
    sensors: tuple[str, ...] = ()
    cid_mids: tuple[str, ...] = ()
    is_nearlink: bool = False

    @property
    def vid_pid_labels(self) -> tuple[str, ...]:
        return tuple(f"{v:04X}:{p:04X}" for v, p in self.vid_pids)


@dataclass(frozen=True)
class DetectedDongleMatch:
    """A physical wireless receiver/dongle identified via VID/PID + HID descriptor."""

    provider: str
    driver_id: str
    hidraw_path: str
    vendor_id: int
    product_id: int
    name: str
    phys: str
    uniq: str
    has_permission: bool
    is_feature_interface: bool
    usage_page: int
    usage: int

    @property
    def vid_pid(self) -> str:
        return f"{self.vendor_id:04x}:{self.product_id:04x}"


@dataclass(frozen=True)
class CompatibleMouseMatch:
    """A physical HID endpoint strictly verified against a supported ``MouseModelSpec``."""

    spec: MouseModelSpec
    hidraw_path: str
    vendor_id: int
    product_id: int
    name: str
    phys: str
    uniq: str
    has_permission: bool
    is_feature_interface: bool

    @property
    def vid_pid(self) -> str:
        return f"{self.vendor_id:04x}:{self.product_id:04x}"


@dataclass(frozen=True)
class UnsupportedMouseDevice:
    """Detected physical HID mouse that does NOT match any verified driver profile."""

    hidraw_path: str
    vendor_id: int
    product_id: int
    name: str
    reason: str = "Sin controlador verificado — bloqueado por seguridad para proteger el firmware"

    @property
    def vid_pid(self) -> str:
        return f"{self.vendor_id:04x}:{self.product_id:04x}"


@dataclass(frozen=True)
class MouseCompatibilityScan:
    """Full result of scanning sysfs HID endpoints for compatible and blocked mice."""

    compatible: list[CompatibleMouseMatch]
    unsupported_mice: list[UnsupportedMouseDevice]
    detected_dongles: list[DetectedDongleMatch] = field(default_factory=list)

    @property
    def has_compatible(self) -> bool:
        return bool(self.compatible)

    @property
    def has_controllable(self) -> bool:
        return any(
            m.spec.supports_native_control and m.is_feature_interface and m.has_permission
            for m in self.compatible
        )

    def primary_for_model(self, model_id: str) -> CompatibleMouseMatch | None:
        matches = [m for m in self.compatible if m.spec.model_id == model_id]
        if matches:
            matches.sort(
                key=lambda d: (
                    not d.spec.supports_native_control,
                    not d.is_feature_interface,
                    not d.has_permission,
                    d.hidraw_path,
                )
            )
            return matches[0]

        spec = _MODELS_BY_ID.get(model_id)
        if spec is None or not spec.supports_native_control or not spec.driver_id.startswith("atk_"):
            return None
        dongle_matches = [
            d
            for d in self.detected_dongles
            if d.driver_id == spec.driver_id
            and (not spec.usage_page or (d.usage_page, d.usage) == (spec.usage_page, spec.usage))
        ]
        if not dongle_matches:
            return None
        dongle_matches.sort(key=lambda d: (not d.is_feature_interface, not d.has_permission, d.hidraw_path))
        d0 = dongle_matches[0]
        return CompatibleMouseMatch(
            spec=spec,
            hidraw_path=d0.hidraw_path,
            vendor_id=d0.vendor_id,
            product_id=d0.product_id,
            name=d0.name,
            phys=d0.phys,
            uniq=d0.uniq,
            has_permission=d0.has_permission,
            is_feature_interface=d0.is_feature_interface,
        )


_X8SE_SPEC = MouseModelSpec(
    model_id="attack_shark_x8_se",
    brand="Attack Shark",
    display_name="Attack Shark X8 SE",
    short_name="X8 SE",
    vid_pids=((0x1D57, 0xFA60), (0x1D57, 0xFA65), (0x1D57, 0x2120)),
    max_dpi=25000,
    polling_rates=(125, 250, 500, 1000),
    mesh_qml="x8se3d/X8_se.qml",
    tagline="Sensor óptico 25 000 DPI · 1000 Hz · 6 botones EEPROM · 2.4 GHz / USB-C",
    preview_preset="Stealth Matte",
    supports_native_control=True,
    driver_id="x8se",
    usage_page=0xFF00,
    usage=0x00,
    sensors=("PAW3395",),
)


def _load_atk_catalog_data() -> tuple[
    tuple[MouseModelSpec, ...],
    tuple[dict, ...],
    frozenset[tuple[int, int]],
    frozenset[tuple[int, int]],
]:
    """Load ATK HUB reverse-engineered mouse models, dongles, and safety blocklists."""
    cat_path = Path(__file__).with_name("atk_catalog.json")
    if not cat_path.exists():
        return (), (), frozenset(), frozenset()
    try:
        raw = json.loads(cat_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return (), (), frozenset(), frozenset()

    specs: list[MouseModelSpec] = []
    for item in raw.get("models", ()):
        sensors = tuple(str(s) for s in item.get("sensors", ()))
        max_dpi = int(item.get("max_dpi", 26000) or 26000)
        provider = str(item.get("provider", "COMPX"))
        up = int(item.get("usage_page", 0) or 0)
        us = int(item.get("usage", 0) or 0)
        nl = bool(item.get("is_nearlink", False))
        sens_lbl = "/".join(sensors) if sensors else "NearLink 8K"
        rates = (125, 250, 500, 1000, 2000, 4000, 8000) if max_dpi >= 26000 or nl else (125, 250, 500, 1000)
        driver_id = str(item.get("driver_id", f"atk_{provider.lower()}"))
        has_native_driver = driver_id in ("atk_compx", "atk_bitmouse")
        status_note = (
            "Driver nativo ATK aislado" if has_native_driver else "Catálogo ATK (driver en espera — solo lectura/vista previa)"
        )
        specs.append(
            MouseModelSpec(
                model_id=str(item["model_id"]),
                brand=str(item.get("brand", "ATK")),
                display_name=str(item["display_name"]),
                short_name=str(item.get("short_name", item["display_name"])),
                vid_pids=tuple((int(vp[0]), int(vp[1])) for vp in item.get("vid_pids", ())),
                max_dpi=max_dpi,
                polling_rates=rates,
                mesh_qml="",
                tagline=(f"{sens_lbl} · {max_dpi:,} DPI · {provider} (0x{up:04X}:{us}) · {status_note}").replace(",", " "),
                preview_preset="Stealth Matte",
                supports_native_control=has_native_driver,
                driver_id=driver_id,
                usage_page=up,
                usage=us,
                sensors=sensors,
                cid_mids=tuple(str(c) for c in item.get("cid_mids", ())),
                is_nearlink=nl,
            )
        )

    dongles = tuple(raw.get("dongles", ()))
    boot_vp = frozenset((int(v), int(p)) for v, p in raw.get("blocked_bootloader_vid_pids", ()))
    non_mouse_vp = frozenset(
        (int(entry["vid"]), int(entry["pid"])) for entry in raw.get("blocked_non_mouse_peripherals", ())
    )
    return tuple(specs), dongles, boot_vp, non_mouse_vp


_ATK_SPECS, ATK_DONGLES, BLOCKED_BOOTLOADER_VID_PIDS, BLOCKED_NON_MOUSE_VID_PIDS = _load_atk_catalog_data()

SUPPORTED_MOUSE_MODELS: tuple[MouseModelSpec, ...] = (_X8SE_SPEC, *_ATK_SPECS)

_MODELS_BY_ID: dict[str, MouseModelSpec] = {m.model_id: m for m in SUPPORTED_MOUSE_MODELS}

_SPECS_BY_VIDPID: dict[tuple[int, int], list[MouseModelSpec]] = {}
for _spec in SUPPORTED_MOUSE_MODELS:
    for _vp in _spec.vid_pids:
        _SPECS_BY_VIDPID.setdefault(_vp, []).append(_spec)

_DONGLES_BY_VIDPID: dict[tuple[int, int], list[dict]] = {}
for _dongle in ATK_DONGLES:
    _DONGLES_BY_VIDPID.setdefault((int(_dongle["vid"]), int(_dongle["pid"])), []).append(_dongle)


def list_supported_mouse_models() -> tuple[MouseModelSpec, ...]:
    """Return all mouse models known by Anti-Drift Mouse Studio."""
    return SUPPORTED_MOUSE_MODELS


def get_mouse_model_spec(model_id: str | None) -> MouseModelSpec:
    """Resolve a supported ``MouseModelSpec`` by ID, defaulting safely to X8 SE."""
    if model_id and model_id in _MODELS_BY_ID:
        return _MODELS_BY_ID[model_id]
    return SUPPORTED_MOUSE_MODELS[0]


def extract_hid_usage_pairs(rdesc: bytes) -> set[tuple[int, int]]:
    """Parse HID short/long items to extract ``(usage_page, usage)`` pairs from ``rdesc``."""
    pairs: set[tuple[int, int]] = set()
    if not rdesc:
        return pairs
    i = 0
    n = len(rdesc)
    cur_usage_page: int | None = None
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
        if b_type == 1 and b_tag == 0:  # Global: Usage Page
            cur_usage_page = val
        elif b_type == 2 and b_tag == 0 and cur_usage_page is not None:  # Local: Usage
            pairs.add((cur_usage_page, val))
        i += 1 + b_size
    return pairs


def is_vendor_feature_rdesc(model_id: str, rdesc: bytes) -> bool:
    """Verify the HID report descriptor exposes the exact vendor feature signature for ``model_id``."""
    if not rdesc:
        return False
    if model_id == "attack_shark_x8_se":
        # Feature item (0xB1) with vendor Report IDs 0xA0 (handshake) or 0x04 (DPI config)
        return (b"\xb1" in rdesc) and ((b"\x85\xa0" in rdesc) or (b"\x85\x04" in rdesc))
    spec = _MODELS_BY_ID.get(model_id)
    if spec is None or not spec.usage_page:
        return False
    return (spec.usage_page, spec.usage) in extract_hid_usage_pairs(rdesc)


def is_hid_mouse_rdesc(rdesc: bytes) -> bool:
    """Return True if a HID report descriptor declares a top-level Generic Desktop Mouse."""
    if not rdesc or len(rdesc) < 4:
        return False
    return (0x01, 0x02) in extract_hid_usage_pairs(rdesc) or (
        (b"\x05\x01\x09\x02" in rdesc[:24]) or (b"\x05\x01" in rdesc[:16] and b"\x09\x02" in rdesc[:24])
    )


def _read_hidraw_props(entry: Path) -> tuple[int, int, str, str, str, bytes] | None:
    uevent_path = entry / "device" / "uevent"
    if not uevent_path.exists():
        return None
    try:
        uevent = uevent_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None

    props: dict[str, str] = {}
    for line in uevent.splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            props[k.strip()] = v.strip()

    parts = props.get("HID_ID", "").split(":")
    if len(parts) != 3:
        return None
    try:
        vid = int(parts[1], 16)
        pid = int(parts[2], 16)
    except ValueError:
        return None

    rdesc = b""
    rdesc_path = entry / "device" / "report_descriptor"
    try:
        if rdesc_path.exists():
            rdesc = rdesc_path.read_bytes()
    except OSError:
        pass

    return (
        vid,
        pid,
        props.get("HID_NAME", "HID Device"),
        props.get("HID_PHYS", ""),
        props.get("HID_UNIQ", ""),
        rdesc,
    )


def scan_mouse_compatibility(sysfs_root: Path | None = None) -> MouseCompatibilityScan:
    """Scan ``/sys/class/hidraw`` for verified compatible mice and strictly isolate unknown mice."""
    root = sysfs_root or Path("/sys/class/hidraw")
    if not root.exists():
        return MouseCompatibilityScan(compatible=[], unsupported_mice=[], detected_dongles=[])

    compatible: list[CompatibleMouseMatch] = []
    detected_dongles: list[DetectedDongleMatch] = []
    unsupported_seen_vp: set[tuple[int, int, str]] = set()
    unsupported: list[UnsupportedMouseDevice] = []

    for entry in sorted(root.iterdir(), key=lambda p: p.name):
        if not entry.name.startswith("hidraw"):
            continue
        parsed = _read_hidraw_props(entry)
        if parsed is None:
            continue
        vid, pid, name, phys, uniq, rdesc = parsed
        dev_path = f"/dev/{entry.name}"
        has_perm = os.access(dev_path, os.R_OK | os.W_OK)
        vp = (vid, pid)

        if vp in BLOCKED_BOOTLOADER_VID_PIDS:
            key = (vid, pid, name)
            if key not in unsupported_seen_vp:
                unsupported_seen_vp.add(key)
                unsupported.append(
                    UnsupportedMouseDevice(
                        hidraw_path=dev_path,
                        vendor_id=vid,
                        product_id=pid,
                        name=name,
                        reason="Modo Bootloader / DFU — bloqueado permanentemente por seguridad",
                    )
                )
            continue

        if vp in BLOCKED_NON_MOUSE_VID_PIDS:
            continue

        usages = extract_hid_usage_pairs(rdesc)
        is_mouse_boot = is_hid_mouse_rdesc(rdesc)

        # 1. Check ATK wireless dongles whose exact (usage_page, usage) matches this interface
        dongle_matched = False
        for d_info in _DONGLES_BY_VIDPID.get(vp, ()):
            d_up = int(d_info["usage_page"])
            d_us = int(d_info["usage"])
            if (d_up, d_us) in usages:
                detected_dongles.append(
                    DetectedDongleMatch(
                        provider=str(d_info["provider"]),
                        driver_id=str(d_info["driver_id"]),
                        hidraw_path=dev_path,
                        vendor_id=vid,
                        product_id=pid,
                        name=str(d_info["name"]),
                        phys=phys,
                        uniq=uniq,
                        has_permission=has_perm,
                        is_feature_interface=True,
                        usage_page=d_up,
                        usage=d_us,
                    )
                )
                dongle_matched = True

        # 2. Check registered mouse models
        candidate_specs = _SPECS_BY_VIDPID.get(vp, [])
        vendor_matching_specs = [
            sp for sp in candidate_specs if is_vendor_feature_rdesc(sp.model_id, rdesc)
        ]
        matched_any_mouse = False
        if vendor_matching_specs:
            for sp in vendor_matching_specs:
                compatible.append(
                    CompatibleMouseMatch(
                        spec=sp,
                        hidraw_path=dev_path,
                        vendor_id=vid,
                        product_id=pid,
                        name=name,
                        phys=phys,
                        uniq=uniq,
                        has_permission=has_perm,
                        is_feature_interface=True,
                    )
                )
            matched_any_mouse = True
        elif candidate_specs and is_mouse_boot and not dongle_matched:
            for sp in candidate_specs:
                compatible.append(
                    CompatibleMouseMatch(
                        spec=sp,
                        hidraw_path=dev_path,
                        vendor_id=vid,
                        product_id=pid,
                        name=name,
                        phys=phys,
                        uniq=uniq,
                        has_permission=has_perm,
                        is_feature_interface=False,
                    )
                )
            matched_any_mouse = True
        elif not candidate_specs and not dongle_matched and _DONGLES_BY_VIDPID.get(vp) and is_mouse_boot:
            # Mouse input endpoint belonging to an ATK dongle PID
            d0 = _DONGLES_BY_VIDPID[vp][0]
            detected_dongles.append(
                DetectedDongleMatch(
                    provider=str(d0["provider"]),
                    driver_id=str(d0["driver_id"]),
                    hidraw_path=dev_path,
                    vendor_id=vid,
                    product_id=pid,
                    name=str(d0["name"]),
                    phys=phys,
                    uniq=uniq,
                    has_permission=has_perm,
                    is_feature_interface=False,
                    usage_page=int(d0["usage_page"]),
                    usage=int(d0["usage"]),
                )
            )
            dongle_matched = True

        if matched_any_mouse or dongle_matched:
            continue

        # Record any non-compatible physical mouse for visibility, never for control
        if is_mouse_boot:
            key = (vid, pid, name)
            if key not in unsupported_seen_vp:
                unsupported_seen_vp.add(key)
                unsupported.append(
                    UnsupportedMouseDevice(
                        hidraw_path=dev_path,
                        vendor_id=vid,
                        product_id=pid,
                        name=name,
                    )
                )

    compatible.sort(
        key=lambda d: (
            not d.spec.supports_native_control,
            not d.is_feature_interface,
            not d.has_permission,
            d.spec.display_name,
            d.hidraw_path,
        )
    )
    detected_dongles.sort(key=lambda d: (not d.is_feature_interface, not d.has_permission, d.hidraw_path))
    return MouseCompatibilityScan(
        compatible=compatible,
        unsupported_mice=unsupported,
        detected_dongles=detected_dongles,
    )


def verify_write_target_safety(
    model_id: str,
    hidraw_path: str,
    sysfs_root: Path | None = None,
    *,
    expected_driver_id: str | None = None,
) -> CompatibleMouseMatch:
    """Strictly verify at I/O time that ``hidraw_path`` belongs to a verified, controllable ``model_id``.

    Refuses with ``ValueError`` before opening/writing if the device does not match both
    the exact VID/PID tuple and the vendor Feature Report descriptor of ``model_id``,
    or if ``expected_driver_id`` does not match the model's isolated protocol driver.
    """
    spec = _MODELS_BY_ID.get(model_id)
    if spec is None or not spec.supports_native_control:
        raise ValueError(f"BLOQUEO DE SEGURIDAD: el modelo '{model_id}' no tiene controlador nativo verificado.")
    if expected_driver_id is not None and spec.driver_id != expected_driver_id:
        raise ValueError(
            f"BLOQUEO DE SEGURIDAD: el driver '{expected_driver_id}' no puede controlar "
            f"{spec.display_name} (driver '{spec.driver_id}')."
        )

    dev_name = os.path.basename(hidraw_path)
    root = sysfs_root or Path("/sys/class/hidraw")
    entry = root / dev_name
    parsed = _read_hidraw_props(entry)
    if parsed is None:
        raise ValueError(
            f"BLOQUEO DE SEGURIDAD: no se pudo verificar la firma sysfs de {hidraw_path}; escritura abortada."
        )

    vid, pid, name, phys, uniq, rdesc = parsed
    if expected_driver_id == "x8se" and vid in (0x373B, 0x3554):
        raise ValueError(
            f"BLOQUEO DE SEGURIDAD: el driver Attack Shark X8 SE rechazó el Vendor ID ATK ({vid:04X}:{pid:04X})."
        )
    if expected_driver_id and expected_driver_id.startswith("atk_") and vid == 0x1D57:
        raise ValueError(
            f"BLOQUEO DE SEGURIDAD: el driver ATK rechazó el dispositivo Attack Shark/Compx-2.4G ({vid:04X}:{pid:04X})."
        )
    if (vid, pid) in BLOCKED_BOOTLOADER_VID_PIDS:
        raise ValueError(
            f"BLOQUEO DE SEGURIDAD: {hidraw_path} ({vid:04X}:{pid:04X}) está en modo Bootloader/DFU."
        )
    if (vid, pid) in BLOCKED_NON_MOUSE_VID_PIDS:
        raise ValueError(
            f"BLOQUEO DE SEGURIDAD: {hidraw_path} ({vid:04X}:{pid:04X}) es un periférico no-mouse."
        )
    dongle_entries = _DONGLES_BY_VIDPID.get((vid, pid), ()) if spec.driver_id.startswith("atk_") else ()
    matching_dongle = next(
        (
            d
            for d in dongle_entries
            if str(d.get("driver_id", "")) == spec.driver_id
            and (not spec.usage_page or (int(d["usage_page"]), int(d["usage"])) == (spec.usage_page, spec.usage))
        ),
        None,
    )
    if (vid, pid) not in spec.vid_pids and matching_dongle is None:
        raise ValueError(
            f"BLOQUEO DE SEGURIDAD: {hidraw_path} ({vid:04X}:{pid:04X}) no coincide con {spec.display_name}."
        )
    has_feature_rdesc = is_vendor_feature_rdesc(spec.model_id, rdesc) or (
        matching_dongle is not None
        and (int(matching_dongle["usage_page"]), int(matching_dongle["usage"])) in extract_hid_usage_pairs(rdesc)
    )
    if not has_feature_rdesc:
        raise ValueError(
            f"BLOQUEO DE SEGURIDAD: {hidraw_path} no expone la interfaz Feature HID verificada para {spec.display_name}."
        )

    return CompatibleMouseMatch(
        spec=spec,
        hidraw_path=hidraw_path,
        vendor_id=vid,
        product_id=pid,
        name=name,
        phys=phys,
        uniq=uniq,
        has_permission=os.access(hidraw_path, os.R_OK | os.W_OK),
        is_feature_interface=True,
    )
