"""Async serial client for Autoterm air heaters."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
import contextlib
import logging

from .protocol import (
    Command,
    FrameDecoder,
    FrameType,
    ProtocolError,
    Settings,
    Status,
    Version,
    build_frame,
    decode_settings,
    decode_status,
    decode_temperature,
    decode_version,
    encode_temperature,
    fan_only_payload,
)

_LOGGER = logging.getLogger(__name__)

BAUDRATE = 9600
DEFAULT_TIMEOUT = 2.0
READ_CHUNK = 64

type OpenConnection = Callable[
    [], Awaitable[tuple[asyncio.StreamReader, asyncio.StreamWriter]]
]


class AutotermError(Exception):
    """Base error of the client."""


class AutotermConnectionError(AutotermError):
    """Serial port could not be opened or was lost."""


class AutotermTimeoutError(AutotermError):
    """The heater did not answer in time."""


class AutotermProtocolError(AutotermError):
    """The heater sent an answer that could not be decoded."""


class AutotermClient:
    """Request/response client.

    All requests are serialised with a lock, so concurrent callers (polling
    and user commands) can never mix up their responses. The serial port is
    opened lazily and reopened automatically after an I/O error.
    """

    def __init__(
        self,
        port: str,
        *,
        timeout: float = DEFAULT_TIMEOUT,
        open_connection: OpenConnection | None = None,
    ) -> None:
        self.port = port
        self._timeout = timeout
        self._open_connection = open_connection or self._open_serial
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._decoder = FrameDecoder()
        self._lock = asyncio.Lock()

    async def _open_serial(
        self,
    ) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
        # Imported lazily so the module can be used without the dependency
        # (e.g. in unit tests with a fake transport).
        import serial_asyncio_fast  # noqa: PLC0415

        return await serial_asyncio_fast.open_serial_connection(
            url=self.port, baudrate=BAUDRATE
        )

    @property
    def connected(self) -> bool:
        """Return True if the port is open."""
        return self._writer is not None

    async def close(self) -> None:
        """Close the serial port."""
        async with self._lock:
            await self._close()

    async def _close(self) -> None:
        writer, self._writer, self._reader = self._writer, None, None
        self._decoder.reset()
        if writer is None:
            return
        writer.close()
        with contextlib.suppress(OSError):
            await writer.wait_closed()

    async def _ensure_connected(self) -> None:
        if self._writer is not None:
            return
        try:
            async with asyncio.timeout(self._timeout):
                self._reader, self._writer = await self._open_connection()
        except (OSError, TimeoutError) as err:
            raise AutotermConnectionError(f"cannot open {self.port}: {err}") from err
        self._decoder.reset()
        _LOGGER.debug("Opened %s", self.port)

    async def request(self, command: Command, payload: bytes = b"") -> bytes:
        """Send a request and return the payload of the matching response."""
        async with self._lock:
            await self._ensure_connected()
            assert self._reader is not None and self._writer is not None
            frame = build_frame(command, payload)
            # Frames left over from an earlier, timed out request are stale.
            self._decoder.reset()
            try:
                self._writer.write(frame)
                await self._writer.drain()
                async with asyncio.timeout(self._timeout):
                    while True:
                        data = await self._reader.read(READ_CHUNK)
                        if not data:
                            raise ConnectionError("serial port closed")
                        for response in self._decoder.feed(data):
                            # Skips echoes of our own request and stale answers.
                            if (
                                response.frame_type == FrameType.RESPONSE
                                and response.command == command
                            ):
                                return response.payload
                            _LOGGER.debug("Ignoring frame %s", response)
            except TimeoutError as err:
                raise AutotermTimeoutError(f"no response to {command.name}") from err
            except (OSError, ConnectionError) as err:
                await self._close()
                raise AutotermConnectionError(
                    f"connection to {self.port} lost: {err}"
                ) from err

    async def _decode[T](
        self, decoder: Callable[[bytes], T], command: Command, payload: bytes = b""
    ) -> T:
        response = await self.request(command, payload)
        try:
            return decoder(response)
        except ProtocolError as err:
            raise AutotermProtocolError(str(err)) from err

    async def get_version(self) -> Version:
        """Read firmware information."""
        return await self._decode(decode_version, Command.VERSION)

    async def get_status(self) -> Status:
        """Read the live status."""
        return await self._decode(decode_status, Command.STATUS)

    async def get_settings(self) -> Settings:
        """Read the current settings."""
        return await self._decode(decode_settings, Command.SETTINGS)

    async def set_settings(self, settings: Settings) -> Settings:
        """Write settings; returns the settings confirmed by the heater."""
        return await self._decode(
            decode_settings, Command.SETTINGS, settings.to_payload()
        )

    async def start_heating(self, settings: Settings) -> None:
        """Start heating with the given settings."""
        await self.request(Command.HEAT, settings.to_payload())

    async def start_fan_only(self, level: int) -> None:
        """Start ventilation without combustion."""
        await self.request(Command.FAN_ONLY, fan_only_payload(level))

    async def turn_off(self, settings: Settings) -> None:
        """Stop the heater (it runs its cool-down cycle)."""
        await self.request(Command.OFF, settings.to_payload())

    async def report_temperature(self, value: float) -> int:
        """Report the room temperature as 'control panel' temperature."""
        return await self._decode(
            decode_temperature, Command.TEMPERATURE, encode_temperature(value)
        )
