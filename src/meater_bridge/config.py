"""Runtime settings, read from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    mqtt_host: str = "localhost"
    mqtt_port: int = 1883
    mqtt_user: str | None = None
    mqtt_pass: str | None = None
    mqtt_topic: str = "meater/probe"
    meater_addr: str | None = None
    # Manufacturer data (after company id 0x037b) copied into the proxy's advertisement.
    meater_mfr: str = "705ba2ab25f3b6f013"
    hci_dev: str = "hci0"

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> Settings:
        e = os.environ if env is None else env
        return cls(
            mqtt_host=e.get("MQTT_HOST", cls.mqtt_host),
            mqtt_port=int(e.get("MQTT_PORT", str(cls.mqtt_port))),
            mqtt_user=e.get("MQTT_USER") or None,
            mqtt_pass=e.get("MQTT_PASS") or None,
            mqtt_topic=e.get("MQTT_TOPIC", cls.mqtt_topic),
            meater_addr=e.get("MEATER_ADDR") or None,
            meater_mfr=e.get("MEATER_MFR", cls.meater_mfr),
            hci_dev=e.get("HCI_DEV", cls.hci_dev),
        )
