"""Tests for the pure protocol module."""

import pytest

from custom_components.autoterm.protocol import (
    Command,
    FrameDecoder,
    FrameType,
    ProtocolError,
    Settings,
    TemperatureSource,
    WorkMode,
    build_frame,
    crc16,
    decode_settings,
    decode_status,
    decode_temperature,
    decode_version,
    encode_temperature,
    fan_only_payload,
    parse_frame,
)

# Reference frames generated with the checksum/send() code of the original
# JavaScript connector (src/modules/Autoterm_Air_2D.js).
JS_REFERENCE = {
    "status": ("0f", "", "aa0300000f587c"),
    "version": ("06", "", "aa030000065ebc"),
    "settings": ("02", "", "aa030000029dbd"),
    "settings_write": ("02", "ffff02140004", "aa03060002ffff02140004359d"),
    "fan_only": ("23", "000004ff", "aa03040023000004ffc50e"),
    "temp_neg": ("11", "fb", "aa03010011fb3e10"),
    "temp_21": ("11", "15", "aa03010011157290"),
}


def response(command: int, payload: bytes) -> bytes:
    return build_frame(command, payload, FrameType.RESPONSE)


@pytest.mark.parametrize("name", JS_REFERENCE)
def test_build_frame_matches_js(name: str) -> None:
    command, payload, expected = JS_REFERENCE[name]
    frame = build_frame(int(command, 16), bytes.fromhex(payload))
    assert frame.hex() == expected


def test_crc16_modbus_reference() -> None:
    # CRC-16/MODBUS check value for "123456789" is 0x4B37.
    assert crc16(b"123456789") == bytes.fromhex("4b37")


def test_parse_frame_roundtrip() -> None:
    frame = parse_frame(response(Command.STATUS, b"\x01\x02"))
    assert frame.frame_type == FrameType.RESPONSE
    assert frame.command == Command.STATUS
    assert frame.payload == b"\x01\x02"


@pytest.mark.parametrize(
    "data",
    [
        b"",
        bytes.fromhex("aa0300000f58"),  # too short
        bytes.fromhex("bb0300000f587c"),  # bad start byte
        bytes.fromhex("aa0300000f587d"),  # bad checksum
        bytes.fromhex("aa0301000f587c"),  # length mismatch
    ],
)
def test_parse_frame_invalid(data: bytes) -> None:
    with pytest.raises(ProtocolError):
        parse_frame(data)


def test_decoder_splits_and_resyncs() -> None:
    first = response(Command.STATUS, b"\x00\x01")
    second = response(Command.SETTINGS, b"\xff\xff\x02\x14\x00\x04")
    corrupted = bytearray(response(Command.VERSION, b"\x01\x02\x03\x04\x05"))
    corrupted[-1] ^= 0xFF
    stream = b"\x00\x13" + first + bytes(corrupted) + second

    decoder = FrameDecoder()
    frames = []
    for i in range(0, len(stream), 3):  # deliver in small chunks
        frames.extend(decoder.feed(stream[i : i + 3]))

    assert [f.command for f in frames] == [Command.STATUS, Command.SETTINGS]
    assert frames[1].payload == b"\xff\xff\x02\x14\x00\x04"


def test_decode_status() -> None:
    payload = bytes(
        [3, 0, 0, 0xFE, 0x10, 0, 128, 0, 115, 0, 0, 40, 39, 0, 150, 0, 0, 0, 0]
    )
    status = decode_status(payload)
    assert status.code == (3, 0)
    assert status.code_str == "3.0"
    assert status.key == "heating"
    assert not status.is_off
    assert not status.is_fan_only
    assert status.intake_temperature == -2
    assert status.external_temperature == round(75 + 16 * -0.655, 1)
    assert status.voltage == 12.8
    assert status.heat_exchanger_temperature == 100
    assert status.fan_rpm_target == 2400
    assert status.fan_rpm_actual == 2340
    assert status.fuel_pump_frequency == 1.5


@pytest.mark.parametrize(
    ("code", "is_off", "is_fan_only", "key"),
    [
        ((0, 1), True, False, "standby"),
        ((4, 0), True, False, "shutting_down"),
        ((3, 35), False, True, "fan_only"),
        ((9, 9), False, False, None),
    ],
)
def test_status_flags(code, is_off, is_fan_only, key) -> None:
    status = decode_status(bytes(code) + bytes(13))
    assert status.is_off is is_off
    assert status.is_fan_only is is_fan_only
    assert status.key == key


def test_decode_status_too_short() -> None:
    with pytest.raises(ProtocolError):
        decode_status(bytes(10))


def test_settings_roundtrip() -> None:
    settings = decode_settings(bytes.fromhex("ffff02140004"))
    assert settings == Settings(
        timer_minutes=None,
        temperature_source=TemperatureSource.PANEL,
        target_temperature=20,
        mode=WorkMode.HOLD_TEMPERATURE,
        level=5,
    )
    assert settings.to_payload() == bytes.fromhex("ffff02140004")


def test_settings_timer() -> None:
    settings = decode_settings(bytes.fromhex("005a01160209"))
    assert settings.timer_minutes == 90
    assert settings.mode == WorkMode.POWER_LEVEL
    assert settings.level == 10
    assert settings.to_payload() == bytes.fromhex("005a01160209")


@pytest.mark.parametrize(
    "kwargs",
    [
        {"timer_minutes": 721},
        {"target_temperature": 31},
        {"level": 0},
        {"level": 11},
    ],
)
def test_settings_validation(kwargs) -> None:
    base = {
        "timer_minutes": None,
        "temperature_source": 2,
        "target_temperature": 20,
        "mode": 0,
        "level": 5,
    }
    with pytest.raises(ValueError):
        Settings(**(base | kwargs)).to_payload()


def test_decode_version() -> None:
    version = decode_version(bytes([1, 2, 3, 4, 7]))
    assert version.firmware == "1.2.3.4"
    assert version.blackbox == 7


def test_temperature_encoding() -> None:
    assert encode_temperature(21.4) == b"\x15"
    assert encode_temperature(-5) == b"\xfb"
    assert encode_temperature(150) == bytes([99])
    assert decode_temperature(b"\xfb") == -5


def test_fan_only_payload() -> None:
    assert fan_only_payload(5) == bytes.fromhex("000004ff")
    with pytest.raises(ValueError):
        fan_only_payload(0)
