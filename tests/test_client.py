"""Tests for the async client with a fake serial transport."""

import asyncio

import pytest

from custom_components.autoterm.client import (
    AutotermClient,
    AutotermConnectionError,
    AutotermProtocolError,
    AutotermTimeoutError,
)
from custom_components.autoterm.protocol import (
    Command,
    FrameType,
    Settings,
    build_frame,
)


class FakeHeater:
    """Answers requests like a heater would."""

    def __init__(self) -> None:
        self.reader: asyncio.StreamReader | None = None
        self.written: list[bytes] = []
        self.responses: dict[int, bytes | None] = {}
        self.echo = False
        self.noise = b""
        self.opened = 0
        self.closed = False
        self.fail_open = False

    async def open(self):
        if self.fail_open:
            raise OSError("no such device")
        self.opened += 1
        self.reader = asyncio.StreamReader()
        return self.reader, FakeWriter(self)

    def handle(self, data: bytes) -> None:
        self.written.append(data)
        if self.echo:  # half-duplex wiring: we read our own request
            self.reader.feed_data(data)
        payload = self.responses.get(data[4])
        if payload is not None:
            frame = build_frame(data[4], payload, FrameType.RESPONSE)
            self.reader.feed_data(self.noise + frame)


class FakeWriter:
    def __init__(self, heater: FakeHeater) -> None:
        self._heater = heater

    def write(self, data: bytes) -> None:
        self._heater.handle(data)

    async def drain(self) -> None:
        return None

    def close(self) -> None:
        self._heater.closed = True

    async def wait_closed(self) -> None:
        return None


@pytest.fixture
def heater() -> FakeHeater:
    return FakeHeater()


@pytest.fixture
def client(heater: FakeHeater) -> AutotermClient:
    return AutotermClient("/dev/null", timeout=0.2, open_connection=heater.open)


async def test_get_status(heater, client) -> None:
    heater.responses[Command.STATUS] = bytes([0, 1]) + bytes(17)
    status = await client.get_status()
    assert status.is_off
    assert heater.written == [bytes.fromhex("aa0300000f587c")]


async def test_skips_echo_and_noise(heater, client) -> None:
    heater.echo = True
    heater.noise = b"\x00\xaa\x13"
    heater.responses[Command.VERSION] = bytes([1, 0, 2, 3, 4])
    version = await client.get_version()
    assert version.firmware == "1.0.2.3"


async def test_set_settings(heater, client) -> None:
    heater.responses[Command.SETTINGS] = bytes.fromhex("003c03120104")
    settings = Settings(60, 3, 18, 1, 5)
    result = await client.set_settings(settings)
    assert result == settings
    assert heater.written[0][5:11] == settings.to_payload()


async def test_timeout(heater, client) -> None:
    with pytest.raises(AutotermTimeoutError):
        await client.get_status()
    # A timeout keeps the port open.
    assert client.connected


async def test_short_payload(heater, client) -> None:
    heater.responses[Command.STATUS] = b"\x00"
    with pytest.raises(AutotermProtocolError):
        await client.get_status()


async def test_reconnect_after_eof(heater, client) -> None:
    heater.responses[Command.STATUS] = bytes(19)
    await client.get_status()
    heater.reader.feed_eof()
    heater.responses.pop(Command.STATUS)
    with pytest.raises(AutotermConnectionError):
        await client.get_status()
    assert not client.connected
    heater.responses[Command.STATUS] = bytes(19)
    await client.get_status()
    assert heater.opened == 2


async def test_open_failure(heater, client) -> None:
    heater.fail_open = True
    with pytest.raises(AutotermConnectionError):
        await client.get_status()


async def test_requests_are_serialised(heater, client) -> None:
    heater.responses[Command.STATUS] = bytes(19)
    heater.responses[Command.SETTINGS] = bytes.fromhex("ffff02140004")
    status, settings = await asyncio.gather(client.get_status(), client.get_settings())
    assert status.code == (0, 0)
    assert settings.target_temperature == 20


async def test_close(heater, client) -> None:
    heater.responses[Command.STATUS] = bytes(19)
    await client.get_status()
    await client.close()
    assert heater.closed
    assert not client.connected
