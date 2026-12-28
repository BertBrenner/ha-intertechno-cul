"""Single-owner asynchronous raw TCP connection to a CUL."""
import asyncio
from collections.abc import Callable
import logging
import socket

from .protocol import Address, Frame, parse_frame

_LOGGER = logging.getLogger(__name__)


async def identify(reader, writer) -> str:
    """Query firmware, tolerating unsolicited RF telegrams during the query."""
    writer.write(b"V\n")
    await asyncio.wait_for(writer.drain(), 5)
    async with asyncio.timeout(5):
        while line := await reader.readline():
            value = line.decode("ascii", errors="replace").strip()
            if value.startswith("V "):
                return value
    raise ConnectionError("CUL closed the connection")


async def probe(host: str, port: int) -> str:
    reader, writer = await asyncio.wait_for(asyncio.open_connection(host, port), 5)
    try:
        return await identify(reader, writer)
    finally:
        writer.close()
        try:
            await asyncio.wait_for(writer.wait_closed(), 2)
        except (OSError, TimeoutError):
            pass


class CulClient:
    """Own one TCP stream; reconnect without automatically replaying commands."""

    def __init__(self, host: str, port: int,
                 on_frame: Callable[[Frame], None], on_status: Callable[[], None]):
        self.host, self.port = host, port
        self.on_frame, self.on_status = on_frame, on_status
        self.firmware: str | None = None
        self.connected = False
        self._writer: asyncio.StreamWriter | None = None
        self._task: asyncio.Task | None = None
        self._lock = asyncio.Lock()

    async def _connect(self):
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(self.host, self.port), 5)
        self._writer = writer
        try:
            sock = writer.get_extra_info("socket")
            if sock is not None:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
            self.firmware = await identify(reader, writer)
            writer.write(b"X21\n")
            await asyncio.wait_for(writer.drain(), 5)
            self.connected = True
            self.on_status()
            return reader
        except BaseException:
            await self._disconnect()
            raise

    async def _disconnect(self):
        writer, self._writer = self._writer, None
        self.connected = False
        self.on_status()
        if writer is not None:
            writer.close()
            try:
                await asyncio.wait_for(writer.wait_closed(), 2)
            except (OSError, TimeoutError):
                pass

    async def start(self):
        if self._task is not None:
            return
        reader = await self._connect()
        self._task = asyncio.create_task(self._run(reader), name="intertechno_cul")

    async def _run(self, reader):
        delay = 1
        try:
            while True:
                try:
                    if reader is None:
                        reader = await self._connect()
                    delay = 1
                    while line := await reader.readline():
                        frame = parse_frame(line.decode("ascii", errors="replace").strip())
                        if frame is not None:
                            self.on_frame(frame)
                    raise ConnectionError("CUL disconnected")
                except (OSError, TimeoutError, ValueError) as err:
                    _LOGGER.debug("CUL connection interrupted: %s", err)
                    await self._disconnect()
                    reader = None
                    await asyncio.sleep(delay)
                    delay = min(delay * 2, 60)
        finally:
            await self._disconnect()

    async def send(self, address: Address, on: bool):
        async with self._lock:
            writer = self._writer
            if not self.connected or writer is None or writer.is_closing():
                raise ConnectionError("CUL is not connected")
            try:
                writer.write((address.command(on) + "\n").encode("ascii"))
                await asyncio.wait_for(writer.drain(), 5)
            except (OSError, TimeoutError):
                writer.close()
                raise

    async def stop(self):
        if self._task is not None:
            task, self._task = self._task, None
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        elif self._writer is not None:
            await self._disconnect()
