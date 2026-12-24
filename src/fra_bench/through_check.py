"""Bench through-check: confirm that a WaveGen -> CH1 / CH2 through path is flat within tolerance.

The tool drives an oscilloscope over a plain TCP SCPI socket. For each stimulus frequency it sets
a sine on the WaveGen, digitises CH1 (input) and CH2 (output), fits a sine at the stimulus
frequency to each record, and reports gain 20*log10(Aout/Ain) and phase (out minus in, wrapped to
(-180, 180] with an exact -180 shown as +180). The verdict is pass only when every point is inside
both tolerances and the instrument error queue is empty.

The WaveGen output is switched off as the last command on every path: normal, failed check,
instrument error, KeyboardInterrupt and any other exception.

Standalone: standard library only, and no import from any other part of the project.
"""

from __future__ import annotations

import argparse
import math
import socket
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Protocol

DEFAULT_PORT = 5025
DEFAULT_AMPLITUDE_VPP = 1.0
DEFAULT_FREQUENCIES = (100.0, 1000.0, 10000.0)
DEFAULT_GAIN_TOL_DB = 0.1
DEFAULT_PHASE_TOL_DEG = 0.5
TIMEOUT_S = 10.0
MAX_ERROR_READS = 32

# FRA-CHK-10..11 bench guards. All numbers below are provisional: they follow the requirement text
# as written, and the owner may revise them on the desk.
HOLE_CODE = 0  # byte 0 in a record: a hole (no valid sample), FRA-CHK-10
CLIP_LOW_CODE = 1  # provisional: code 1, a clipped sample (exact code only, no margin)
CLIP_HIGH_CODE = 255  # provisional: code 255, a clipped sample (exact code only, no margin)
MIN_AMPLITUDE_LSB = 8.0  # provisional: a fitted amplitude below this many counts is too small
PROBE_RATIO = 1.0  # provisional: 1:1 probes on both channels
SCREEN_DIVISIONS = 10.0  # provisional: divisions across the horizontal screen
VERTICAL_DIVISIONS = 5.0  # provisional: vertical scale = amplitude Vpp / this many divisions
CYCLES_ON_SCREEN = 5.0  # provisional: time scale is set so this many cycles fill the screen (min 2)
POINTS_PER_RECORD = 1000  # provisional: waveform points per record

# SCPI vocabulary used by this tool (same spellings as the instrument command table).
CMD_CLEAR = "*CLS"
CMD_OPC_QUERY = "*OPC?"
CMD_FUNCTION_SINE = ":WGEN:FUNCtion SINusoid"
CMD_LOAD_HIGH_Z = ":WGEN:OUTPut:LOAD ONEM"
CMD_WAVEGEN_OFFSET = ":WGEN:VOLTage:OFFSet 0.0"
CMD_OUTPUT_OFF = ":WGEN:OUTPut 0"
CMD_OUTPUT_ON = ":WGEN:OUTPut 1"
CMD_TRIGGER_MODE = ":TRIGger:MODE EDGE"
CMD_TRIGGER_SOURCE = ":TRIGger:EDGE:SOURce CHANnel1"
CMD_ACQUIRE_TYPE = ":ACQuire:TYPE NORMal"  # FRA-CHK-11: normal acquisition, never average or high-res
CMD_WAVEFORM_UNSIGNED = ":WAVeform:UNSigned ON"  # FRA-CHK-11: unsigned byte codes 0..255
CMD_WAVEFORM_BYTE = ":WAVeform:FORMat BYTE"
CMD_POINTS_MODE = ":WAVeform:POINts:MODE NORMal"
CMD_POINTS_COUNT = f":WAVeform:POINts {POINTS_PER_RECORD}"
CMD_DIGITIZE = ":DIGitize CHANnel1,CHANnel2"
CMD_ERROR_QUERY = ":SYSTem:ERRor?"
CMD_PREAMBLE_QUERY = ":WAVeform:PREamble?"
CMD_DATA_QUERY = ":WAVeform:DATA?"


class ProtocolError(Exception):
    """The instrument replied with something this tool cannot use."""


class Transport(Protocol):
    def write(self, command: str) -> None: ...

    def query(self, command: str) -> str: ...

    def query_block(self, command: str) -> bytes: ...

    def close(self) -> None: ...


