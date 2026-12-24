"""The simulated DSO-X 2014A, WaveGen and device under test (DUT).

One state, two paths: in-process calls (write, query, query_block) and a loopback TCP server.
Both run the same command executor under one lock. Faults are one-shot unless times=None.
"""
from __future__ import annotations

import cmath
import math
import random
import socket
import threading
import time
from collections import deque
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

from fra.contracts.scpi_table import SCPI_TABLE, ReplyKind, ScpiEntry
from fra.sim.duts import Dut, RcDut
from fra.sim.scpi import CommandMatcher

UNDEFINED_HEADER = (-113, "Undefined header")
EXECUTION_ERROR = (-200, "Execution error")
OUT_OF_RANGE = (-222, "Data out of range")
ILLEGAL_VALUE = (-224, "Illegal parameter value")
DATA_STALE = (-230, "Data corrupt or stale")

COUNTS_PER_DIV = 32
CENTRE = 128  # vertical centre of the 8 bit record, in counts
CLIP_GAIN = 100.0  # an injected clip drives the signal far past the vertical range
MIN_SCALE_V = 1e-3
DEFAULT_TIMEBASE_S = 1e-3
DEFAULT_POINTS = 1000
NORMAL_POINTS = (100, 250, 500, 1000)  # :WAVeform:POINts in the normal points mode (normalPoints)
ADC_RATE = 1e9  # sampleRatePerChannel with both channels digitized, in Sa/s
HOLE_EVERY = 100  # an injected hole record carries a code 0 sample at every 100th point
DEFAULT_IDN_VENDOR = "AGILENT TECHNOLOGIES"
POLL_S = 0.1
LOOPBACK = "127.0.0.1"


class _ScpiError(Exception):
    def __init__(self, error: tuple[int, str]) -> None:
        super().__init__(error)
        self.error = error


@dataclass(frozen=True)
class WaveGenState:
    output_on: bool
    function: str
    frequency_hz: float  # requested
    actual_frequency_hz: float  # requested plus freq_offset_hz
    amplitude_vpp: float
    offset_v: float
    load: str


@dataclass(frozen=True)
class _Record:
    payload: bytes
    points: int
    xinc: float
    yinc: float
    yorigin: float


@dataclass
class _Fault:
    kind: str  # delay | no_reply | drop | error | ignore_off | clip | hole
    command_id: str | None
    times: int | None  # None = every time
    channel: int = 0  # clip and hole only
    seconds: float = 0.0
    code: int = 0
    message: str = ""


@dataclass(frozen=True)
class _Result:
    text: str | None = None
    block: bytes | None = None
    no_reply: bool = False
    drop: bool = False
    delay: float = 0.0


def _block(payload: bytes) -> bytes:
    digits = str(len(payload)).encode("ascii")
    return b"#" + str(len(digits)).encode("ascii") + digits + payload + b"\n"


def _is_off(state: str) -> bool:
    return state.upper() in ("OFF", "0")


def _num(values: Mapping[str, str], key: str) -> float:
    try:
        x = float(values[key])
    except ValueError:
        raise _ScpiError(ILLEGAL_VALUE) from None
    if not math.isfinite(x):
        raise _ScpiError(ILLEGAL_VALUE)
    return x


def _int(values: Mapping[str, str], key: str) -> int:
    x = _num(values, key)
    if not x.is_integer():
        raise _ScpiError(ILLEGAL_VALUE)
    return int(x)


def _channel(values: Mapping[str, str], key: str = "channel") -> int:
    ch = _int(values, key)
    if ch not in (1, 2):
        raise _ScpiError(ILLEGAL_VALUE)
    return ch


