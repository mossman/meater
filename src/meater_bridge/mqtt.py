"""MQTT publishing helper."""

from __future__ import annotations

from typing import TYPE_CHECKING

import paho.mqtt.client as mqtt

if TYPE_CHECKING:
    from .config import Settings
    from .protocol import Reading


class Publisher:
    """Publishes readings and an online flag (with a last-will of 0) under one topic."""

    def __init__(self, settings: Settings) -> None:
        self.topic = settings.mqtt_topic
        self._client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        if settings.mqtt_user:
            password = settings.mqtt_pass.get_secret_value() if settings.mqtt_pass else None
            self._client.username_pw_set(settings.mqtt_user, password)
        self._client.will_set(f"{self.topic}/online", "0", retain=True)
        self._client.connect_async(settings.mqtt_host, settings.mqtt_port, keepalive=30)
        self._client.loop_start()

    def reading(self, reading: Reading) -> None:
        self._client.publish(self.topic, reading.model_dump_json(), retain=True)
        self.online(True)

    def online(self, up: bool) -> None:
        self._client.publish(f"{self.topic}/online", "1" if up else "0", retain=True)

    def close(self) -> None:
        self._client.loop_stop()