class SocketTransport:
    """SCPI over a connected TCP socket, one command per line."""

    def __init__(self, sock: socket.socket) -> None:
        self._sock = sock
        self._reader = sock.makefile("rb")

    def write(self, command: str) -> None:
        self._sock.sendall(command.encode("ascii") + b"\n")

    def query(self, command: str) -> str:
        self.write(command)
        line = self._reader.readline()
        if not line:
            raise ConnectionError("instrument closed the connection")
        return line.decode("ascii", "replace").strip()

    def query_block(self, command: str) -> bytes:
        """Return the raw block reply (#<n><len><data>\\n); parsed by the caller."""
        self.write(command)
        head = self._read_exact(2)
        if head[:1] != b"#" or not head[1:].isdigit():
            raise ProtocolError("bad block header")
        digits = self._read_exact(int(head[1:2]))
        if not digits.isdigit():
            raise ProtocolError("bad block length")
        body = self._read_exact(int(digits))
        trailer = self._reader.readline()
        return head + digits + body + trailer

    def _read_exact(self, n: int) -> bytes:
        data = self._reader.read(n)
        if len(data) != n:
            raise ConnectionError("instrument closed the connection")
        return data

    def close(self) -> None:
        try:
            self._reader.close()
        finally:
            self._sock.close()


def _default_connect(host: str, port: int, source: str | None) -> Transport:
    source_address = (source, 0) if source else None
    sock = socket.create_connection((host, port), timeout=TIMEOUT_S, source_address=source_address)
    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)  # small SCPI commands go out at once
    return SocketTransport(sock)


@dataclass(frozen=True)
class Point:
    frequency_hz: float
    gain_db: float
    phase_deg: float
    passed: bool
    # None for a normal point; else the reason: "hole", "clipped" or "too small" (FRA-CHK-10).
    error: str | None = None


@dataclass(frozen=True)
class _Record:
    amplitude_v: float
    phase_rad: float
    lsb_v: float
    hole: bool
    clipped: bool


@dataclass
class ThroughResult:
    passed: bool
    points: list[Point] = field(default_factory=list)
    instrument_errors: list[str] = field(default_factory=list)


def wrap_phase_deg(x: float) -> float:
    """Wrap an angle in degrees to (-180, 180]; an exact -180 is reported as +180."""
    r = (x + 180.0) % 360.0 - 180.0
    return 180.0 if r == -180.0 else r


def _solve(matrix: list[list[float]], rhs: list[float]) -> list[float]:
    """Gaussian elimination with partial pivoting for a small dense system."""
    n = len(rhs)
    a = [row[:] + [rhs[i]] for i, row in enumerate(matrix)]
    for col in range(n):
        pivot = max(range(col, n), key=lambda r: abs(a[r][col]))
        if abs(a[pivot][col]) < 1e-300:
            raise ProtocolError("singular fit: record has no usable sine")
        a[col], a[pivot] = a[pivot], a[col]
        for r in range(col + 1, n):
            factor = a[r][col] / a[col][col]
            for c in range(col, n + 1):
                a[r][c] -= factor * a[col][c]
    x = [0.0] * n
    for r in range(n - 1, -1, -1):
        x[r] = (a[r][n] - sum(a[r][c] * x[c] for c in range(r + 1, n))) / a[r][r]
    return x


def _fit_sine(volts: Sequence[float], dt: float, freq: float) -> tuple[float, float]:
    """Least-squares fit of v = c0 + a*cos(wt) + b*sin(wt); return (amplitude, phase_rad)."""
    w = 2.0 * math.pi * freq
    gram = [[0.0] * 3 for _ in range(3)]
    rhs = [0.0] * 3
    for k, v in enumerate(volts):
        t = k * dt
        vec = (1.0, math.cos(w * t), math.sin(w * t))
        for i in range(3):
            rhs[i] += vec[i] * v
            for j in range(3):
                gram[i][j] += vec[i] * vec[j]
    _c0, a, b = _solve(gram, rhs)
    return math.hypot(a, b), math.atan2(-b, a)


def _parse_preamble(text: str) -> tuple[float, float, float, float]:
    """Return (x increment, y increment, y origin, y reference) from the waveform preamble."""
    fields = text.strip().split(",")
    if len(fields) < 10:
        raise ProtocolError("short waveform preamble")
    try:
        return float(fields[4]), float(fields[7]), float(fields[8]), float(fields[9])
    except ValueError as exc:
        raise ProtocolError(f"bad waveform preamble: {text!r}") from exc


def _parse_block(raw: bytes) -> bytes:
    if raw[:1] != b"#" or not raw[1:2].isdigit():
        raise ProtocolError("bad block header")
    nd = int(raw[1:2])
    digits = raw[2 : 2 + nd]
    if not digits.isdigit():
        raise ProtocolError("bad block length")
    length = int(digits)
    body = raw[2 + nd : 2 + nd + length]
    if len(body) != length:
        raise ProtocolError("short block data")
    return body


