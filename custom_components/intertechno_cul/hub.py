"""Gateway state and bounded opt-in discovery."""
from collections import OrderedDict
from collections.abc import Callable
from .client import CulClient
from .protocol import Address, Frame


class Hub:
    def __init__(self, host: str, port: int, devices: dict[str, str]):
        self.devices = dict(devices)
        self.discovered: OrderedDict[str, Frame] = OrderedDict()
        self.states: dict[str, bool] = {}
        self.rssi: dict[str, float] = {}
        self.listeners: set[Callable[[], None]] = set()
        self.client = CulClient(host, port, self.receive, self.notify)
        self.received = 0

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

    async def send(self, key: str, on: bool):
        await self.client.send(Address.from_key(key), on)
        self.states[key] = on
        self.notify()
