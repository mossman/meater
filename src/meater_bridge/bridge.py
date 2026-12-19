"""Plain BLE to MQTT bridge, plus the scan/discover/sample helpers.

The real device accepts one BLE central at a time: close the phone app first, and do
not run this together with the proxy.
"""

from __future__ import annotations

import asyncio
import logging
import time

from bleak import BleakClient, BleakScanner
from bleak.backends.device import BLEDevice

from .config import Settings
from .mqtt import Publisher
from .protocol import BATT_UUID, TEMP_UUID, Reading, decode_battery

log = logging.getLogger("meater.bridge")

POLL_SECONDS = 5
BATTERY_EVERY = 12  # polls


async def find_device(settings: Settings) -> BLEDevice | None:
    if settings.meater_addr:
        return await BleakScanner.find_device_by_address(settings.meater_addr, timeout=30)
    log.info("scanning for a MEATER...")
    return await BleakScanner.find_device_by_filter(
        lambda d, ad: (d.name or ad.local_name or "").upper().startswith("MEATER"),
        timeout=20,
    )


async def scan() -> None:
    """List every BLE device seen for 20 s with RSSI, service UUIDs and manufacturer data."""
    found = await BleakScanner.discover(timeout=20, return_adv=True)
    for addr, (d, ad) in sorted(found.items(), key=lambda kv: -kv[1][1].rssi):
        print(f"{addr}  rssi={ad.rssi:4}  name={d.name or ad.local_name!r}")
        if ad.service_uuids:
            print("    services:", ad.service_uuids)
        for k, v in ad.manufacturer_data.items():
            print(f"    mfr 0x{k:04x}: {v.hex()}")
        for k, sv in ad.service_data.items():
            print(f"    svcdata {k}: {sv.hex()}")


async def discover(settings: Settings) -> None:
    """Connect once and dump every service, characteristic and readable value."""
    dev = await find_device(settings)
    if dev is None:
        msg = "no MEATER found (is the phone app closed? probe out of the charger?)"
        raise SystemExit(msg)
    async with BleakClient(dev) as c:
        for s in c.services:
            print("SERVICE", s.uuid)
            for ch in s.characteristics:
                line = f"  CHAR {ch.uuid} {ch.properties}"
                if "read" in ch.properties:
                    try:
                        line += "  = " + (await c.read_gatt_char(ch)).hex()
                    except Exception as e:
                        line += f"  (read failed: {e})"
                print(line)


async def sample(settings: Settings, seconds: int = 20) -> None:
    """Print decoded readings once a second without touching MQTT."""
    dev = await find_device(settings)
    if dev is None:
        raise SystemExit("no MEATER found")
    async with BleakClient(dev) as c:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            data = bytes(await c.read_gatt_char(TEMP_UUID))
            print(
                Reading.from_bytes(data, battery_raw=None, ts=int(time.time())).model_dump_json(),
                flush=True,
            )
            await asyncio.sleep(1)


async def run(settings: Settings) -> None:
    pub = Publisher(settings)
    while True:
        try:
            dev = await find_device(settings)
            if dev is None:
                log.warning("device not found, retrying")
                pub.online(False)
                continue
            async with BleakClient(dev) as c:
                log.info("connected")
                battery: int | None = None
                n = 0
                while c.is_connected:
                    data = bytes(await c.read_gatt_char(TEMP_UUID))
                    if n % BATTERY_EVERY == 0:
                        battery = decode_battery(bytes(await c.read_gatt_char(BATT_UUID)))
                    n += 1
                    reading = Reading.from_bytes(data, battery_raw=battery, ts=int(time.time()))
                    pub.reading(reading)
                    log.info("%s", reading.model_dump_json())
                    await asyncio.sleep(POLL_SECONDS)
        except Exception as e:
            log.warning("error: %s; reconnecting in 10s", e)
        pub.online(False)
        await asyncio.sleep(10)