def _read_channel(transport: Transport, channel: int, freq: float) -> _Record:
    transport.write(f":WAVeform:SOURce CHANnel{channel}")
    xinc, yinc, yorigin, yref = _parse_preamble(transport.query(CMD_PREAMBLE_QUERY))
    if yinc <= 0.0:
        raise ProtocolError(f"bad vertical increment on CH{channel}")
    body = _parse_block(transport.query_block(CMD_DATA_QUERY))
    volts = [(byte - yref) * yinc + yorigin for byte in body]
    amplitude, phase = _fit_sine(volts, xinc, freq)
    hole = any(byte == HOLE_CODE for byte in body)
    clipped = any(byte in (CLIP_LOW_CODE, CLIP_HIGH_CODE) for byte in body)
    return _Record(amplitude, phase, yinc, hole, clipped)


def _point_error(records: Sequence[_Record]) -> str | None:
    """FRA-CHK-10: the reason an error point is an error, in order: hole, clipped, too small.

    A zero or tiny fitted amplitude (including a flat line) is "too small", never a protocol fault.
    """
    if any(r.hole for r in records):
        return "hole"
    if any(r.clipped for r in records):
        return "clipped"
    if any(r.amplitude_v / r.lsb_v < MIN_AMPLITUDE_LSB for r in records):
        return "too small"
    return None


def _time_scale_s(freq: float) -> float:
    """FRA-CHK-11: seconds per division so that the screen holds CYCLES_ON_SCREEN cycles."""
    return (CYCLES_ON_SCREEN / freq) / SCREEN_DIVISIONS


def _setup(transport: Transport, amplitude: float) -> None:
    """FRA-CHK-11: scope and WaveGen setup, sent once before the first point."""
    transport.write(CMD_CLEAR)
    for channel in (1, 2):
        transport.write(f":CHANnel{channel}:PROBe {PROBE_RATIO!r}")
        transport.write(f":CHANnel{channel}:COUPling DC")
        transport.write(f":CHANnel{channel}:OFFSet 0.0")
        transport.write(f":CHANnel{channel}:SCALe {amplitude / VERTICAL_DIVISIONS!r}")
    transport.write(CMD_FUNCTION_SINE)
    transport.write(CMD_LOAD_HIGH_Z)
    transport.write(CMD_WAVEGEN_OFFSET)
    transport.write(f":WGEN:VOLTage {amplitude!r}")
    transport.write(CMD_TRIGGER_MODE)
    transport.write(CMD_TRIGGER_SOURCE)
    transport.write(CMD_ACQUIRE_TYPE)
    transport.write(CMD_WAVEFORM_BYTE)
    transport.write(CMD_WAVEFORM_UNSIGNED)
    transport.write(CMD_POINTS_MODE)
    transport.write(CMD_POINTS_COUNT)
    transport.write(CMD_OUTPUT_ON)


def _switch_off(transport: Transport, body_done: bool) -> None:
    """FRA-CHK-12: output off, then wait for the instrument to confirm before the caller closes.

    When the check body already failed, a failed confirmation must not hide that original error.
    """
    transport.write(CMD_OUTPUT_OFF)
    try:
        reply = transport.query(CMD_OPC_QUERY)
        if reply.strip() != "1":
            raise ProtocolError(f"output off not confirmed: {reply!r}")
    except (OSError, ProtocolError) as exc:
        if body_done:
            raise
        print(f"WaveGen output-off not confirmed: {exc}", file=sys.stderr)


def _drain_errors(transport: Transport) -> list[str]:
    found: list[str] = []
    for _ in range(MAX_ERROR_READS):
        reply = transport.query(CMD_ERROR_QUERY).strip()
        try:
            code = int(reply.split(",", 1)[0])
        except ValueError:
            code = -1
        if code == 0:
            return found
        found.append(reply)
    found.append(f"error queue still not empty after {MAX_ERROR_READS} reads")
    return found


def run_through_check(
    transport: Transport,
    frequencies: Sequence[float],
    *,
    amplitude: float = DEFAULT_AMPLITUDE_VPP,
    gain_tol_db: float = DEFAULT_GAIN_TOL_DB,
    phase_tol_deg: float = DEFAULT_PHASE_TOL_DEG,
) -> ThroughResult:
    """Measure gain and phase at each frequency and judge them against the tolerances.

    The WaveGen output is switched off as the last command on every path, including exceptions.
    """
    if not frequencies:
        raise ValueError("at least one frequency is required")
    points: list[Point] = []
    errors: list[str] = []
    body_done = False
    try:
        _setup(transport, amplitude)
        for freq in frequencies:
            transport.write(f":WGEN:FREQuency {float(freq)!r}")
            transport.write(f":TIMebase:SCALe {_time_scale_s(float(freq))!r}")
            transport.write(CMD_DIGITIZE)
            rec_in = _read_channel(transport, 1, freq)
            rec_out = _read_channel(transport, 2, freq)
            error = _point_error((rec_in, rec_out))
            if rec_in.amplitude_v > 0.0:
                amp_in, amp_out = rec_in.amplitude_v, rec_out.amplitude_v
                gain_db = 20.0 * math.log10(amp_out / amp_in) if amp_out > 0.0 else float("-inf")
                phase_deg = wrap_phase_deg(math.degrees(rec_out.phase_rad - rec_in.phase_rad))
            else:
                # no CH1 signal (a flat line): the point is "too small"; gain and phase are not defined
                gain_db = float("nan")
                phase_deg = float("nan")
            in_tolerance = abs(gain_db) <= gain_tol_db and abs(phase_deg) <= phase_tol_deg
            passed = error is None and in_tolerance
            points.append(Point(float(freq), gain_db, phase_deg, passed, error))
        errors = _drain_errors(transport)
        body_done = True
    finally:
        _switch_off(transport, body_done)
    verdict = all(p.passed for p in points) and not errors
    return ThroughResult(passed=verdict, points=points, instrument_errors=errors)


