# Autoterm for Home Assistant

Local control of **Autoterm air heaters** (Air 2D, formerly Planar) over their
serial interface. The heater shows up as a thermostat in Home Assistant, no
cloud and no MQTT broker needed.

> Status: early release. Tested with an Autoterm Air 2D. The Air 4D uses the
> same protocol as far as known; reports are welcome.

## Features

- **Climate entity**: off / heat / fan only, target temperature (0–30 °C),
  work mode as preset and the power level (*auto*, 1–10) as fan mode, see
  [work modes](#work-modes).
- **Sensors**: status, status code, intake, external sensor and heat
  exchanger temperature, supply voltage, fan speed (actual / target), fuel
  pump frequency.
- **Selects**: temperature source of the heater, run time (unlimited or
  30 min – 12 h).
- **Room temperature from Home Assistant**: pick any temperature sensor in the
  options. Its value is sent to the heater as *control panel* temperature, so
  the heater can regulate on a sensor in your living area. Set the
  temperature source to *Control panel* to use it.
- Automatic reconnect when the USB adapter disappears; entities become
  unavailable instead of showing stale values.

## Work modes

As described in the manual of the Autoterm Comfort Control panel:

| Preset | What the heater does | Power level |
| --- | --- | --- |
| **Temperature** | Holds the target temperature by reducing the heating power, combustion keeps running. | automatic |
| **Heat + ventilation** | Heats until 1 °C above the target, then stops combustion and only ventilates until the temperature is 5 °C below the target, then heats again. | automatic |
| **Thermostat** | Heats until the target temperature is reached, then stops combustion and ventilation; starts again after the temperature has dropped by a few degrees. | automatic |
| **Power** | Runs constantly at the chosen power level, no temperature control. | 1–10 |

In the protocol the power mode is temperature source 4 ("no automatic
temperature control"); the other modes regulate on the sensor chosen in
*Temperature source* (heater, control panel = Home Assistant sensor, external).
Choosing a level 1–10 switches to the power mode, choosing *auto* switches back
to the temperature mode on the last used sensor. In fan only the level sets the
fan speed.

## Hardware

You need a USB-UART adapter (3.3 V/5 V TTL) on the heater's serial line
(9600 baud, 8N1). The integration acts as the controller and polls the heater
every 2 seconds.

## Installation

### Marketplace

1. Settings → Marketplace → Add from link → `https://github.com/schroeder-robert/ha-autoterm` → Add.
2. Install **Autoterm** and restart Home Assistant.

### Manual

Copy `custom_components/autoterm` into your `config/custom_components`
folder and restart Home Assistant.

### Home Assistant Container

Use the `/dev/serial/by-path/...` links: they depend only on the physical USB
port and stay stable even if your adapters have no unique serial number
(then `/dev/serial/by-id` is ambiguous and `/dev/ttyUSB*` numbers change).

The by-path names contain colons, which Docker's `devices:` syntax cannot
parse. Two options:

**A) Bind-mount `/dev` (also survives re-plugging an adapter)**

```yaml
services:
  homeassistant:
    volumes:
      - /dev:/dev
    device_cgroup_rules:
      - "c 188:* rmw"  # ttyUSB* (FTDI, CH340, PL2303, CP210x)
      - "c 166:* rmw"  # ttyACM* (Arduino, CDC devices)
```

**B) Short names via a udev rule on the host, matched by USB port**

```
# /etc/udev/rules.d/99-serial-ports.rules
SUBSYSTEM=="tty", ENV{ID_PATH}=="platform-xhci-hcd.1-usb-0:1.1.2:1.0", SYMLINK+="ttyHEATER"
```

```yaml
services:
  homeassistant:
    devices:
      - /dev/ttyHEATER
```

`ENV{ID_PATH}` is the by-path name without the `-portN` suffix
(`udevadm info /dev/ttyUSB0 | grep ID_PATH=`). Docker resolves `devices:` only
when the container starts, so restart it after re-plugging the adapter.

## Setup

*Settings → Devices & services → Add integration → Autoterm*, then select the
serial port (by-path entries are listed first and labelled with their USB
port, e.g. *USB port 1.1.3*). The integration reads the firmware version to verify the
connection before the entry is created.

## Development

The protocol (`protocol.py`) and the serial client (`client.py`) have no
Home Assistant dependency and are covered by unit tests:

```bash
pip install pytest pytest-asyncio
pytest
```
