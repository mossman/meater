import json

import pytest
from pydantic import ValidationError

from meater_bridge.advertising import ADV_PARAMS, _padded, adv_data, scan_response
from meater_bridge.config import Settings
from meater_bridge.hci import opcode
from meater_bridge.protocol import Reading, decode_battery, raw_to_c


def _pack(*values: int) -> bytes:
    return b"".join(v.to_bytes(2, "little") for v in values)


RAW = _pack(1056, 1064, 1072, 1056, 1064, 896)


def test_raw_to_c() -> None:
    assert raw_to_c(1056) == pytest.approx(33.0)
    assert raw_to_c(0) == 0.0


def test_reading_from_bytes() -> None:
    r = Reading.from_bytes(RAW, battery_raw=11, ts=100)
    assert (r.tip_c, r.internal_min_c, r.internal_max_c, r.ambient_c) == (33.0, 33.0, 33.5, 28.0)
    assert r.s2_c == 33.5
    assert r.raw_hex == RAW.hex()


def test_reading_json_payload_is_flat() -> None:
    payload = json.loads(Reading.from_bytes(RAW, battery_raw=None, ts=100).model_dump_json())
    assert payload["tip_c"] == 33.0
    assert payload["ambient_c"] == 28.0
    assert payload["internal_min_c"] == 33.0
    assert payload["internal_max_c"] == 33.5
    assert payload["battery_raw"] is None
    assert {f"s{i}_c" for i in range(6)} <= payload.keys()


def test_reading_is_immutable() -> None:
    r = Reading.from_bytes(RAW, battery_raw=None, ts=1)
    with pytest.raises(ValidationError):
        r.ts = 2  # ty: ignore[invalid-assignment]


def test_reading_too_short() -> None:
    with pytest.raises(ValueError, match="too short"):
        Reading.from_bytes(b"\x00\x01", battery_raw=None, ts=0)


def test_decode_battery() -> None:
    assert decode_battery(bytes.fromhex("09b6090502")) == 2486
    with pytest.raises(ValueError, match="too short"):
        decode_battery(b"\x09")


def test_settings_defaults() -> None:
    s = Settings(_env_file=None)
    assert (s.mqtt_topic, s.mqtt_port, s.meater_addr, s.hci_dev) == ("meater/probe", 1883, None, 0)


def test_settings_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MQTT_HOST", "h")
    monkeypatch.setenv("MQTT_PORT", "1884")
    monkeypatch.setenv("MQTT_USER", "u")
    monkeypatch.setenv("MQTT_PASS", "secret")
    monkeypatch.setenv("MEATER_ADDR", "aa:bb:cc:dd:ee:ff")
    s = Settings(_env_file=None)
    assert (s.mqtt_host, s.mqtt_port, s.mqtt_user) == ("h", 1884, "u")
    assert s.mqtt_pass is not None
    assert s.mqtt_pass.get_secret_value() == "secret"
    assert "secret" not in repr(s)


def test_settings_empty_values_are_none(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MQTT_USER", "")
    monkeypatch.setenv("MEATER_ADDR", "")
    s = Settings(_env_file=None)
    assert s.mqtt_user is None
    assert s.meater_addr is None


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("MEATER_ADDR", "not-an-address"),
        ("MQTT_PORT", "0"),
        ("MEATER_MFR", "zz"),
        ("MEATER_MFR", "00" * 19),
    ],
)
def test_settings_rejects_bad_values(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    monkeypatch.setenv(name, value)
    with pytest.raises(ValueError, match=r"(?s).+"):
        Settings(_env_file=None)


def test_hci_opcode() -> None:
    assert opcode(0x08, 0x000A) == 0x200A  # LE Set Advertising Enable


def test_advertising_payloads_fit_and_match_the_proven_bytes() -> None:
    settings = Settings(_env_file=None)
    assert len(ADV_PARAMS) == 15
    assert len(_padded(adv_data())) == 32
    assert adv_data().hex() == "02010603030a181107" + "8bcf5545e5e1dda0544ef1596c74e2c9"
    expected_scan = "0809" + b"MEATER+".hex() + "0cff7b03" + "705ba2ab25f3b6f013"
    assert scan_response(settings).hex() == expected_scan
    assert len(scan_response(settings)) <= 31
