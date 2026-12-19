"""Runtime settings, read from environment variables (and optionally a .env file)."""

from __future__ import annotations

from typing import Any

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

MAX_MFR_BYTES = 18  # what fits in the scan response next to the name


class Settings(BaseSettings):
    model_config = SettingsConfigDict(frozen=True, extra="ignore")

    mqtt_host: str = "localhost"
    mqtt_port: int = Field(1883, ge=1, le=65535)
    mqtt_user: str | None = None
    mqtt_pass: SecretStr | None = None
    mqtt_topic: str = "meater/probe"
    # BLE address of the MEATER+ (find it with `meater-bridge scan`).
    meater_addr: str | None = Field(None, pattern=r"(?i)^([0-9a-f]{2}:){5}[0-9a-f]{2}$")
    # Manufacturer data (after company id 0x037b) copied into the proxy's advertisement.
    meater_mfr: str = "705ba2ab25f3b6f013"
    # Index of the Bluetooth adapter: 0 is hci0.
    hci_dev: int = Field(0, ge=0)

    @field_validator("mqtt_user", "mqtt_pass", "meater_addr", mode="before")
    @classmethod
    def _empty_is_none(cls, v: Any) -> Any:
        return None if v == "" else v

    @field_validator("meater_mfr")
    @classmethod
    def _hex_that_fits(cls, v: str) -> str:
        if len(bytes.fromhex(v)) > MAX_MFR_BYTES:
            msg = f"manufacturer data longer than {MAX_MFR_BYTES} bytes"
            raise ValueError(msg)
        return v
