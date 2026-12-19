"""Transparent GATT proxy for the MEATER+.

Connects to the real device as a client, mirrors its custom GATT service as a local
GATT server advertised as "MEATER+" (so the phone app can connect to this machine
instead), relays notifications, and publishes the temperatures to MQTT.

Writes from the app are only logged unless ``forward_writes`` is set. Raises
``ProxyError`` when the real link drops or no temperature arrives for ``WATCHDOG``
seconds, so a supervisor (systemd) can restart it.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import signal
import sys
import time
from typing import TYPE_CHECKING, Any

from bleak import BleakClient, BleakScanner
from bleak.exc import BleakError
from bless import BlessServer, GATTAttributePermissions
from bless import GATTCharacteristicProperties as P
from bless.backends.bluezdbus.dbus.application import BlueZGattApplication

from . import advertising
from .config import Settings
from .mqtt import Publisher
from .protocol import BATT_UUID, SERVICE_UUID, TEMP_UUID, Reading, decode_battery

if TYPE_CHECKING:
    from bleak.backends.characteristic import BleakGATTCharacteristic

log = logging.getLogger("meater.proxy")

WATCHDOG = 90  # seconds without a temperature notification
POLL_EVERY = 30  # seconds between refreshes of characteristics that do not notify
PUBLISH_EVERY = 5  # seconds between MQTT messages
OP_TIMEOUT = 8  # per GATT read; the real link needs ~2 s per operation
SUBSCRIBE_TIMEOUT = 10
DISCONNECT_TIMEOUT = 10


PROP_MAP = {
    "read": P.read,
    "write": P.write,
    "write-without-response": P.write_without_response,
    "notify": P.notify,
    "indicate": P.indicate,
}


class ProxyError(RuntimeError):
    """The proxy cannot continue and should be restarted."""


def _patch_bless_advertising() -> None:
    """Let bless register the GATT application and set the adapter name only."""

    async def start_advertising(self: Any, adapter: Any) -> None:
        await self.set_name(adapter, self.app_name)

    BlueZGattApplication.start_advertising = start_advertising  # type: ignore[method-assign]


class Proxy:
    def __init__(self, settings: Settings, *, forward_writes: bool = False) -> None:
        self.settings = settings
        self.forward_writes = forward_writes
        self.pub = Publisher(settings)
        self.chars: dict[str, BleakGATTCharacteristic] = {}
        self.notify_failed: set[str] = set()
        self.battery: int | None = None
        self.last_temp = time.monotonic()
        self.last_pub = 0.0
        self.real: BleakClient
        self.server: Any
        self.loop = asyncio.get_running_loop()

    async def run(self) -> None:
        _patch_bless_advertising()
        # SIGTERM (systemctl stop) would otherwise kill the process without running `finally`.
        task = asyncio.current_task()
        if task is not None:
            for sig in (signal.SIGTERM, signal.SIGINT):
                self.loop.add_signal_handler(sig, task.cancel)
        try:
            await self._connect()
            await self._mirror()
            await self._subscribe()
            await self._serve()
        finally:
            self.pub.online(False)
            await asyncio.to_thread(advertising.stop, self.settings)
            await self._disconnect()
            self.pub.close()

    async def _disconnect(self) -> None:
        """Release the real device: it accepts one central, and a stale link hides it."""
        real: BleakClient | None = getattr(self, "real", None)
        if real is None or not real.is_connected:
            return
        try:
            await asyncio.wait_for(real.disconnect(), DISCONNECT_TIMEOUT)
            log.info("disconnected from the real device")
        except (TimeoutError, BleakError, OSError) as e:
            log.warning("could not disconnect from the real device: %r", e)

    async def _connect(self) -> None:
        addr = self.settings.meater_addr
        if addr is None:
            msg = "MEATER_ADDR is required for the proxy (find it with: meater-bridge scan)"
            raise ProxyError(msg)
        dev = await BleakScanner.find_device_by_address(addr, timeout=30)
        if dev is None:
            msg = "real device not advertising (is something else connected to it?)"
            raise ProxyError(msg)
        self.real = BleakClient(dev, timeout=120)
        try:
            await self.real.connect()
        except (TimeoutError, BleakError) as e:
            msg = f"could not connect to {addr}: {e!r}"
            raise ProxyError(msg) from e
        log.info("connected to real device %s", addr)

    async def _mirror(self) -> None:
        """Create a local GATT server with the same characteristics and current values."""
        svc = next(s for s in self.real.services if s.uuid.lower() == SERVICE_UUID)
        self.server = BlessServer(name="MEATER+", loop=self.loop)
        await self.server.add_new_service(SERVICE_UUID)
        for ch in svc.characteristics:
            props = P(0)
            for p in ch.properties:
                if p in PROP_MAP:
                    props |= PROP_MAP[p]
            perm = GATTAttributePermissions(0)
            if "read" in ch.properties:
                perm |= GATTAttributePermissions.readable
            if any(p.startswith("write") for p in ch.properties):
                perm |= GATTAttributePermissions.writeable
            val = bytearray()
            if "read" in ch.properties:
                try:
                    val = bytearray(await self._read(ch))
                except Exception as e:
                    log.warning("initial read %s failed: %s", ch.uuid, e)
                else:
                    if ch.uuid.lower() == BATT_UUID:
                        self.battery = decode_battery(bytes(val))
            await self.server.add_new_characteristic(SERVICE_UUID, ch.uuid, props, val, perm)
            self.chars[ch.uuid.lower()] = ch
            log.info("mirrored %s %s = %s", ch.uuid, ch.properties, bytes(val).hex())
        self.server.read_request_func = self._on_read
        self.server.write_request_func = self._on_write

    async def _read(self, ch: BleakGATTCharacteristic) -> bytes:
        return bytes(await asyncio.wait_for(self.real.read_gatt_char(ch), OP_TIMEOUT))

    def _on_read(self, characteristic: Any, **_: Any) -> Any:
        log.info("APP READ  %s = %s", characteristic.uuid, bytes(characteristic.value or b"").hex())
        return characteristic.value

    def _on_write(self, characteristic: Any, value: Any, **_: Any) -> None:
        log.info(
            "APP WRITE %s <- %s%s",
            characteristic.uuid,
            bytes(value).hex(),
            " (forwarded)" if self.forward_writes else " (NOT forwarded)",
        )
        characteristic.value = value
        if self.forward_writes:
            ch = self.chars[str(characteristic.uuid).lower()]
            asyncio.run_coroutine_threadsafe(
                self.real.write_gatt_char(ch, bytes(value), response="write" in ch.properties),
                self.loop,
            )

    def _push(self, uuid: str, data: bytes) -> None:
        """Update the local characteristic and notify a connected phone if the value changed."""
        c = self.server.get_characteristic(uuid)
        if c is not None and bytes(c.value or b"") != data:
            c.value = bytearray(data)
            self.server.update_value(SERVICE_UUID, uuid)

    def _on_notify(self, uuid: str, data: bytes) -> None:
        log.debug("REAL NOTIFY %s = %s", uuid, data.hex())
        self._push(uuid, data)
        if uuid == BATT_UUID:
            self.battery = decode_battery(data)
        elif uuid == TEMP_UUID:
            now = time.monotonic()
            self.last_temp = now
            if now - self.last_pub >= PUBLISH_EVERY:
                self.last_pub = now
                self.pub.reading(
                    Reading.from_bytes(data, battery_raw=self.battery, ts=int(time.time()))
                )

    async def _subscribe(self) -> None:
        for u, ch in self.chars.items():
            if "notify" not in ch.properties and "indicate" not in ch.properties:
                continue

            def cb(_: Any, data: bytearray, u: str = u) -> None:
                self._on_notify(u, bytes(data))

            try:
                await asyncio.wait_for(self.real.start_notify(ch, cb), SUBSCRIBE_TIMEOUT)
                log.info("subscribed to %s", u)
            except Exception as e:
                log.warning("cannot subscribe to %s (%s); will poll it", u, e)
                self.notify_failed.add(u)

    async def _poll(self) -> None:
        """Refresh readable characteristics that do not notify, so the cache stays fresh."""
        for u, ch in self.chars.items():
            notifies = "notify" in ch.properties or "indicate" in ch.properties
            if "read" in ch.properties and (u in self.notify_failed or not notifies):
                try:
                    data = await self._read(ch)
                    self._push(u, data)
                    if u == BATT_UUID:
                        self.battery = decode_battery(data)
                except Exception as e:
                    log.warning("poll %s: %r", u, e)

    async def _serve(self) -> None:
        # Startup (connect and mirroring) can take a minute: start the watchdog clock now.
        self.last_temp = time.monotonic()
        await self.server.start()
        await asyncio.to_thread(advertising.start, self.settings)
        keepalive = asyncio.create_task(advertising.keepalive(self.settings))
        log.info("advertising as MEATER+ via raw HCI")
        try:
            last_poll = 0.0
            while True:
                if not self.real.is_connected:
                    msg = "lost the real device"
                    raise ProxyError(msg)
                if time.monotonic() - self.last_temp > WATCHDOG:
                    msg = f"no temperature notification for {WATCHDOG}s"
                    raise ProxyError(msg)
                if time.monotonic() - last_poll >= POLL_EVERY:
                    last_poll = time.monotonic()
                    await self._poll()
                await asyncio.sleep(2)
        finally:
            keepalive.cancel()


async def run(settings: Settings, *, forward_writes: bool = False) -> None:
    await Proxy(settings, forward_writes=forward_writes).run()


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="meater-proxy",
        description="Imitate the MEATER block for the phone app while publishing to MQTT.",
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="debug logging")
    parser.add_argument(
        "--forward-writes",
        action="store_true",
        help="forward the app's GATT writes to the real device (default: log only)",
    )
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(message)s",
    )
    try:
        asyncio.run(run(Settings(), forward_writes=args.forward_writes))
    except ProxyError as e:
        log.error("%s; exiting", e)
        sys.exit(1)
    except asyncio.CancelledError:  # SIGTERM or Ctrl-C: cleanup already ran in Proxy.run
        log.info("stopped")
