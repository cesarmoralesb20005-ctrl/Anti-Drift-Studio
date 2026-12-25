"""Strictly isolated native Linux hidraw drivers for non-X8SE mouse families.

Each module inside ``antidrift.mouse.drivers`` operates exclusively on its own
protocol family and hardware identifiers. None of these modules import or touch
``antidrift.mouse.x8se``.
"""

from .bitmouse import (
    BITMOUSE_DRIVER_ID,
    ATKBitMouseClient,
    validate_safe_bitmouse_packet,
)
from .common import (
    ATK_VENDOR_ID,
    ATKDeviceInfo,
    ATKInputEvent,
    ATKMouseConfig,
    BITMOUSE_VENDOR_IDS,
    COMPX_VENDOR_IDS,
    DEFAULT_ATK_POLLING_RATES,
    SUPPORTED_ATK_ACTIONS,
    has_left_click_action,
)
from .compx import (
    COMPX_DRIVER_ID,
    ATKCompxClient,
    clamp_compx_dpi,
    decode_compx_dpi,
    encode_compx_dpi,
    validate_safe_compx_packet,
)

__all__ = [
    "ATK_VENDOR_ID",
    "ATKBitMouseClient",
    "ATKCompxClient",
    "ATKDeviceInfo",
    "ATKInputEvent",
    "ATKMouseConfig",
    "BITMOUSE_DRIVER_ID",
    "BITMOUSE_VENDOR_IDS",
    "COMPX_DRIVER_ID",
    "COMPX_VENDOR_IDS",
    "DEFAULT_ATK_POLLING_RATES",
    "SUPPORTED_ATK_ACTIONS",
    "clamp_compx_dpi",
    "decode_compx_dpi",
    "encode_compx_dpi",
    "has_left_click_action",
    "validate_safe_bitmouse_packet",
    "validate_safe_compx_packet",
]
