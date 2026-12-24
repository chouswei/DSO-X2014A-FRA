"""Shared helpers for the simulator tests (T3).

PUBLIC API THE SIMULATOR MUST IMPLEMENT (module ``fra.sim``, package ``src/fra/sim/``)
===================================================================================

``fra.sim`` exports:

* ``SimInstrument(**params)``  the simulated DSO-X 2014A + WaveGen + device under test (DUT).
  Keyword-only parameters, all optional:

  - ``dut``               a DUT object (below); default ``RcDut()``
  - ``noise_vrms``        Gaussian noise added to each channel in volts rms; default 0.0
  - ``seed``              noise seed (same seed, same record); default 1
  - ``memory_depth``      most points one record holds; default 100_000
  - ``sample_rate_max``   fastest sample rate in Sa/s; default 2e9
  - ``freq_offset_hz``    WaveGen read-back minus requested frequency; default 0.0
  - ``channel_dt_s``      CH2 lags CH1 by this time (hardware skew); default 0.0
  - ``probe_physical``    {channel: ratio}; a physical x10 probe on a channel makes it read 1/10
                          of the signal whatever the :PROBe command says; default {1: 1.0, 2: 1.0}
  - ``table``             SCPI command table to read; default ``fra.contracts.scpi_table.SCPI_TABLE``
  - ``host`` / ``port``   TCP bind; defaults "127.0.0.1" and 0 (ephemeral)

  In-process path (no socket), same state as the TCP path:

  - ``write(text) -> None``        a command, no reply
  - ``query(text) -> str``         a text or number reply with the terminator stripped
  - ``query_block(text) -> bytes`` the raw reply of a block query: ``#<n><len><data>\\n``
  - ``command_log -> list[str]``   every command or query text received, in order, stripped
  - ``command_ids -> list[str | None]``  the table id of each logged command (None = unknown)
  - ``output_is_on() -> bool``     the WaveGen output state
  - ``wgen -> WaveGenState``       frozen snapshot: ``output_on, function, frequency_hz``
                                   (requested), ``actual_frequency_hz``, ``amplitude_vpp``,
                                   ``offset_v``, ``load``
  - ``dut`` (settable attribute), ``freq_offset_hz``, ``channel_dt_s``, ``noise_vrms`` (settable)
  - ``start() -> None`` / ``stop() -> None``  TCP server on a thread; ``host``, ``port`` after start
  - ``inject_delay(command_id, seconds, times=1)``       reply is late
  - ``inject_no_reply(command_id, times=1)``             the command is done, no reply is sent
  - ``inject_drop_connection(command_id, times=1)``      the socket closes instead of replying
  - ``inject_error(command_id, code=-200, message="Execution error", times=1)``
        the command is NOT applied; the error goes to the error queue
  - ``inject_ignore_output_off(times=1)``                the output-off command is silently dropped
  - ``inject_clip_record(channel, times=1)``             the next record of that channel is clipped
  - ``inject_hole_record(channel, times=1)``             SCOPEFIX-2: the next record(s) of that channel
                          carry byte-0 samples (a hole); ValueError for a channel other than 1 or 2
  - ``idn_vendor``        SCOPEFIX-2 constructor keyword, first ``*IDN?`` field,
                          default "AGILENT TECHNOLOGIES"
  - ``probe_ratio(ch)``, ``vertical_scale(ch)``, ``channel_is_on(ch)``  SCOPEFIX-2 read-only observers
                          (``*RST`` gives 10.0, 5.0 V/div, CH1 on, CH2 off; WaveGen ONEM, 0.5 Vpp)
  - ``:WAVeform:POINts`` is validated in normal mode (100, 250, 500, 1000); ``:ACQuire:SRATe?`` is the
                          ADC rate (1e9, capped by ``sample_rate_max``), not the record rate
    ``times=None`` means every time. In-process, no_reply raises ``TimeoutError`` and
    drop_connection raises ``ConnectionError`` (from ``query``/``query_block`` and from ``write``).
* ``running_sim(**params)``  pytest-free context manager: a started ``SimInstrument``; on exit
  stopped and its thread joined.
* DUT classes (each has ``response(f_hz) -> complex``, the voltage transfer ch2/ch1):
  ``RcDut(r=1000.0, c=100e-9)``  first-order RC low pass, ``ThroughDut()``  gain 1, phase 0,
  ``LinearDut(gain_db=0.0, phase_deg=0.0)``  constants or callables of f in Hz.
  ``r`` and ``c`` of an ``RcDut`` are settable attributes.

Behaviour fixed by these tests (the table spells the commands; the sim reads the table):

* Command matching is case-insensitive and accepts the long and the short SCPI spelling.
* The error queue (``:SYSTem:ERRor?``) is FIFO; an empty queue replies ``+0,"No error"``; an
  unknown command queues ``-113,"Undefined header"`` (no reply; in-process ``query`` returns "");
  a bad parameter queues ``-224,"Illegal parameter value"``; ``*CLS`` and ``*RST`` handling below.
* ``*RST`` resets instrument state (output off, defaults) but keeps the command log.
* Waveform records are taken at ``:DIGitize`` and ``:SINGle``. ``:WAVeform:DATA?`` before any
  record replies the empty block ``#10\\n`` and queues ``-230,"Data corrupt or stale"``.
* Preamble: ``format,type,points,count,xinc,xorigin,xref,yinc,yorigin,yref``;
  volts = (byte - yref) * yinc + yorigin; time = (k - xref) * xinc + xorigin.
  8 bit: bytes 0..255, 32 counts per vertical division, 8 divisions, clipped at codes 1 and 255 (FRA-ACQ-06);
  code 0 is a hole, never a clip (FRA-ACQ-05).
* Record points = min(``:WAVeform:POINts``, memory_depth) (default 1000); sample rate =
  min(sample_rate_max, points / (10 * timebase scale)); ``:ACQuire:SRATe?`` reports it,
  ``:ACQuire:POINts?`` reports memory_depth; xinc = 1 / sample rate.
* WaveGen: sine only; ``:WGEN:FREQuency?`` replies requested + freq_offset_hz.
  Output off: CH1 carries no signal (noise only). CH1 = WaveGen output, CH2 = DUT output.
* ``channel_dt_s``: CH2 phase = DUT phase - 360 * f * dt.
"""
from __future__ import annotations

