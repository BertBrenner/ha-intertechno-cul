"""Gateway state and bounded opt-in discovery."""
import asyncio
import logging
from collections import OrderedDict
from collections.abc import Callable
from .client import CulClient
from .protocol import Address, Frame

_LOGGER = logging.getLogger(__name__)


class Hub:
    def __init__(self, host: str, port: int, devices: dict[str, str],
                 *, rx_diagnostics: str = "disabled"):
        self.devices = dict(devices)
        self.discovered: OrderedDict[str, Frame] = OrderedDict()
        self.states: dict[str, bool] = {}
        self.rssi: dict[str, float] = {}
        self.listeners: set[Callable[[], None]] = set()
        self.client = CulClient(host, port, self.receive, self.notify,
                                rx_diagnostics=rx_diagnostics)
        self.received = 0
        self._send_lock = asyncio.Lock()
        self._sync_task: asyncio.Task | None = None

    def subscribe(self, callback):
        self.listeners.add(callback)
        return lambda: self.listeners.discard(callback)

    def notify(self):
        for callback in list(self.listeners):
            callback()

    def receive(self, frame: Frame):
        self.received += 1
        key = frame.address.key
        if not frame.group:
            if key not in self.devices:
                self.discovered[key] = frame
                self.discovered.move_to_end(key)
                if len(self.discovered) > 250:
                    self.discovered.popitem(last=False)
            else:
                self.states[key] = frame.on
                if frame.rssi is not None:
                    self.rssi[key] = frame.rssi
        else:
            for known in self.devices:
                address = Address.from_key(known)
                if address.protocol == "v3" and address.code == frame.address.code:
                    self.states[known] = frame.on
                    if frame.rssi is not None:
                        self.rssi[known] = frame.rssi
        self.notify()

    def restore_state(self, key: str, on: bool | None):
        """Restore only a known state, never overwrite a fresh RF command."""
        if key in self.devices and isinstance(on, bool):
            self.states.setdefault(key, on)

    async def send(self, key: str, on: bool):
        async with self._send_lock:
            await self.client.send(Address.from_key(key), on)
            self.states[key] = on
            self.notify()

    async def _sync_device(self, key: str, mode: str):
        """Resend the current assumed state without claiming RF confirmation."""
        async with self._send_lock:
            if not self.client.connected:
                return
            on = self.states.get(key)
            if on is None or mode == "disabled":
                return
            if (mode == "off" and on) or (mode == "on" and not on):
                return
            try:
                await self.client.send(Address.from_key(key), on)
            except (OSError, TimeoutError) as err:
                # The firmware's limit or connection error is not retried immediately.
                _LOGGER.debug("Periodic sync failed for %s: %s", key, err)

    async def _run_sync(self, mode: str, interval: int):
        """Spread commands over the whole interval; never send a catch-up burst."""
        keys = tuple(self.devices)
        spacing = max(1.0, interval / len(keys))
        await asyncio.sleep(interval)
        while True:
            for key in keys:
                await self._sync_device(key, mode)
                await asyncio.sleep(spacing)

    def start_sync(self, mode: str, interval: int):
        if mode in ("both", "off", "on") and self.devices and self._sync_task is None:
            self._sync_task = asyncio.create_task(
                self._run_sync(mode, interval), name="intertechno_cul_sync"
            )

    async def stop_sync(self):
        if self._sync_task is not None:
            task, self._sync_task = self._sync_task, None
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
