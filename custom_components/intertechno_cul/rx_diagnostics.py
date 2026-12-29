"""Opt-in, bounded receive diagnostics; never changes radio configuration."""
import logging
import re
import time

_LOGGER = logging.getLogger(__name__)
# Recognize common CUL and SIGNALduino-style wire forms, without decoding payloads.
_HEX_FRAME = re.compile(r"([A-Za-z]{1,3}?)([0-9A-Fa-f]{4,})\Z")
_P_FRAME = re.compile(r"(P[0-9]{1,3}#)[0-9A-Fa-f]{4,}\Z")
_PULSE_FRAME = re.compile(r"(M[SU]);[A-Za-z0-9;=,+.\-]+\Z")
_MAX_LENGTH = 512
_MAX_TYPES = 64
_MAX_LOGS_PER_MINUTE = 60


def frame_type(value: str) -> str | None:
    """Ignore known command replies; other unhandled lines are not necessarily RF."""
    if (not value or value.startswith(("is", "V ", "LOVF", "EOB", "?", "X"))
            or "unknown" in value.lower()):
        return None
    if len(value) > _MAX_LENGTH:
        return "oversize"
    for pattern in (_P_FRAME, _PULSE_FRAME, _HEX_FRAME):
        match = pattern.fullmatch(value)
        if match:
            return match.group(1)
    return "other"


class ReceiveDiagnostics:
    """Count unhandled lines and rate-limit logs, without retaining payloads."""

    def __init__(self, mode: str = "disabled"):
        self.mode = mode
        self.counts: dict[str, int] = {}
        self.total = 0
        self._window = time.monotonic()
        self._logged = 0
        self._suppressed = 0

    def record(self, value: str):
        if self.mode not in ("metadata", "raw"):
            return
        kind = frame_type(value)
        if kind is None:
            return
        if kind not in self.counts and len(self.counts) >= _MAX_TYPES - 1:
            kind = "overflow"
        self.total += 1
        self.counts[kind] = self.counts.get(kind, 0) + 1
        now = time.monotonic()
        if now - self._window >= 60:
            if self._suppressed:
                _LOGGER.info("CUL RX suppressed %d log lines; cumulative counts=%s",
                             self._suppressed, self.counts)
            self._window = now
            self._logged = 0
            self._suppressed = 0
        if self._logged >= _MAX_LOGS_PER_MINUTE:
            self._suppressed += 1
            return
        self._logged += 1
        # Raw mode is intended only for controlled tests with authorized transmitters.
        # Do not log arbitrary console text, oversized lines or control replies.
        if self.mode == "raw" and kind not in ("other", "oversize", "overflow"):
            _LOGGER.info("CUL RX unhandled type=%s length=%d count=%d raw=%s",
                         kind, len(value), self.counts[kind], value)
        else:
            _LOGGER.info("CUL RX unhandled type=%s length=%d count=%d",
                         kind, len(value), self.counts[kind])
