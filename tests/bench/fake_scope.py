"""Fake instrument transport for the bench through-check tests (no hardware, no sockets).

The fake speaks the SCPI vocabulary of src/fra/contracts/scpi_table.py (long or short spelling,
any case) and records every command and query in order in ``events``. It generates synthetic
8 bit records of known gain and phase: CH1 carries the input, CH2 the output.

Transport interface the tool under test must use (fixed by these tests):
    write(command: str) -> None        a command with no reply
    query(command: str) -> str         a text reply (stripped by the caller if needed)
    query_block(command: str) -> bytes the raw reply of a binary block query (#<n><len><data>\\n)
    close() -> None
"""
from __future__ import annotations

import math
import re
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

from fra.contracts.scpi_table import SCPI_TABLE

POINTS = 1000
CYCLES = 10
Y_REF = 127
OFFSET_V = 0.01  # a small DC offset on both channels; the fit must tolerate it

_USED = (
    "identify", "clearStatus", "operationComplete", "errorQuery",
    "wgenFunctionSine", "wgenFrequencySet", "wgenAmplitudeSet", "wgenOffsetSet", "wgenLoadSet",
    "wgenOutputSet", "channelProbeSet", "channelScaleSet", "timebaseScaleSet", "autoscale", "stop",
    "digitize", "waveformSource", "waveformFormatByte", "waveformPoints", "waveformPreamble",
    "waveformData",
)


def short_form(template: str) -> str:
    """SCPI short spelling: drop the lower-case letters, keep {placeholders} intact."""
    return re.sub(r"\{[^}]*\}|[a-z]+", lambda m: m.group() if m.group().startswith("{") else "", template)


def _pattern(template: str) -> re.Pattern[str]:
    out, pos = "", 0
    for m in re.finditer(r"\{([^}]*)\}", template):
        out += re.escape(template[pos:m.start()]) + f"(?P<{m.group(1)}>[^\\s,]+)"
        pos = m.end()
    out += re.escape(template[pos:])
    out = out.replace(r"\ ", r"\s+").replace(",", r"\s*,\s*")
    return re.compile("^" + out + "$", re.IGNORECASE)


# Commands the bench guard tests (FRA-CHK-11) look for that the project SCPI table does not list.
# Spellings are from the 2000 X-Series programmer's guide.
_EXTRA = {
    "channelCouplingSet": ":CHANnel{channel}:COUPling {mode}",
    "channelOffsetSet": ":CHANnel{channel}:OFFSet {offset}",
    "triggerModeSet": ":TRIGger:MODE {mode}",
    "triggerEdgeSourceSet": ":TRIGger:EDGE:SOURce {source}",
    "waveformPointsMode": ":WAVeform:POINts:MODE {mode}",
}

# FRA-CHK-11 / FRA-ACQ-12 (SCOPEFIX-1 adds these two to the project table; SCOPEFIX-3 tests assert the
# bench strings equal the table entries, tests/contracts/test_scopefix_bench_strings.py).
_ACQUIRE = {
    "acquireTypeSet": ":ACQuire:TYPE NORMal",
    "waveformUnsignedSet": ":WAVeform:UNSigned ON",
}

_PATTERNS = [
    (cid, _pattern(t))
    for cid, tpl in [*((c, SCPI_TABLE[c].template) for c in _USED), *_EXTRA.items(), *_ACQUIRE.items()]
    for t in {tpl, short_form(tpl)}
]


def identify_command(text: str) -> tuple[str, dict[str, str]] | None:
    """Map one command text to (table id, parameters) or None when the table has no such command."""
    for cid, pat in _PATTERNS:
        m = pat.match(text.strip())
        if m:
            return cid, m.groupdict()
    return None


@dataclass
class Event:
    kind: str  # "write" or "query"
    text: str
    id: str | None
    params: dict[str, str]