def _positive_float(text: str) -> float:
    try:
        value = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a number: {text!r}") from None
    if not math.isfinite(value) or value <= 0.0:
        raise argparse.ArgumentTypeError(f"must be a positive number: {text!r}")
    return value


def _nonnegative_float(text: str) -> float:
    try:
        value = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a number: {text!r}") from None
    if not math.isfinite(value) or value < 0.0:
        raise argparse.ArgumentTypeError(f"must be zero or more: {text!r}")
    return value


def _frequency_list(text: str) -> list[float]:
    parts = [p.strip() for p in text.split(",") if p.strip()]
    if not parts:
        raise argparse.ArgumentTypeError("give at least one frequency")
    return [_positive_float(p) for p in parts]


def _port(text: str) -> int:
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a port number: {text!r}") from None
    if not 1 <= value <= 65535:
        raise argparse.ArgumentTypeError(f"port out of range: {text!r}")
    return value


def parse_args(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="fra-bench-through",
        description="Check that a WaveGen -> CH1 / CH2 through path is flat within tolerance.",
    )
    parser.add_argument("host", help="scope host name or address")
    parser.add_argument("--source", default=None, help="local address to bind the connection to")
    parser.add_argument("--port", type=_port, default=DEFAULT_PORT, help="SCPI port (default 5025)")
    parser.add_argument("--amplitude", type=_positive_float, default=DEFAULT_AMPLITUDE_VPP,
                        help="WaveGen amplitude in Vpp (default 1.0)")
    parser.add_argument("--frequencies", type=_frequency_list,
                        default=list(DEFAULT_FREQUENCIES),
                        help="comma-separated stimulus frequencies in Hz")
    parser.add_argument("--gain-tol-db", type=_nonnegative_float, default=DEFAULT_GAIN_TOL_DB,
                        help="gain tolerance in dB (default 0.1)")
    parser.add_argument("--phase-tol-deg", type=_nonnegative_float, default=DEFAULT_PHASE_TOL_DEG,
                        help="phase tolerance in degrees (default 0.5)")
    return parser.parse_args(list(argv))


def _report(result: ThroughResult) -> None:
    print("freq_Hz     gain_dB   phase_deg  result")
    for p in result.points:
        if p.error is not None:
            label = f"ERROR ({p.error})"
        else:
            label = "PASS" if p.passed else "FAIL"
        print(f"{p.frequency_hz:<10g}  {p.gain_db:+8.3f}  {p.phase_deg:+9.3f}  {label}")
    for err in result.instrument_errors:
        print(f"instrument error: {err}")
    print("THROUGH CHECK PASS" if result.passed else "THROUGH CHECK FAIL")


def main(
    argv: Sequence[str] | None = None,
    *,
    connect: Callable[[str, int, str | None], Transport] | None = None,
) -> int:
    """Exit 0 when the through check passes, 1 when it fails, 2 on usage or connection error."""
    try:
        ns = parse_args(sys.argv[1:] if argv is None else list(argv))
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else 2

    open_transport = connect if connect is not None else _default_connect
    try:
        transport = open_transport(ns.host, ns.port, ns.source)
    except OSError as exc:
        print(f"cannot connect to {ns.host}:{ns.port}: {exc}", file=sys.stderr)
        return 2

    try:
        result = run_through_check(
            transport,
            ns.frequencies,
            amplitude=ns.amplitude,
            gain_tol_db=ns.gain_tol_db,
            phase_tol_deg=ns.phase_tol_deg,
        )
    except KeyboardInterrupt:
        print("interrupted; WaveGen output switched off", file=sys.stderr)
        return 2
    except (OSError, ProtocolError) as exc:
        print(f"instrument error: {exc}", file=sys.stderr)
        return 2
    finally:
        transport.close()

    _report(result)
    return 0 if result.passed else 1


if __name__ == "__main__":
    sys.exit(main())
