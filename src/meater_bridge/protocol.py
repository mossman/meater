"""MEATER GATT UUIDs and payload decoding.

Everything here is reverse engineered and only verified on one MEATER 2 Plus.
"""

from __future__ import annotations

from typing import Self

from pydantic import BaseModel, ConfigDict, computed_field

SERVICE_UUID = "c9e2746c-59f1-4e54-a0dd-e1e54555cf8b"
TEMP_UUID = "7edda774-045e-4bbf-909b-45d1991a2876"
BATT_UUID = "2adb4877-68d8-4884-bd3c-d83853bf27b8"

SENSORS = 6
TEMP_BYTES = SENSORS * 2

# Raw value to degrees C is raw / 32, with no offset. Checked against the phone app on a
# MEATER 2 Plus: an ice and snow slush (app: 0.0 C) reads raw 0-3, and a glass at about
# 33 C matched the app to 0.1 C. (The original MEATER formula adds 8; that is wrong here.)
RAW_DIVISOR = 32.0


def raw_to_c(v: int) -> float:
    return round(v / RAW_DIVISOR, 2)


class Reading(BaseModel):
    """One temperature notification, as published to MQTT.

    s0 is the sensor at the tip end, s1-s4 are further up the probe and
    s5 is ambient (handle end).
    """

    model_config = ConfigDict(frozen=True)

    s0_c: float
    s1_c: float
    s2_c: float
    s3_c: float
    s4_c: float
    s5_c: float
    raw_hex: str
    battery_raw: int | None = None
    ts: int

    @classmethod
    def from_bytes(cls, data: bytes, *, battery_raw: int | None, ts: int) -> Self:
        """Decode the temperature characteristic: six little-endian uint16 sensor values."""
        if len(data) < TEMP_BYTES:
            msg = f"temperature payload too short: {len(data)} bytes, expected {TEMP_BYTES}"
            raise ValueError(msg)
        s = [raw_to_c(int.from_bytes(data[i : i + 2], "little")) for i in range(0, TEMP_BYTES, 2)]
        return cls(
            s0_c=s[0],
            s1_c=s[1],
            s2_c=s[2],
            s3_c=s[3],
            s4_c=s[4],
            s5_c=s[5],
            raw_hex=data.hex(),
            battery_raw=battery_raw,
            ts=ts,
        )

    @property
    def internal(self) -> tuple[float, ...]:
        return (self.s0_c, self.s1_c, self.s2_c, self.s3_c, self.s4_c)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def tip_c(self) -> float:
        return self.s0_c

    @computed_field  # type: ignore[prop-decorator]
    @property
    def ambient_c(self) -> float:
        return self.s5_c

    @computed_field  # type: ignore[prop-decorator]
    @property
    def internal_min_c(self) -> float:
        return min(self.internal)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def internal_max_c(self) -> float:
        return max(self.internal)


def decode_battery(data: bytes) -> int:
    """First two bytes as a big-endian number, e.g. 09 b6 -> 2486.

    Working hypothesis, not confirmed: millivolts of the probe battery. Seen on one probe:
    0x09e3 (2531) for hours, then 0x09b6 (2486) shortly before the app warned about low
    battery. The remaining three bytes (09 05 02) are constant and not understood.
    """
    if len(data) < 2:
        msg = f"battery payload too short: {len(data)} bytes"
        raise ValueError(msg)
    return int.from_bytes(data[:2], "big")
