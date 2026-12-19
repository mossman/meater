"""Command line entry point."""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys

from . import __version__, bridge
from .config import Settings


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="meater-bridge", description="MEATER 2 Plus BLE to MQTT bridge and GATT proxy."
    )
    p.add_argument("--version", action="version", version=__version__)
    p.add_argument("-v", "--verbose", action="store_true", help="debug logging")
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("scan", help="list BLE devices nearby (find the MEATER address)")
    sub.add_parser("discover", help="connect once and dump GATT services and values")
    s = sub.add_parser("sample", help="print decoded readings without MQTT")
    s.add_argument("--seconds", type=int, default=20)
    sub.add_parser("bridge", help="publish readings to MQTT (phone app must be closed)")
    pr = sub.add_parser("proxy", help="bridge plus a GATT server so the phone app keeps working")
    pr.add_argument(
        "--forward-writes",
        action="store_true",
        help="forward the app's GATT writes to the real device (default: log only)",
    )
    return p


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(message)s",
    )
    settings = Settings.from_env()
    match args.command:
        case "scan":
            asyncio.run(bridge.scan())
        case "discover":
            asyncio.run(bridge.discover(settings))
        case "sample":
            asyncio.run(bridge.sample(settings, args.seconds))
        case "bridge":
            asyncio.run(bridge.run(settings))
        case "proxy":
            from . import proxy

            try:
                asyncio.run(proxy.run(settings, forward_writes=args.forward_writes))
            except proxy.ProxyError as e:
                logging.getLogger("meater.proxy").error("%s; exiting", e)
                sys.exit(1)