import importlib
import math
import socket
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from typing import Any

from fra.contracts.scpi_table import SCPI_TABLE


def sim_api() -> Any:
    """The fra.sim module; imported lazily so every test fails on its own while it is missing."""
    return importlib.import_module("fra.sim")


def make_sim(**params: Any) -> Any:
    return sim_api().SimInstrument(**params)


@contextmanager
def running(**params: Any) -> Iterator[Any]:
    with sim_api().running_sim(**params) as sim:
        yield sim


def cmd(command_id: str, **values: object) -> str:
    return SCPI_TABLE[command_id].command(**values)


def to_volts_and_xinc(sim: Any, channel: int) -> tuple[list[float], float, int]:
    """Read one channel through the in-process path; returns (volts, xinc, declared points)."""
    sim.write(cmd("waveformSource", channel=channel))
    pre = sim.query(cmd("waveformPreamble")).split(",")
    assert len(pre) == 10, pre
    points, xinc = int(pre[2]), float(pre[4])
    yinc, yorigin, yref = float(pre[7]), float(pre[8]), float(pre[9])
    payload = decode_block(sim.query_block(cmd("waveformData")))
    assert len(payload) == points
    return [(b - yref) * yinc + yorigin for b in payload], xinc, points


def decode_block(raw: bytes) -> bytes:
    """Strict IEEE 488.2 definite-length block: #<n><len><data>\\n, nothing else."""
    assert raw[:1] == b"#", raw[:20]
    ndig = int(raw[1:2])
    assert ndig >= 1
    length = int(raw[2:2 + ndig])
    payload = raw[2 + ndig:2 + ndig + length]
    assert len(payload) == length, "block shorter than its header says"
    assert raw[2 + ndig + length:] == b"\n", "block must end with exactly one terminator"
    return payload


def fit_sine(volts: list[float], dt: float, f: float) -> tuple[float, float]:
    """Least squares a*cos + b*sin + c at known f; returns (amplitude V, phase deg of cos form)."""
    w = 2 * math.pi * f
    rows = [(math.cos(w * k * dt), math.sin(w * k * dt), 1.0) for k in range(len(volts))]
    ata = [[sum(r[i] * r[j] for r in rows) for j in range(3)] for i in range(3)]
    atb = [sum(r[i] * v for r, v in zip(rows, volts, strict=True)) for i in range(3)]
    sol = _solve3(ata, atb)
    return math.hypot(sol[0], sol[1]), -math.degrees(math.atan2(sol[1], sol[0]))


