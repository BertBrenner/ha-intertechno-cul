"""Intertechno V1/V3 wire format, independent of Home Assistant."""
from dataclasses import dataclass
import re

_HEX = re.compile(r"[0-9a-fA-F]+")
_TRITS = {"00": "0", "01": "F", "11": "1"}
_BITS = {"01": "0", "10": "1"}


@dataclass(frozen=True, slots=True)
class Address:
    protocol: str
    code: str
    channel: int = 0

    def __post_init__(self):
        if self.protocol == "v1":
            if not re.fullmatch(r"[01F]{10}", self.code) or self.channel != 0:
                raise ValueError("Invalid V1 address")
        elif self.protocol == "v3":
            if not re.fullmatch(r"[01]{26}", self.code) or not 0 <= self.channel <= 15:
                raise ValueError("Invalid V3 address")
        else:
            raise ValueError("Unsupported protocol")

    @property
    def key(self) -> str:
        return f"{self.protocol}:{self.code}:{self.channel}"

    @classmethod
    def from_key(cls, key: str) -> "Address":
        protocol, code, channel = key.split(":")
        return cls(protocol, code, int(channel))

    def command(self, on: bool) -> str:
        if self.protocol == "v1":
            return f"is{self.code}{'FF' if on else 'F0'}"
        return f"is{self.code}0{int(on)}{self.channel:04b}"


@dataclass(frozen=True, slots=True)
class Frame:
    address: Address
    on: bool
    rssi: float | None = None
    group: bool = False


def parse_frame(line: str, *, has_rssi: bool = True) -> Frame | None:
    """Decode only known switch telegrams. Ignore malformed/unknown messages."""
    if not line.startswith("i"):
        return None
    payload = line[1:].strip()
    if not _HEX.fullmatch(payload):
        return None
    if len(payload) not in ((8, 18) if has_rssi else (6, 16)):
        return None
    rssi = None
    if has_rssi:
        raw = int(payload[-2:], 16)
        rssi = (raw - 256 if raw >= 128 else raw) / 2 - 74
        payload = payload[:-2]
    bits = f"{int(payload, 16):0{len(payload) * 4}b}"
    pairs = [bits[i:i+2] for i in range(0, len(bits), 2)]
    try:
        if len(payload) == 6:
            trits = "".join(_TRITS[p] for p in pairs)
            if trits[10:] not in ("FF", "F0"):
                return None
            return Frame(Address("v1", trits[:10]), trits[10:] == "FF", rssi)
        data = "".join(_BITS[p] for p in pairs)
        return Frame(Address("v3", data[:26], int(data[28:], 2)),
                     data[27] == "1", rssi, data[26] == "1")
    except (KeyError, ValueError):
        return None
