"""MQTT publishing helper."""

from __future__ import annotations

import json
import time

import paho.mqtt.client as mqtt

from .config import Settings
from .protocol import Temperatures


class Publisher:
    """Publishes readings and an online flag (with a last-will of 0) under one topic."""

    def __init__(self, settings: Settings) -> None:
        self.topic = settings.mqtt_topic
        self._client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        if settings.mqtt_user:
            self._client.username_pw_set(settings.mqtt_user, settings.mqtt_pass)
        self._client.will_set(f"{self.topic}/online", "0", retain=True)
        self._client.connect_async(settings.mqtt_host, settings.mqtt_port, keepalive=30)
        self._client.loop_start()

    def reading(self, temps: Temperatures, battery_raw: int | None) -> dict[str, object]:
        payload: dict[str, object] = {
            **temps.to_payload(),
            "battery_raw": battery_raw,
            "ts": int(time.time()),
        }
        self._client.publish(self.topic, json.dumps(payload), retain=True)
        self.online(True)
        return payload

    def online(self, up: bool) -> None:
        self._client.publish(f"{self.topic}/online", "1" if up else "0", retain=True)

    def close(self) -> None:
        self._client.loop_stop()
