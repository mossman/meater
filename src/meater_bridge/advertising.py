"""Raw HCI advertising.

BlueZ's advertising API cannot fit a name, a 128-bit service UUID and manufacturer data
into the 31 byte limit, so the advertisement is split into advertising data (flags and
UUIDs) and scan response (name and manufacturer data) and sent with ``hcitool``.
Needs passwordless ``sudo hcitool`` (or CAP_NET_ADMIN on hcitool).
"""

from __future__ import annotations

import asyncio
import logging
import subprocess
import uuid

from .config import Settings
from .protocol import SERVICE_UUID

log = logging.getLogger("meater.adv")

MEATER_COMPANY_ID = 0x037B
KEEPALIVE_SECONDS = 3


def _pad(b: bytes) -> str:
    if len(b) > 31:
        msg = f"advertising payload too long: {len(b)} bytes"
        raise ValueError(msg)
    return " ".join(f"{x:02x}" for x in bytes([len(b)]) + b + bytes(31 - len(b)))


def hci(settings: Settings, opcode: str, hexbytes: str) -> str:
    """Run one LE controller command (OGF 0x08) and return the last line of output."""
    r = subprocess.run(  # noqa: S603
        ["sudo", "-n", "hcitool", "-i", settings.hci_dev, "cmd", "0x08", opcode, *hexbytes.split()],  # noqa: S607
        capture_output=True,
        text=True,
        check=False,
    )
    lines = r.stdout.strip().splitlines()
    return lines[-1] if lines else r.stderr.strip()


def start(settings: Settings) -> None:
    adv = (
        bytes.fromhex("020106")  # flags
        + bytes.fromhex("03030a18")  # 16-bit UUID 0x180a
        + b"\x11\x07"
        + uuid.UUID(SERVICE_UUID).bytes[::-1]
    )
    mfr = (
        bytes([0x0C, 0xFF])
        + MEATER_COMPANY_ID.to_bytes(2, "little")
        + bytes.fromhex(settings.meater_mfr)
    )
    scan = b"\x08\x09MEATER+" + mfr
    hci(settings, "0x000a", "00")
    log.info(
        "adv params: %s", hci(settings, "0x0006", "a0 00 a0 00 00 00 00 00 00 00 00 00 00 07 00")
    )
    log.info("adv data:   %s", hci(settings, "0x0008", _pad(adv)))
    log.info("scan rsp:   %s", hci(settings, "0x0009", _pad(scan)))
    log.info("adv enable: %s", hci(settings, "0x000a", "01"))


def stop(settings: Settings) -> None:
    hci(settings, "0x000a", "00")


async def keepalive(settings: Settings) -> None:
    """The controller stops advertising while a phone is connected; re-enable it afterwards."""
    while True:
        await asyncio.sleep(KEEPALIVE_SECONDS)
        await asyncio.to_thread(hci, settings, "0x000a", "01")