@dataclass
class FakeScope:
    """gain_db and phase_deg: a constant or a function of the stimulus frequency in Hz."""

    gain_db: float | Callable[[float], float] | Mapping[float, float] = 0.0
    phase_deg: float | Callable[[float], float] | Mapping[float, float] = 0.0
    error_queue: list[str] = field(default_factory=list)
    fail_on: str | None = None  # table id whose first use raises fail_with
    fail_with: BaseException = field(default_factory=lambda: ConnectionError("link lost"))
    events: list[Event] = field(default_factory=list)
    closed: bool = False
    # Bench guard options (FRA-CHK-10..12):
    rail: Mapping[float, tuple[int, int]] = field(default_factory=dict)  # freq -> (channel, byte)
    hole: Mapping[float, int] = field(default_factory=dict)  # freq -> channel: one byte-0 sample (a hole)
    flat: tuple[int, ...] = ()  # channels that read a flat line (no signal at all)
    lsb_v: float | None = None  # fixed volts per count (a large value gives few counts)
    reply_delay_s: float = 0.0  # delay of the first *OPC? / :SYST:ERR? reply after output off
    timeline: list[str] = field(default_factory=list)  # "off", "confirm", "close" in order

    def __post_init__(self) -> None:
        self._freq = 0.0
        self._amp_vpp = 0.0
        self._source = 1
        self._records: dict[int, bytes] = {}
        self._yinc: dict[int, float] = {}
        self._failed = False
        self.output_state = "0"
        self.load = ""
        self.function = ""
        self._off_pending = False

    # -- helpers the tests read --------------------------------------------------------------
    @property
    def commands(self) -> list[Event]:
        return [e for e in self.events if e.id is not None]

    def ids(self) -> list[str]:
        return [e.id for e in self.events if e.id is not None]

    def last_event(self) -> Event:
        return self.events[-1]

    # -- transport interface -----------------------------------------------------------------
    def write(self, command: str) -> None:
        self._record("write", command)

    def query(self, command: str) -> str:
        ev = self._record("query", command)
        if ev.id == "errorQuery":
            return self.error_queue.pop(0) if self.error_queue else '+0,"No error"'
        if ev.id == "waveformPreamble":
            return self._preamble()
        if ev.id == "identify":
            return "FAKE,DSO-X 2014A,0,0.0"
        if ev.id == "operationComplete":
            return "1"
        return ""

    def query_block(self, command: str) -> bytes:
        ev = self._record("query", command)
        if ev.id != "waveformData":
            raise AssertionError(f"not a block query: {command!r}")
        data = self._records.get(self._source)
        if data is None:
            self.error_queue.append('-230,"Data corrupt or stale"')
            data = b""
        n = str(len(data))
        return b"#" + str(len(n)).encode() + n.encode() + data + b"\n"

    def close(self) -> None:
        self.timeline.append("close")
        self.closed = True

    # -- internals ---------------------------------------------------------------------------
    def _record(self, kind: str, command: str) -> Event:
        found = identify_command(command)
        cid, params = found if found else (None, {})
        ev = Event(kind, command.strip(), cid, params)
        self.events.append(ev)
        if cid is None:
            self.error_queue.append('-113,"Undefined header"')
            return ev
        if self.fail_on == cid and not self._failed:
            self._failed = True
            raise self.fail_with
        if cid == "wgenFunctionSine":
            self.function = "SIN"
        elif cid == "wgenFrequencySet":
            self._freq = float(params["frequency"])
        elif cid == "wgenAmplitudeSet":
            self._amp_vpp = float(params["amplitude"])
        elif cid == "wgenLoadSet":
            self.load = params["load"].upper()
        elif cid == "wgenOutputSet":
            self.output_state = params["state"].upper()
            if self.output_state in ("0", "OFF"):
                self._off_pending = True
                self.timeline.append("off")
        elif cid == "waveformSource":
            self._source = int(params["channel"])
        elif cid == "digitize":
            self._acquire()
        elif kind == "query" and cid in ("operationComplete", "errorQuery") and self._off_pending:
            time.sleep(self.reply_delay_s)  # the instrument answers only when it is done
            self._off_pending = False
            self.timeline.append("confirm")
        return ev

    @staticmethod
    def _at(spec: float | Callable[[float], float] | Mapping[float, float], f: float) -> float:
        if callable(spec):
            return float(spec(f))
        if isinstance(spec, Mapping):
            return float(spec[f])
        return float(spec)

    def _acquire(self) -> None:
        f = self._freq
        a_in = self._amp_vpp / 2.0
        a_out = a_in * 10.0 ** (self._at(self.gain_db, f) / 20.0)
        phi = math.radians(self._at(self.phase_deg, f))
        dt = CYCLES / (f * POINTS)
        for ch, amp, ph in ((1, a_in, 0.0), (2, a_out, phi)):
            yinc = self.lsb_v or (amp + OFFSET_V) * 1.1 / 127.0
            self._yinc[ch] = yinc
            vals = []
            for k in range(POINTS):
                v = OFFSET_V + amp * math.cos(2 * math.pi * f * k * dt + ph)
                vals.append(max(0, min(255, round(v / yinc) + Y_REF)))
            if ch in self.flat:
                vals = [Y_REF] * POINTS
            if f in self.rail and self.rail[f][0] == ch:
                vals[5] = self.rail[f][1]
            if self.hole.get(f) == ch:
                vals[7] = 0
            self._records[ch] = bytes(vals)
        self._dt = dt

    def _preamble(self) -> str:
        yinc = self._yinc.get(self._source, 0.01)
        dt = getattr(self, "_dt", 1e-6)
        return f"0,0,{POINTS},1,{dt!r},0.0,0,{yinc!r},0.0,{Y_REF}"
