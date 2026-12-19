import pytest

from meater_bridge.config import Settings
from meater_bridge.protocol import decode_battery, decode_temp, raw_to_c


def _pack(*values: int) -> bytes:
    return b"".join(v.to_bytes(2, "little") for v in values)


def test_raw_to_c() -> None:
    assert raw_to_c(1056) == pytest.approx(33.25)


def test_decode_12_bytes() -> None:
    t = decode_temp(_pack(1056, 1064, 1072, 1060, 1058, 888))
    assert t.tip_c == 33.25
    assert t.internal_min_c == 33.25
    assert t.internal_max_c == 33.75
    assert t.ambient_c == 28.0
    assert t.to_payload()["s2_c"] == 33.75
    assert t.raw_hex == _pack(1056, 1064, 1072, 1060, 1058, 888).hex()


def test_decode_legacy_6_bytes() -> None:
    t = decode_temp(_pack(1056, 60, 40))
    assert t.tip_c == 33.25
    assert t.ambient_c >= t.tip_c


def test_decode_too_short() -> None:
    with pytest.raises(ValueError, match="too short"):
        decode_temp(b"\x00\x01")


def test_decode_battery() -> None:
    assert decode_battery(bytes.fromhex("0b05090000")) == 0x0B


def test_settings_defaults_and_env() -> None:
    assert Settings.from_env({}).mqtt_topic == "meater/probe"
    s = Settings.from_env({"MQTT_HOST": "h", "MQTT_PORT": "1884", "MQTT_USER": "u"})
    assert (s.mqtt_host, s.mqtt_port, s.mqtt_user, s.mqtt_pass) == ("h", 1884, "u", None)