class SimInstrument:
    """Simulated scope + WaveGen + DUT. See tests/sim/helpers.py for the full contract."""

    def __init__(
        self,
        *,
        dut: Dut | None = None,
        noise_vrms: float = 0.0,
        seed: int = 1,
        memory_depth: int = 100_000,
        sample_rate_max: float = 2e9,
        freq_offset_hz: float = 0.0,
        idn_vendor: str = DEFAULT_IDN_VENDOR,
        channel_dt_s: float = 0.0,
        probe_physical: Mapping[int, float] | None = None,
        table: Mapping[str, ScpiEntry] | None = None,
        host: str = LOOPBACK,
        port: int = 0,
    ) -> None:
        self.dut: Dut = dut if dut is not None else RcDut()
        self.noise_vrms = noise_vrms
        self.freq_offset_hz = freq_offset_hz
        self.idn_vendor = idn_vendor
        self.channel_dt_s = channel_dt_s
        self.memory_depth = memory_depth
        self.sample_rate_max = sample_rate_max
        self.probe_physical: dict[int, float] = {1: 1.0, 2: 1.0}
        if probe_physical:
            self.probe_physical.update(probe_physical)
        self.host = host
        self.port = port
        self._table: Mapping[str, ScpiEntry] = SCPI_TABLE if table is None else table
        self._matcher = CommandMatcher(self._table)
        self._rng = random.Random(seed)
        self._lock = threading.RLock()
        self._log: list[str] = []
        self._ids: list[str | None] = []
        self._errors: deque[tuple[int, str]] = deque()
        self._faults: list[_Fault] = []
        self._reset_state()
        self._listener: socket.socket | None = None
        self._accept_thread: threading.Thread | None = None
        self._stop_evt = threading.Event()
        self._clients: list[threading.Thread] = []
        self._clients_lock = threading.Lock()

    # ----- state -------------------------------------------------------------------------

    def _reset_state(self) -> None:
        self._output_on = False
        self._function = "SIN"
        self._freq = 1000.0
        self._amp = 0.5  # volts peak to peak (*RST default)
        self._woffset = 0.0
        self._load = "ONEM"
        self._scale: dict[int, float] = {1: 5.0, 2: 5.0}
        self._coffset: dict[int, float] = {1: 0.0, 2: 0.0}
        self._probe_ratio: dict[int, float] = {1: 10.0, 2: 10.0}
        self._channel_on: dict[int, bool] = {1: True, 2: False}
        self._timebase = DEFAULT_TIMEBASE_S
        self._points = DEFAULT_POINTS
        self._source = 1
        self._records: dict[int, _Record] = {}
        self._trigger: dict[str, str] = {}

    @property
    def wgen(self) -> WaveGenState:
        return WaveGenState(
            output_on=self._output_on,
            function=self._function,
            frequency_hz=self._freq,
            actual_frequency_hz=self._actual_freq(),
            amplitude_vpp=self._amp,
            offset_v=self._woffset,
            load=self._load,
        )

    def probe_ratio(self, channel: int) -> float:
        with self._lock:
            return self._probe_ratio[channel]

    def vertical_scale(self, channel: int) -> float:
        """Volts per division."""
        with self._lock:
            return self._scale[channel]

    def channel_is_on(self, channel: int) -> bool:
        with self._lock:
            return self._channel_on[channel]

    def output_is_on(self) -> bool:
        with self._lock:
            return self._output_on

    @property
    def command_log(self) -> list[str]:
        with self._lock:
            return list(self._log)

    @property
    def command_ids(self) -> list[str | None]:
        with self._lock:
            return list(self._ids)

    def _actual_freq(self) -> float:
        return self._freq + self.freq_offset_hz

    def _adc_rate(self) -> float:
        return min(self.sample_rate_max, ADC_RATE)

    def _sample_rate(self) -> float:
        """The record rate: the spacing of the points of one record (preamble xincrement)."""
        points = min(self._points, self.memory_depth)
        return min(self.sample_rate_max, points / (10.0 * self._timebase))

    # ----- in-process path ----------------------------------------------------------------

    def write(self, text: str) -> None:
        result = self._execute(text)
        if result.drop:
            raise ConnectionError("connection dropped (injected fault)")

    def _in_process(self, text: str) -> _Result:
        result = self._execute(text)
        if result.delay > 0:
            time.sleep(result.delay)
        if result.drop:
            raise ConnectionError("connection dropped (injected fault)")
        if result.no_reply:
            raise TimeoutError("no reply (injected fault)")
        return result

    def query(self, text: str) -> str:
        return self._in_process(text).text or ""

    def query_block(self, text: str) -> bytes:
        result = self._in_process(text)
        return result.block if result.block is not None else b""

    # ----- fault injection ----------------------------------------------------------------

    def _known(self, command_id: str) -> str:
        if command_id not in self._table:
            raise ValueError(f"unknown command id {command_id!r}")
        return command_id

    def _add_fault(self, fault: _Fault) -> None:
        with self._lock:
            self._faults.append(fault)

    def inject_delay(self, command_id: str, seconds: float, times: int | None = 1) -> None:
        self._add_fault(_Fault("delay", self._known(command_id), times, seconds=float(seconds)))

    def inject_no_reply(self, command_id: str, times: int | None = 1) -> None:
        self._add_fault(_Fault("no_reply", self._known(command_id), times))

    def inject_drop_connection(self, command_id: str, times: int | None = 1) -> None:
        self._add_fault(_Fault("drop", self._known(command_id), times))

    def inject_error(self, command_id: str, code: int = -200, message: str = "Execution error",
                     times: int | None = 1) -> None:
        self._add_fault(_Fault("error", self._known(command_id), times, code=code, message=message))

    def inject_ignore_output_off(self, times: int | None = 1) -> None:
        self._add_fault(_Fault("ignore_off", "wgenOutputSet", times))

    def inject_clip_record(self, channel: int, times: int | None = 1) -> None:
        if channel not in (1, 2):
            raise ValueError(f"no channel {channel!r}")
        self._add_fault(_Fault("clip", None, times, channel=channel))

    def inject_hole_record(self, channel: int, times: int | None = 1) -> None:
        """The next record(s) of the channel carry code 0 samples (holes, FRA-ACQ-05)."""
        if channel not in (1, 2):
            raise ValueError(f"no channel {channel!r}")
        self._add_fault(_Fault("hole", None, times, channel=channel))

    def _take(self, kind: str, command_id: str | None = None, channel: int = 0) -> _Fault | None:
        for fault in self._faults:
            if fault.kind == kind and fault.command_id == command_id and fault.channel == channel:
                if fault.times is not None:
                    fault.times -= 1
                    if fault.times <= 0:
                        self._faults.remove(fault)
                return fault
        return None

    # ----- command executor ---------------------------------------------------------------

    def _execute(self, text: str) -> _Result:
        text = text.strip()
        with self._lock:
            self._log.append(text)
            found = self._matcher.match(text)
            if found is None:
                self._ids.append(None)
                self._errors.append(UNDEFINED_HEADER)
                return _Result()
            command_id, values = found
            self._ids.append(command_id)
            is_set = self._table[command_id].reply_kind is ReplyKind.none

            error = self._take("error", command_id)
            skip = error is not None
            if error is not None:
                self._errors.append((error.code, error.message))
            if (not skip and command_id == "wgenOutputSet" and _is_off(values.get("state", ""))
                    and self._take("ignore_off", command_id) is not None):
                skip = True  # dropped without error: the output stays as it is

            reply: str | bytes | None = None
            if not skip or not is_set:
                reply = self._run(command_id, values)

            delay = self._take("delay", command_id)
            no_reply = self._take("no_reply", command_id) is not None
            drop = self._take("drop", command_id) is not None
            return _Result(
                text=reply if isinstance(reply, str) else None,
                block=reply if isinstance(reply, bytes) else None,
                no_reply=no_reply,
                drop=drop,
                delay=delay.seconds if delay is not None else 0.0,
            )

    def _run(self, command_id: str, values: Mapping[str, str]) -> str | bytes | None:
        handler: Any = getattr(self, "_h_" + command_id, None)
        if handler is None:
            self._errors.append(EXECUTION_ERROR)
            return None
        try:
            result: str | bytes | None = handler(values)
        except _ScpiError as err:
            self._errors.append(err.error)
            return None
        return result

    # ----- handlers: one per table id, named _h_<id> ---------------------------------------

    def _h_identify(self, v: Mapping[str, str]) -> str:
        return f"{self.idn_vendor},DSO-X 2014A,SIMULATED,1.00"

    def _h_reset(self, v: Mapping[str, str]) -> None:
        self._reset_state()

    def _h_clearStatus(self, v: Mapping[str, str]) -> None:
        self._errors.clear()

    def _h_operationComplete(self, v: Mapping[str, str]) -> str:
        return "1"

    def _h_errorQuery(self, v: Mapping[str, str]) -> str:
        if not self._errors:
            return '+0,"No error"'
        code, message = self._errors.popleft()
        return f'{code},"{message}"'

    def _h_wgenFunctionSine(self, v: Mapping[str, str]) -> None:
        self._function = "SIN"

    def _h_wgenFrequencySet(self, v: Mapping[str, str]) -> None:
        f = _num(v, "frequency")
        if f <= 0:
            raise _ScpiError(OUT_OF_RANGE)
        self._freq = f

    def _h_wgenFrequencyQuery(self, v: Mapping[str, str]) -> str:
        return repr(self._actual_freq())

    def _h_wgenAmplitudeSet(self, v: Mapping[str, str]) -> None:
        a = _num(v, "amplitude")
        if a <= 0:
            raise _ScpiError(OUT_OF_RANGE)
        self._amp = a

    def _h_wgenOffsetSet(self, v: Mapping[str, str]) -> None:
        self._woffset = _num(v, "offset")

    def _h_wgenLoadSet(self, v: Mapping[str, str]) -> None:
        self._load = v["load"].upper()

    def _h_wgenOutputSet(self, v: Mapping[str, str]) -> None:
        state = v["state"].upper()
        if state in ("ON", "1"):
            self._output_on = True
        elif state in ("OFF", "0"):
            self._output_on = False
        else:
            raise _ScpiError(ILLEGAL_VALUE)

    def _h_wgenOutputQuery(self, v: Mapping[str, str]) -> str:
        return "1" if self._output_on else "0"

    def _h_channelProbeSet(self, v: Mapping[str, str]) -> None:
        ch = _channel(v)
        ratio = _num(v, "ratio")
        if ratio <= 0:
            raise _ScpiError(OUT_OF_RANGE)
        self._probe_ratio[ch] = ratio

    def _h_channelScaleSet(self, v: Mapping[str, str]) -> None:
        ch = _channel(v)
        scale = _num(v, "scale")
        if scale <= 0:
            raise _ScpiError(OUT_OF_RANGE)
        self._scale[ch] = scale

    def _h_channelCouplingSet(self, v: Mapping[str, str]) -> None:
        _channel(v)

    def _h_channelOffsetSet(self, v: Mapping[str, str]) -> None:
        self._coffset[_channel(v)] = _num(v, "offset")

    def _h_timebaseScaleSet(self, v: Mapping[str, str]) -> None:
        scale = _num(v, "scale")
        if scale <= 0:
            raise _ScpiError(OUT_OF_RANGE)
        self._timebase = scale

    def _h_autoscale(self, v: Mapping[str, str]) -> None:
        for ch in (1, 2):
            peak = self._observed_peak(ch) + abs(self._coffset[ch])
            # 8 divisions: half the range is 4 * scale, so scale = peak / 3 leaves margin
            self._scale[ch] = max((peak + 4.0 * self.noise_vrms) / 3.0, MIN_SCALE_V)

    def _h_acquireTypeSet(self, v: Mapping[str, str]) -> None:
        return None

    def _h_waveformUnsignedSet(self, v: Mapping[str, str]) -> None:
        return None

    def _h_acquireRun(self, v: Mapping[str, str]) -> None:
        return None

    def _h_acquireSingle(self, v: Mapping[str, str]) -> None:
        self._acquire((1, 2))

    def _h_stop(self, v: Mapping[str, str]) -> None:
        return None

    def _h_sampleRateQuery(self, v: Mapping[str, str]) -> str:
        return repr(self._adc_rate())

    def _h_memoryDepthQuery(self, v: Mapping[str, str]) -> str:
        return str(self.memory_depth)

    def _h_triggerModeSet(self, v: Mapping[str, str]) -> None:
        self._trigger["mode"] = v["mode"].upper()

    def _h_triggerEdgeSourceSet(self, v: Mapping[str, str]) -> None:
        self._trigger["source"] = v["source"].upper()

    def _h_triggerEdgeLevelSet(self, v: Mapping[str, str]) -> None:
        self._trigger["level"] = repr(_num(v, "level"))

    def _h_digitize(self, v: Mapping[str, str]) -> None:
        self._acquire((_channel(v, "ch_a"), _channel(v, "ch_b")))

    def _h_waveformSource(self, v: Mapping[str, str]) -> None:
        self._source = _channel(v)

    def _h_waveformFormatByte(self, v: Mapping[str, str]) -> None:
        return None

    def _h_waveformPointsMode(self, v: Mapping[str, str]) -> None:
        return None

    def _h_waveformPoints(self, v: Mapping[str, str]) -> None:
        n = _int(v, "count")
        if n not in NORMAL_POINTS:
            raise _ScpiError(ILLEGAL_VALUE)
        self._points = n

    def _h_waveformPreamble(self, v: Mapping[str, str]) -> str:
        rec = self._records.get(self._source)
        if rec is None:
            return f"0,0,0,1,0.0,0.0,0,1.0,0.0,{CENTRE}"
        return (f"0,0,{rec.points},1,{rec.xinc!r},0,0,{rec.yinc!r},{rec.yorigin!r},{CENTRE}")

    def _h_waveformData(self, v: Mapping[str, str]) -> bytes:
        rec = self._records.get(self._source)
        if rec is None:
            self._errors.append(DATA_STALE)
            return _block(b"")
        return _block(rec.payload)

    # ----- acquisition and signal model ---------------------------------------------------

    def _acquire(self, channels: tuple[int, ...]) -> None:
        points = min(self._points, self.memory_depth)
        xinc = 1.0 / self._sample_rate()
        for ch in channels:
            self._records[ch] = self._make_record(ch, points, xinc)

    def _observed_peak(self, ch: int) -> float:
        if not self._output_on:
            return 0.0
        gain = 1.0 if ch == 1 else abs(self.dut.response(self._actual_freq()))
        return (self._amp / 2.0) * gain / self.probe_physical[ch]

    def _make_record(self, ch: int, points: int, xinc: float) -> _Record:
        clip = self._take("clip", None, ch) is not None
        hole = self._take("hole", None, ch) is not None
        yinc = self._scale[ch] / COUNTS_PER_DIV
        yorigin = self._coffset[ch]
        probe = self.probe_physical[ch]
        f = self._actual_freq()
        w = 2.0 * math.pi * f
        half = self._amp / 2.0 if self._output_on else 0.0
        if ch == 1:
            amp, phase_lag = half, 0.0
        else:
            h = self.dut.response(f) if self._output_on else complex(0.0, 0.0)
            amp = half * abs(h)
            phase_lag = cmath.phase(h) - w * self.channel_dt_s
        samples = bytearray(points)
        for k in range(points):
            t = k * xinc
            sig = amp * math.cos(w * t + phase_lag)
            v = sig / probe + self._rng.gauss(0.0, self.noise_vrms)
            if clip:
                v *= CLIP_GAIN
            code = round((v - yorigin) / yinc) + CENTRE
            samples[k] = min(255, max(1, code))  # codes 1..255: 1 and 255 clip, 0 is a hole
            if hole and k % HOLE_EVERY == HOLE_EVERY // 2:
                samples[k] = 0
        return _Record(payload=bytes(samples), points=points, xinc=xinc, yinc=yinc, yorigin=yorigin)

    # ----- loopback TCP server ------------------------------------------------------------

    def start(self) -> None:
        with self._clients_lock:
            if self._listener is not None:
                return
            srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            try:
                srv.bind((self.host, self.port))
                srv.listen(8)
            except OSError:
                srv.close()
                raise
            srv.settimeout(POLL_S)
            self.host, self.port = str(srv.getsockname()[0]), int(srv.getsockname()[1])
            self._stop_evt = threading.Event()
            self._listener = srv
            self._accept_thread = threading.Thread(
                target=self._accept_loop, args=(srv, self._stop_evt), name="sim-accept", daemon=True)
            self._accept_thread.start()

    def stop(self) -> None:
        with self._clients_lock:
            srv = self._listener
            if srv is None:
                return
            self._listener = None
            self._stop_evt.set()
        accept = self._accept_thread
        if accept is not None:
            accept.join(timeout=5.0)
        srv.close()
        with self._clients_lock:
            clients, self._clients = self._clients, []
        for thread in clients:
            thread.join(timeout=5.0)

    def _accept_loop(self, srv: socket.socket, stop: threading.Event) -> None:
        while not stop.is_set():
            try:
                conn, _ = srv.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            conn.settimeout(POLL_S)
            thread = threading.Thread(target=self._serve_client, args=(conn, stop),
                                      name="sim-client", daemon=True)
            with self._clients_lock:
                self._clients = [t for t in self._clients if t.is_alive()] + [thread]
            thread.start()

    def _serve_client(self, conn: socket.socket, stop: threading.Event) -> None:
        buf = b""
        try:
            while not stop.is_set():
                try:
                    chunk = conn.recv(4096)
                except socket.timeout:
                    continue
                except OSError:
                    return
                if not chunk:
                    return
                buf += chunk
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    text = line.decode("ascii", errors="replace").strip()
                    if not text:
                        continue
                    result = self._execute(text)
                    if result.drop:
                        return
                    if result.delay > 0:
                        stop.wait(result.delay)
                        if stop.is_set():
                            return
                    if result.no_reply:
                        continue
                    if result.block is not None:
                        out = result.block
                    elif result.text is not None:
                        out = result.text.encode("ascii", errors="replace") + b"\n"
                    else:
                        continue
                    try:
                        conn.sendall(out)
                    except OSError:
                        return
        finally:
            conn.close()


@contextmanager
def running_sim(**params: Any) -> Iterator[SimInstrument]:
    """A started SimInstrument; on exit it is stopped and its threads are joined."""
    sim = SimInstrument(**params)
    sim.start()
    try:
        yield sim
    finally:
        sim.stop()