def _solve3(a: list[list[float]], b: list[float]) -> list[float]:
    n = 3
    m = [row[:] + [b[i]] for i, row in enumerate(a)]
    for i in range(n):
        p = max(range(i, n), key=lambda r: abs(m[r][i]))
        m[i], m[p] = m[p], m[i]
        for r in range(n):
            if r != i:
                k = m[r][i] / m[i][i]
                m[r] = [x - k * y for x, y in zip(m[r], m[i], strict=True)]
    return [m[i][n] / m[i][i] for i in range(n)]


def stimulate(sim: Any, f: float, vpp: float = 2.0, scale: float = 0.3, cycles: int = 8,
              points: int = 1000) -> None:
    """Typical sweep step on the in-process path: WaveGen on, scales set, one acquisition."""
    sim.write(cmd("wgenFunctionSine"))
    sim.write(cmd("wgenFrequencySet", frequency=f))
    sim.write(cmd("wgenAmplitudeSet", amplitude=vpp))
    sim.write(cmd("wgenOutputSet", state="ON"))
    for ch in (1, 2):
        sim.write(cmd("channelScaleSet", channel=ch, scale=scale))
    sim.write(cmd("timebaseScaleSet", scale=cycles / (10.0 * f)))
    sim.write(cmd("waveformPoints", count=points))
    sim.write(cmd("digitize", ch_a=1, ch_b=2))


def measure(sim: Any, f: float, **kw: Any) -> tuple[float, float]:
    """(gain dB, phase deg) of CH2 relative to CH1 from one acquisition."""
    stimulate(sim, f, **kw)
    v1, dt, _ = to_volts_and_xinc(sim, 1)
    v2, dt2, _ = to_volts_and_xinc(sim, 2)
    assert dt == dt2
    a1, p1 = fit_sine(v1, dt, f)
    a2, p2 = fit_sine(v2, dt, f)
    return 20 * math.log10(a2 / a1), (p2 - p1 + 180.0) % 360.0 - 180.0


def error_queue(sim: Any) -> list[str]:
    """Drain :SYSTem:ERRor? until the empty reply; returns the entries before it."""
    out: list[str] = []
    for _ in range(20):
        r = sim.query(cmd("errorQuery"))
        if r.startswith("+0,") or r.startswith("0,"):
            return out
        out.append(r)
    raise AssertionError("error queue does not drain")


class RawClient:
    """A raw socket client, as the link worker will be: newline terminated text, block by length."""

    def __init__(self, host: str, port: int, timeout: float = 2.0) -> None:
        self.sock = socket.create_connection((host, port), timeout=timeout)
        self.sock.settimeout(timeout)
        self._buf = b""

    def send(self, text: str, eol: str = "\n") -> None:
        self.sock.sendall((text + eol).encode("ascii"))

    def _fill(self) -> None:
        chunk = self.sock.recv(65536)
        if not chunk:
            raise ConnectionError("closed by peer")
        self._buf += chunk

    def readline(self) -> str:
        while b"\n" not in self._buf:
            self._fill()
        line, self._buf = self._buf.split(b"\n", 1)
        return line.decode("ascii")

    def read_block(self) -> bytes:
        """Read a whole block by its declared length (the payload may contain 0x0A)."""
        while len(self._buf) < 2:
            self._fill()
        assert self._buf[:1] == b"#"
        ndig = int(self._buf[1:2])
        while len(self._buf) < 2 + ndig:
            self._fill()
        length = int(self._buf[2:2 + ndig])
        total = 2 + ndig + length + 1
        while len(self._buf) < total:
            self._fill()
        raw, self._buf = self._buf[:total], self._buf[total:]
        return raw

    def query(self, text: str) -> str:
        self.send(text)
        return self.readline()

    def close(self) -> None:
        self.sock.close()


def sample_values(command_id: str) -> Mapping[str, object]:
    base: dict[str, object] = {
        "frequency": 1000.0, "amplitude": 1.0, "offset": 0.0, "load": "FIFTy", "state": "ON",
        "channel": 1, "ratio": 1, "scale": 0.5, "level": 0.0, "ch_a": 1, "ch_b": 2, "count": 1000,
        "source": "CHANnel1",
    }
    modes = {"channelCouplingSet": "DC", "triggerModeSet": "EDGE", "waveformPointsMode": "RAW"}
    values = {k: base[k] for k in SCPI_TABLE[command_id].params if k != "mode"}
    if "mode" in SCPI_TABLE[command_id].params:
        values["mode"] = modes[command_id]
    return values
