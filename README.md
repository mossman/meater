# meater-bridge

NOTE: 100% vibe-coded project.

Read a **MEATER 2 Plus** over Bluetooth and publish the temperatures to MQTT. Optionally run
as a **GATT proxy** that imitates the MEATER block, so the phone app keeps working at the same
time (the real block accepts only one BLE connection).

Unaffiliated with MEATER / Apption Labs. It talks only to your own device over BLE, uses no cloud
access, and by default does not forward anything the app writes.

## Gotchas
* If meater app in phone is monitoring when this service starts, it can't get connection. Close the app first.

## Status

Works for me: one MEATER 2 Plus, one Raspberry Pi 4 (BlueZ 5.x), one iPhone. About a day of
running at the time of writing. Known gaps:

- The temperature conversion is `raw / 32`, checked against the app at 0 C (ice and snow slush) and
  about 33 C. Two points only, so accuracy elsewhere (for example at 70 C) is unconfirmed.
- The battery characteristic is published as `battery_raw`: its first two bytes as a big-endian number
  (2531, later 2486). Probably millivolts, but unconfirmed, and the other three bytes are not understood.
- The proxy needs Linux with BlueZ and the `CAP_NET_RAW` capability. It will not run on an ESP32.
- Only tested with the iPhone app. Android is untested.

## Install

```sh
uv sync                  # bridge only
uv sync --extra proxy    # plus the GATT proxy (Linux, installs bless)
cp contrib/meater.env.example ~/meater.env && chmod 600 ~/meater.env
```

## Use

```sh
meater-bridge scan       # find the MEATER+ address, put it in MEATER_ADDR
meater-bridge discover   # dump GATT services and values
meater-bridge sample     # print decoded readings
meater-bridge bridge     # publish to MQTT (phone app must be closed)
meater-proxy             # bridge + imitate the block for the phone app (Linux)
```

Configuration is by environment variables or a `.env` file, validated with pydantic-settings (see
`contrib/meater.env.example`): `MQTT_HOST`, `MQTT_PORT`, `MQTT_USER`, `MQTT_PASS`, `MQTT_TOPIC`,
`MEATER_ADDR`, and optionally `HCI_DEV` (adapter index, default 0) and `MEATER_MFR`.

MQTT payload on `MQTT_TOPIC` (retained), plus `MQTT_TOPIC/online` (`1`/`0`, last will `0`):

```json
{"s0_c": 33.66, "s1_c": 33.75, "s2_c": 33.91, "s3_c": 33.8, "s4_c": 33.7, "s5_c": 28.6,
 "raw_hex": "...", "battery_raw": 11, "ts": 1766140000,
 "tip_c": 33.66, "ambient_c": 28.6, "internal_min_c": 33.66, "internal_max_c": 33.91}
```

## Protocol notes

Service `c9e2746c-59f1-4e54-a0dd-e1e54555cf8b`:

| Characteristic | Notes |
| --- | --- |
| `7edda774-045e-4bbf-909b-45d1991a2876` | temperature, notify. 12 bytes: six little-endian uint16, degrees C = v/32. s0 is the sensor at the tip end, s1-s4 are further up the probe, s5 is ambient. Checked at 0 C and about 33 C against the app. |
| `2adb4877-68d8-4884-bd3c-d83853bf27b8` | battery, notify. 5 bytes, e.g. `09b6090502`: first two big-endian (probably mV), the rest constant. Changes only every few hours. Not the original MEATER's 2-byte percentage. |
| others | `22db81c4`, `bb9b2404`, `370aabe7`, `e03c6ccc`, `575d3bf1`, `caf28e64`, `b3e02c20`, `1cbff55e`, `00002a05` (indicate, subscribing fails with ATT 0x80, so it is polled). The iPhone app only read characteristics and wrote `00` to `575d3bf1` once. |

Advertisement: name `MEATER+`, services `180a` and the 128-bit service above, manufacturer data
company id `0x037b`.

## Proxy notes

- BlueZ's advertising API cannot fit name, 128-bit UUID and manufacturer data into 31 bytes, so
  advertising is done with LE controller commands over a raw HCI socket (`hci.py`, stdlib only; the
  same thing `hcitool cmd` does) and re-enabled every 3 s. The socket needs `CAP_NET_RAW`, which the
  systemd unit grants as an ambient capability, so no sudo is involved.
- **iPhone shows "Pair with MEATER+" repeatedly.** BlueZ's `battery` plugin reads the iPhone's Battery
  Service, gets `Insufficient Authentication` and sends an SMP Security Request. Run
  `bluetoothd --noplugin=battery` (see `contrib/noplugin-battery.conf`).
- The real device stops advertising while any central is connected, and GATT operations on its link take
  about 2 s each, so connecting takes up to a minute. The proxy exits and lets systemd restart it when
  the link drops or no temperature arrives for 90 s.

## Development

```sh
uv run ruff check . && uv run ruff format --check .
uv run ty check
uv run pytest
```

systemd units are in `contrib/`.
