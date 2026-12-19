"""MEATER GATT UUIDs and payload decoding.

Everything here is reverse engineered and only verified on one MEATER 2 Plus.
"""

from __future__ import annotations

from dataclasses import dataclass

SERVICE_UUID = "c9e2746c-59f1-4e54-a0dd-e1e54555cf8b"
TEMP_UUID = "7edda774-045e-4bbf-909b-45d1991a2876"
BATT_UUID = "2adb4877-68d8-4884-bd3c-d83853bf27b8"

# Raw value to degrees C. The +8 offset comes from community work on the original
# MEATER and is UNVERIFIED on the 2 Plus (the app may read ~0.25 C lower).
RAW_OFFSET = 8
RAW_DIVISOR = 32.0


def raw_to_c(v: float) -> float:
    return (v + RAW_OFFSET) / RAW_DIVISOR


@dataclass(frozen=True, slots=True)
class Temperatures:
    """Decoded temperature characteristic."""

    tip_c: float
    ambient_c: float
    internal_min_c: float
    internal_max_c: float
    sensors_c: tuple[float, ...]
    raw_hex: str

    def to_payload(self) -> dict[str, float | str]:
        out: dict[str, float | str] = {
            "tip_c": self.tip_c,
            "ambient_c": self.ambient_c,
            "internal_min_c": self.internal_min_c,
            "internal_max_c": self.internal_max_c,
        }
        out.update({f"s{i}_c": v for i, v in enumerate(self.sensors_c)})
        out["raw_hex"] = self.raw_hex
        return out


def _u16le(data: bytes, count: int) -> list[int]:
    return [data[i] | (data[i + 1] << 8) for i in range(0, count * 2, 2)]


def decode_temp(data: bytes) -> Temperatures:
    """Decode the temperature characteristic.

    12 bytes (MEATER 2 Plus): six little-endian uint16 sensors. s0 is the tip side
    (coldest internal), s1-s4 are further internal sensors, s5 is ambient.
    6 bytes (original MEATER): tip and ambient, using the legacy ambient formula.
    """
    if len(data) >= 12:
        s = tuple(round(raw_to_c(v), 2) for v in _u16le(data, 6))
        internal = s[:5]
        return Temperatures(
            tip_c=s[0],
            ambient_c=s[5],
            internal_min_c=min(internal),
            internal_max_c=max(internal),
            sensors_c=s,
            raw_hex=data.hex(),
        )
    if len(data) < 6:
        msg = f"temperature payload too short: {len(data)} bytes"
        raise ValueError(msg)
    tip, ra, oa = _u16le(data, 3)
    ambient = tip + max(0, (ra - min(48, oa)) * 16 * 589) / 1487.0
    tip_c = round(raw_to_c(tip), 2)
    ambient_c = round(raw_to_c(ambient), 2)
    return Temperatures(
        tip_c=tip_c,
        ambient_c=ambient_c,
        internal_min_c=tip_c,
        internal_max_c=tip_c,
        sensors_c=(tip_c,),
        raw_hex=data.hex(),
    )


def decode_battery(data: bytes) -> int:
    """First byte, raw: its meaning on the 2 Plus is not understood yet."""
    return data[0]
