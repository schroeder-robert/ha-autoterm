"""Serial protocol of Autoterm air heaters (Air 2D / Air 4D).

Pure Python without any I/O or Home Assistant dependencies, so it can be
unit tested on its own and later be moved into a separate PyPI package.

Frame layout (both directions)::

    AA | type | length | 00 | command | payload (length bytes) | CRC16 (2 bytes)

* ``type`` is 0x03 for requests from the controller and 0x04 for responses
  from the heater (0x02 is used for diagnostic frames).
* The checksum is CRC-16/MODBUS over all preceding bytes, transmitted with
  the high byte first.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum

START_BYTE = 0xAA
HEADER_LENGTH = 5
CRC_LENGTH = 2
MIN_FRAME_LENGTH = HEADER_LENGTH + CRC_LENGTH

TIMER_UNLIMITED = 0xFFFF
TIMER_MAX_MINUTES = 720

TARGET_TEMPERATURE_MIN = 0
TARGET_TEMPERATURE_MAX = 30

LEVEL_MIN = 1
LEVEL_MAX = 10

STATUS_PAYLOAD_LENGTH = 15
SETTINGS_PAYLOAD_LENGTH = 6
VERSION_PAYLOAD_LENGTH = 5


class ProtocolError(Exception):
    """Raised when a frame or payload cannot be decoded."""


class FrameType(IntEnum):
    """Frame direction / kind."""

    DIAG = 0x02
    REQUEST = 0x03
    RESPONSE = 0x04


class Command(IntEnum):
    """Known command ids."""

    HEAT = 0x01
    SETTINGS = 0x02
    OFF = 0x03
    VERSION = 0x06
    DIAG_CONTROL = 0x07
    FAN_SPEED = 0x08
    REPORT = 0x0B
    UNLOCK = 0x0D
    STATUS = 0x0F
    TEMPERATURE = 0x11
    FUEL_PUMP = 0x13
    START = 0x1C
    MISC_3 = 0x1E
    FAN_ONLY = 0x23


class TemperatureSource(IntEnum):
    """Which sensor the heater uses for temperature control."""

    UNKNOWN = 0x00
    HEATER = 0x01
    PANEL = 0x02
    EXTERNAL = 0x03
    MANUAL = 0x04


class WorkMode(IntEnum):
    """Settings byte 4, behaviour in the temperature modes.

    The power mode (constant level) is selected with temperature source
    MANUAL (4), not with this byte; value 2 has no known effect.
    """

    HOLD_TEMPERATURE = 0x00
    HEAT_AND_VENTILATION = 0x01
    POWER_LEVEL = 0x02
    THERMOSTAT = 0x03


# (major, minor) status code -> stable key (used for translations)
STATUS_KEYS: dict[tuple[int, int], str] = {
    (0, 1): "standby",
    (1, 0): "cooling_flame_sensor",
    (1, 1): "ventilation",
    (2, 0): "glow_plug_warmup",
    (2, 1): "ignition_preparation",
    (2, 2): "ignition",
    (2, 3): "ignition_2",
    (2, 4): "heating_combustion_chamber",
    (3, 0): "heating",
    (3, 35): "fan_only",
    (3, 4): "cooling_down",
    (3, 5): "temperature_monitoring",
    (4, 0): "shutting_down",
}

_FRAME_TYPES = {t.value for t in FrameType}
_OFF_CODES = {(0, 1), (4, 0)}
_FAN_ONLY_CODES = {(3, 35)}


def crc16(data: bytes) -> bytes:
    """Return the CRC-16/MODBUS of ``data``, high byte first."""
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            if crc & 0x0001:
                crc = (crc >> 1) ^ 0xA001
            else:
                crc >>= 1
    return bytes(((crc >> 8) & 0xFF, crc & 0xFF))


def build_frame(
    command: int, payload: bytes = b"", frame_type: int = FrameType.REQUEST
) -> bytes:
    """Build a complete frame including checksum."""
    if len(payload) > 0xFF:
        raise ValueError("payload too long")
    body = bytes((START_BYTE, frame_type, len(payload), 0x00, command)) + bytes(payload)
    return body + crc16(body)


@dataclass(frozen=True, slots=True)
class Frame:
    """A decoded frame."""

    frame_type: int
    command: int
    payload: bytes


def parse_frame(data: bytes) -> Frame:
    """Parse exactly one complete frame."""
    if len(data) < MIN_FRAME_LENGTH:
        raise ProtocolError(f"frame too short: {data.hex()}")
    if data[0] != START_BYTE:
        raise ProtocolError(f"invalid start byte: {data.hex()}")
    length = data[2]
    if len(data) != HEADER_LENGTH + length + CRC_LENGTH:
        raise ProtocolError(f"length mismatch: {data.hex()}")
    body, checksum = data[:-CRC_LENGTH], data[-CRC_LENGTH:]
    if crc16(body) != checksum:
        raise ProtocolError(f"checksum mismatch: {data.hex()}")
    return Frame(
        frame_type=data[1],
        command=data[4],
        payload=bytes(data[HEADER_LENGTH:-CRC_LENGTH]),
    )


class FrameDecoder:
    """Incremental decoder that splits a byte stream into frames.

    Garbage and frames with a bad checksum are skipped by resynchronising on
    the next start byte, so a single corrupted byte never blocks the stream.
    """

    def __init__(self) -> None:
        self._buffer = bytearray()

    def reset(self) -> None:
        """Drop all buffered bytes."""
        self._buffer.clear()

    def feed(self, data: bytes) -> list[Frame]:
        """Add received bytes and return all complete frames."""
        self._buffer.extend(data)
        frames: list[Frame] = []
        while True:
            start = self._buffer.find(START_BYTE)
            if start < 0:
                self._buffer.clear()
                return frames
            if start:
                del self._buffer[:start]
            if len(self._buffer) < HEADER_LENGTH:
                return frames
            if self._buffer[1] not in _FRAME_TYPES or self._buffer[3] != 0x00:
                # A stray 0xAA would otherwise make us wait for a bogus length.
                del self._buffer[:1]
                continue
            total = HEADER_LENGTH + self._buffer[2] + CRC_LENGTH
            if len(self._buffer) < total:
                return frames
            candidate = bytes(self._buffer[:total])
            try:
                frame = parse_frame(candidate)
            except ProtocolError:
                # Not a valid frame at this position: skip the start byte.
                del self._buffer[:1]
                continue
            del self._buffer[:total]
            frames.append(frame)


def _int8(value: int) -> int:
    return value - 0x100 if value & 0x80 else value


@dataclass(frozen=True, slots=True)
class Status:
    """Live status of the heater (command 0x0F)."""

    code: tuple[int, int]
    intake_temperature: int
    external_temperature: float
    voltage: float
    heat_exchanger_temperature: int
    fan_rpm_target: int
    fan_rpm_actual: int
    fuel_pump_frequency: float

    @property
    def code_str(self) -> str:
        """Status code as shown by the original control panel, e.g. ``3.0``."""
        return f"{self.code[0]}.{self.code[1]}"

    @property
    def key(self) -> str | None:
        """Stable status key or None for unknown codes."""
        return STATUS_KEYS.get(self.code)

    @property
    def is_off(self) -> bool:
        """Heater is off (standby or shutting down)."""
        return self.code in _OFF_CODES

    @property
    def is_fan_only(self) -> bool:
        """Heater runs in ventilation-only mode."""
        return self.code in _FAN_ONLY_CODES


def decode_status(payload: bytes) -> Status:
    """Decode the payload of a status response."""
    if len(payload) < STATUS_PAYLOAD_LENGTH:
        raise ProtocolError(f"status payload too short: {payload.hex()}")
    return Status(
        code=(payload[0], payload[1]),
        intake_temperature=_int8(payload[3]),
        external_temperature=round(75 + _int8(payload[4]) * -0.655, 1),
        voltage=payload[6] / 10,
        heat_exchanger_temperature=payload[8] - 15,
        fan_rpm_target=payload[11] * 60,
        fan_rpm_actual=payload[12] * 60,
        fuel_pump_frequency=payload[14] / 100,
    )


@dataclass(frozen=True, slots=True)
class Settings:
    """Heater settings (command 0x02).

    ``timer_minutes`` is None for unlimited run time, ``level`` is 1-10.
    """

    timer_minutes: int | None
    temperature_source: int
    target_temperature: int
    mode: int
    level: int

    def to_payload(self) -> bytes:
        """Encode the settings for a settings/heat request."""
        timer = self.timer_minutes or TIMER_UNLIMITED
        if timer != TIMER_UNLIMITED and not 0 < timer <= TIMER_MAX_MINUTES:
            raise ValueError(f"timer out of range: {timer}")
        if (
            not TARGET_TEMPERATURE_MIN
            <= self.target_temperature
            <= TARGET_TEMPERATURE_MAX
        ):
            raise ValueError(
                f"target temperature out of range: {self.target_temperature}"
            )
        if not LEVEL_MIN <= self.level <= LEVEL_MAX:
            raise ValueError(f"level out of range: {self.level}")
        return bytes(
            (
                (timer >> 8) & 0xFF,
                timer & 0xFF,
                self.temperature_source & 0xFF,
                self.target_temperature & 0xFF,
                self.mode & 0xFF,
                self.level - 1,
            )
        )


def decode_settings(payload: bytes) -> Settings:
    """Decode the payload of a settings response."""
    if len(payload) < SETTINGS_PAYLOAD_LENGTH:
        raise ProtocolError(f"settings payload too short: {payload.hex()}")
    timer = (payload[0] << 8) | payload[1]
    return Settings(
        timer_minutes=None if timer in (0, TIMER_UNLIMITED) else timer,
        temperature_source=payload[2],
        target_temperature=payload[3],
        mode=payload[4],
        level=payload[5] + 1,
    )


@dataclass(frozen=True, slots=True)
class Version:
    """Firmware information (command 0x06)."""

    firmware: str
    blackbox: int


def decode_version(payload: bytes) -> Version:
    """Decode the payload of a version response."""
    if len(payload) < VERSION_PAYLOAD_LENGTH:
        raise ProtocolError(f"version payload too short: {payload.hex()}")
    return Version(firmware=".".join(str(b) for b in payload[:4]), blackbox=payload[4])


def encode_temperature(value: float) -> bytes:
    """Encode a temperature report (command 0x11) as signed byte."""
    clamped = max(-99, min(99, round(value)))
    return bytes((clamped & 0xFF,))


def decode_temperature(payload: bytes) -> int:
    """Decode the echo of a temperature report."""
    if not payload:
        raise ProtocolError("temperature payload empty")
    return _int8(payload[0])


def fan_only_payload(level: int) -> bytes:
    """Payload to start ventilation-only mode at ``level`` (1-10)."""
    if not LEVEL_MIN <= level <= LEVEL_MAX:
        raise ValueError(f"level out of range: {level}")
    return bytes((0x00, 0x00, level - 1, 0xFF))
