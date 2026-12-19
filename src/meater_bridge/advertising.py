"""Raw HCI advertising.

BlueZ's advertising API cannot fit a name, a 128-bit service UUID and manufacturer data
into the 31 byte limit, so the advertisement is split into advertising data (flags and
UUIDs) and scan response (name and manufacturer data) and sent as LE controller commands.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from typing import TYPE_CHECKING

from .hci import OGF_LE, HciError, HciSocket
from .protocol import SERVICE_UUID

if TYPE_CHECKING:
    from .config import Settings

log = logging.getLogger("meater.adv")

MEATER_COMPANY_ID = 0x037B
KEEPALIVE_SECONDS = 3
ADV_MAX = 31

OCF_SET_ADV_PARAMS = 0x0006
OCF_SET_ADV_DATA = 0x0008
OCF_SET_SCAN_RSP = 0x0009
OCF_SET_ADV_ENABLE = 0x000A

# 100 ms interval, connectable undirected, public address, all channels, no filter.
ADV_PARAMS = bytes.fromhex("a000a0000000000000000000000700")


def _padded(b: bytes) -> bytes:
    """Length-prefixed, zero padded to the fixed 31 byte advertising field."""
    if len(b) > ADV_MAX:
        msg = f"advertising payload too long: {len(b)} bytes"
        raise ValueError(msg)
    return bytes([len(b)]) + b + bytes(ADV_MAX - len(b))


def adv_data() -> bytes:
    return (
        bytes.fromhex("020106")  # flags
        + bytes.fromhex("03030a18")  # 16-bit UUID 0x180a
        + b"\x11\x07"  # complete list of 128-bit UUIDs
        + uuid.UUID(SERVICE_UUID).bytes[::-1]
    )


def scan_response(settings: Settings) -> bytes:
    name = b"\x08\x09MEATER+"
    mfr_payload = MEATER_COMPANY_ID.to_bytes(2, "little") + bytes.fromhex(settings.meater_mfr)
    return name + bytes([len(mfr_payload) + 1, 0xFF]) + mfr_payload


def _set_enabled(settings: Settings, *, on: bool) -> None:
    with HciSocket(settings.hci_dev) as s:
        s.command(OGF_LE, OCF_SET_ADV_ENABLE, b"\x01" if on else b"\x00")


def start(settings: Settings) -> None:
    with HciSocket(settings.hci_dev) as s:
        try:
            s.command(OGF_LE, OCF_SET_ADV_ENABLE, b"\x00")
        except HciError:  # already disabled
            log.debug("advertising was not enabled")
        s.command(OGF_LE, OCF_SET_ADV_PARAMS, ADV_PARAMS)
        s.command(OGF_LE, OCF_SET_ADV_DATA, _padded(adv_data()))
        s.command(OGF_LE, OCF_SET_SCAN_RSP, _padded(scan_response(settings)))
        s.command(OGF_LE, OCF_SET_ADV_ENABLE, b"\x01")


def stop(settings: Settings) -> None:
    try:
        _set_enabled(settings, on=False)
    except HciError:  # was not advertising
        log.debug("advertising was not enabled")
    except OSError as e:
        log.warning("could not stop advertising: %s", e)


async def keepalive(settings: Settings) -> None:
    """The controller stops advertising while a phone is connected; re-enable it afterwards."""
    while True:
        await asyncio.sleep(KEEPALIVE_SECONDS)
        try:
            await asyncio.to_thread(_set_enabled, settings, on=True)
        except HciError:  # already advertising
            log.debug("advertising already enabled")
        except OSError as e:
            log.warning("could not re-enable advertising: %s", e)
