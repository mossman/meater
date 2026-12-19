"""Minimal raw HCI command socket (Linux).

Sends one LE controller command and waits for its Command Complete event, the same
thing ``hcitool cmd`` does, without the external tool or sudo. Needs CAP_NET_RAW
(e.g. ``AmbientCapabilities=CAP_NET_RAW`` in the systemd unit). bluetoothd can keep
running: the raw channel does not take the adapter away from it.
"""

from __future__ import annotations

import socket
import struct
from types import TracebackType
from typing import Self

OGF_LE = 0x08
HCI_COMMAND_PKT = 0x01
HCI_EVENT_PKT = 0x04
EVT_CMD_COMPLETE = 0x0E
SOL_HCI = 0
HCI_FILTER = 2


class HciError(OSError):
    """The controller rejected a command."""

    def __init__(self, opcode: int, status: int) -> None:
        super().__init__(f"HCI command 0x{opcode:04x} failed with status 0x{status:02x}")
        self.opcode = opcode
        self.status = status


def opcode(ogf: int, ocf: int) -> int:
    return (ogf << 10) | ocf


class HciSocket:
    def __init__(self, dev_id: int = 0, timeout: float = 2.0) -> None:
        self._sock = socket.socket(socket.AF_BLUETOOTH, socket.SOCK_RAW, socket.BTPROTO_HCI)
        self._sock.settimeout(timeout)
        self._sock.bind((dev_id,))

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self._sock.close()

    def command(self, ogf: int, ocf: int, params: bytes = b"") -> bytes:
        """Send a command and return the return parameters (status byte first).

        Raises HciError for a non-zero status.
        """
        op = opcode(ogf, ocf)
        # Only deliver the Command Complete event for this opcode.
        flt = struct.pack("<IIIHxx", 1 << HCI_EVENT_PKT, 1 << EVT_CMD_COMPLETE, 0, op)
        self._sock.setsockopt(SOL_HCI, HCI_FILTER, flt)
        self._sock.send(struct.pack("<BHB", HCI_COMMAND_PKT, op, len(params)) + params)
        while True:
            pkt = self._sock.recv(260)
            # packet type, event, length, num commands, opcode (2), return parameters...
            if len(pkt) >= 7 and pkt[0] == HCI_EVENT_PKT and pkt[1] == EVT_CMD_COMPLETE:
                (done,) = struct.unpack_from("<H", pkt, 4)
                if done == op:
                    ret = pkt[6:]
                    if ret[0] != 0:
                        raise HciError(op, ret[0])
                    return ret
