"""Shared helpers for the T5 tests (stimulus and acquisition, red-first).

PUBLIC API THE PERFORMER MUST IMPLEMENT (package ``fra.instrument``, source in ``src/fra/instrument/``)
=======================================================================================================

Desk parts: ``Software::WaveGenControl`` and ``Software::ScopeAcquisition``. Ports and items are the
ones of ``fra.contracts`` (``WaveGenPort``, ``AcquirePort``, ``LinkService``); nothing in
``src/fra/contracts`` changes. Every SCPI string comes from ``fra.contracts.scpi_table.SCPI_TABLE``
(no command literal in ``fra.instrument``). Every call runs on the one worker thread.

``fra.instrument.wavegen``  (re-exported by ``fra.instrument``)

* ``WaveGenControl(link, limits)``  implements ``WaveGenPort``.
    - ``link``    a ``LinkService`` (``exchange(ScpiCommand) -> ScpiReply``).
    - ``limits``  an ``InstrumentLimits``: the amplitude pair is the one of the load the caller
                  will use (Vpp); unset waveGenAmplitudeMax or dutMaxInput refuses (no default);
                  unset waveGenSineMin/Max or an unset impedance leaves that one check unchecked.
    - ``apply(StimulusSetting) -> OutputReply``  (FRA-STIM-01, -02, -08)
        Checks the setting against ``limits`` FIRST; a refusal returns
        ``OutputReply(result=SetOutputResult.refused)`` and sends NO SCPI at all. Otherwise it
        sends, in this order: sine function, the amplitude (Vpp as given), the offset, the load,
        the frequency, a frequency read-back query, and last the output state (on or off).
        Returns ``OutputReply(result=applied, actualFrequency=<read-back>)``. When the read-back
        fails (timeout, dead link) the reply is NOT applied (``timedOut`` or ``linkDead``) and
        ``actualFrequency`` is None: the requested value is never put in its place.

``fra.instrument.acquisition``  (re-exported by ``fra.instrument``)

* ``ScopeAcquisition(link, settings)``  implements ``AcquirePort``.
    - ``settings``  a ``fra.settings.Settings``; the acquisition reads ``minCycles`` (N),
                    ``minPointsPerCycle`` (P), ``sampleRateMax``, ``memoryDepth``,
                    ``inputAmplitudeFloor`` and ``fitResidualLimit``. Unset N, P, sampleRateMax or
                    memoryDepth refuses the point (no default).
    - ``acquire(AcquireRequest) -> (MeasurementPoint | None, AcquireFault | None)``
        clean point -> ``(point, None)``; clipped record -> ``(point with clipped=True,
        AcquireFault(clipped))``; hole record, failed transfer, dead or timed out link ->
        ``(None, AcquireFault(acquisitionFailed))`` (never raises; the link itself raises the
        ``fra.link.errors.LinkError`` family - ShortBlockError, MalformedBlockError,
        BlockTimeoutError - on a broken waveform block, and the acquisition converts those);
        sampling rule not met or unset -> ``(None, AcquireFault(samplingRefused))``, no acquisition SCPI sent.
        One call makes ``request.averages`` acquisitions and NO retry: the sweep engine (T6)
        retries a failed point and raises retryLimitReached (FRA-ACQ-05 text).
    - ``mark_reset()``  tells the object the scope was reset (``*RST``); the next ``acquire``
                    sends the acquire-mode setup again (FRA-ACQ-12 "after any reset").

``fra.instrument.sampling``
* ``NORMAL_POINTS = (100, 250, 500, 1000)``  the record lengths of the NORMal points mode
  (DsoX2014AScope constraint normalPoints; other points modes are od02, not coded).
* ``SamplingPlan(nSamples: int, fs: float)``  frozen, keyword-only dataclass.
* ``plan_sampling(frequency, *, min_cycles, min_points_per_cycle, sample_rate_max, memory_depth)
  -> SamplingPlan | None``  (FRA-ACQ-09). Any of the four limits None -> None. Else a plan with
  ``nSamples`` in NORMAL_POINTS, ``nSamples <= memory_depth``, ``fs <= sample_rate_max``,
  ``nSamples * f / fs >= min_cycles`` and ``fs / f >= min_points_per_cycle``; None when no plan fits.

``fra.instrument.records``
* ``Preamble``  frozen dataclass: ``points, xincrement, xorigin, xreference, yincrement, yorigin,
  yreference`` (floats; points int).  ``parse_preamble(text) -> Preamble`` reads the ten-field reply
  of ``:WAVeform:PREamble?`` (format,type,points,count,xinc,xorigin,xref,yinc,yorigin,yref);
  ``ValueError`` when it does not have ten numeric fields.
* ``decode_record(channel, preamble, data, *, actual_frequency=None) -> WaveformRecord``
  volts = (code - yreference) * yincrement + yorigin, from the PREAMBLE (nothing assumed);
  sampleInterval = xincrement; pointCount = len(data); yIncrement/yOrigin kept.
* ``RecordClass`` enum: ``clean``, ``clipped``, ``hole``.
* ``classify_codes(codes, *, word=False) -> RecordClass``  (FRA-ACQ-05, -06). Hole (0, or 0x0000 in
  WORD) is checked FIRST, then clipped: BYTE 0x01 or 0xFF, WORD 0x0100 or 0xFF00; exact codes only,
  no margin (2 and 254 are clean).

``fra.instrument.probe``
* ``probe_factor(ratio: ProbeRatio | None) -> float``  x1 -> 1.0, x10 -> 10.0, None -> 1.0
  (FRA-ACQ-10, -11: absent is x1, never an error, never x10).

PROVISIONAL VALUES (open owner or desk decisions; tests use these named constants and nothing else):
  od01 memory depth  -> PROVISIONAL_MEMORY_DEPTH      od02 points mode -> NORMal only
  od05 wait pattern  -> not tested (DIGitize or SINGle both accepted, see ACQUIRE_IDS)
  od06 settle time   -> not tested     od10 fs source -> preamble xincrement (the sim agrees with SRATe? here)
  N and P (owner)    -> PROVISIONAL_MIN_CYCLES, PROVISIONAL_MIN_POINTS_PER_CYCLE
  sample rate max    -> PROVISIONAL_SAMPLE_RATE_MAX (1 GSa/s per channel with CH1+CH2 on)
  amplitude floor / residual limit -> PROVISIONAL_INPUT_AMPLITUDE_FLOOR / PROVISIONAL_FIT_RESIDUAL_LIMIT
  WaveGen limits     -> test values only (WG_LIMITS_*)
"""
from __future__ import annotations

import math
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field

from fra.contracts import (
    AcquireRequest,
    InstrumentLimits,
    LinkEvent,
    OpenRequest,
    OpenResult,
    OutputLoad,
    ProbeRatio,
    ScpiCommand,
    ScpiReply,
    StimulusSetting,
)
from fra.contracts.scpi_table import SCPI_TABLE
from fra.link import InstrumentLink
from fra.settings import Settings
from fra.sim import RcDut, SimInstrument, running_sim

# ----- provisional values (listed in the module docstring) -----------------------------------
PROVISIONAL_MIN_CYCLES = 5
PROVISIONAL_MIN_POINTS_PER_CYCLE = 10
PROVISIONAL_SAMPLE_RATE_MAX = 1e9
PROVISIONAL_MEMORY_DEPTH = 1000
PROVISIONAL_INPUT_AMPLITUDE_FLOOR = 1e-3
PROVISIONAL_FIT_RESIDUAL_LIMIT = 0.05
COMMAND_TIMEOUT_S = 0.3
CONNECT_TIMEOUT_S = 2.0  # explicit on every open (keeper rule: never None)

WG_LIMITS_HIGHZ = (0.02, 5.0)  # Vpp, test values
WG_LIMITS_FIFTY = (0.01, 2.5)
WG_SINE_RANGE = (0.1, 20e6)  # Hz, test values

# The acquire step is one of these (od05 open: DIGitize or SINGle plus poll).
ACQUIRE_IDS = ("digitize", "acquireSingle")
TRANSFER_IDS = ("waveformSource", "waveformPreamble", "waveformData")


class NullEvents:
    """A LinkEventPort that keeps the events."""

    def __init__(self) -> None:
        self.events: list[LinkEvent] = []

    def on_link_event(self, evt: LinkEvent) -> None:
        self.events.append(evt)


def make_settings(**over: object) -> Settings:
    """Settings with the provisional sampling values; override or set None to leave one unset."""
    values: dict[str, object] = {
        "minCycles": PROVISIONAL_MIN_CYCLES,
        "minPointsPerCycle": PROVISIONAL_MIN_POINTS_PER_CYCLE,
        "sampleRateMax": PROVISIONAL_SAMPLE_RATE_MAX,
        "memoryDepth": PROVISIONAL_MEMORY_DEPTH,
        "inputAmplitudeFloor": PROVISIONAL_INPUT_AMPLITUDE_FLOOR,
        "fitResidualLimit": PROVISIONAL_FIT_RESIDUAL_LIMIT,
    }
    values.update(over)
    return Settings(**values)  # type: ignore[arg-type]


def make_limits(load: OutputLoad = OutputLoad.highImpedance, **over: object) -> InstrumentLimits:
    lo, hi = WG_LIMITS_HIGHZ if load is OutputLoad.highImpedance else WG_LIMITS_FIFTY
    values: dict[str, object] = {
        "waveGenAmplitudeMin": lo,
        "waveGenAmplitudeMax": hi,
        "waveGenSineMin": WG_SINE_RANGE[0],
        "waveGenSineMax": WG_SINE_RANGE[1],
        "analogChannels": 2,
        "dutMaxInput": 10.0,
    }
    values.update(over)
    return InstrumentLimits(**values)  # type: ignore[arg-type]


@dataclass
class Bench:
    """A running simulator, an open link to it and the log position after the open."""

    sim: SimInstrument
    link: InstrumentLink
    events: NullEvents
    baseline: int = field(default=0)

    def ids(self) -> list[str | None]:
        """Table ids of every command sent after the link open (*CLS excluded)."""
        return self.sim.command_ids[self.baseline:]

    def log(self) -> list[str]:
        return self.sim.command_log[self.baseline:]


@contextmanager
def bench(**sim_params: object) -> Iterator[Bench]:
    """Loopback simulator plus an open InstrumentLink (explicit connect timeout)."""
    with running_sim(**sim_params) as sim:
        events = NullEvents()
        link = InstrumentLink(events, command_timeout=COMMAND_TIMEOUT_S)
        reply = link.open(OpenRequest(hostAddress=sim.host, tcpPort=sim.port, timeout=CONNECT_TIMEOUT_S))
        assert reply.result is OpenResult.opened
        b = Bench(sim=sim, link=link, events=events)
        # sync: the *CLS of the open (FRA-LINK-03) is logged by the server thread, so one *OPC?
        # round trip makes sure it is in the log before the baseline is taken
        sync = link.exchange(ScpiCommand(text=SCPI_TABLE["operationComplete"].command(), expectsReply=True,
                                         suppressTimeoutEvent=False))
        assert sync.ok
        b.baseline = len(sim.command_log)
        try:
            yield b
        finally:
            from fra.contracts import CloseRequest

            link.close(CloseRequest(orderly=True))


def drive_stimulus(sim: SimInstrument, frequency: float, vpp: float = 2.0) -> None:
    """Put the sim's WaveGen on without T5 code (table strings only), so acquisition tests stand alone."""
    t = SCPI_TABLE
    sim.write(t["wgenFrequencySet"].render(frequency=frequency))
    sim.write(t["wgenAmplitudeSet"].render(amplitude=vpp))
    sim.write(t["wgenOutputSet"].render(state="ON"))


def request(
    frequency: float = 1000.0, *, inp: int = 1, out: int = 2, averages: int = 1, auto: bool = True,
    in_probe: ProbeRatio = ProbeRatio.x1, out_probe: ProbeRatio = ProbeRatio.x1,
    actual: float | None = None,
) -> AcquireRequest:
    return AcquireRequest(
        inputChannel=inp, outputChannel=out, inputProbe=in_probe, outputProbe=out_probe,
        frequency=frequency, averages=averages, autoScale=auto, actualFrequency=actual,
    )


def stimulus(frequency: float = 1000.0, *, amplitude: float = 2.0, offset: float = 0.0,
             load: OutputLoad = OutputLoad.highImpedance, on: bool = True) -> StimulusSetting:
    return StimulusSetting(frequency=frequency, amplitude=amplitude, offset=offset, outputLoad=load,
                           outputOn=on)


def expected_gain_phase(f_hz: float, dut: RcDut | None = None) -> tuple[float, float]:
    h = (dut or RcDut()).response(f_hz)
    return 20.0 * math.log10(abs(h)), math.degrees(math.atan2(h.imag, h.real))


def acquire_ids(ids: list[str | None]) -> list[str | None]:
    return [i for i in ids if i in ACQUIRE_IDS]


def numbers_after(log: list[str], prefix: str) -> list[float]:
    """The numeric argument of every logged command that starts with prefix (case-insensitive)."""
    return [float(t.split()[-1]) for t in log if t.upper().startswith(prefix.upper())]


# ----- scripted link: exact record bytes, no simulator ---------------------------------------
class ScriptedLink:
    """A LinkService that answers the waveform commands with records the test gives it.

    codes[ch] is the byte string a ``:WAVeform:DATA?`` returns for the channel selected by the last
    ``:WAVeform:SOURce``; preamble is the ten-field text. Every other command is accepted. Used where
    an exact code (1, 2, 254, 255, 0) must reach the acquisition, which the simulator cannot give.
    """

    def __init__(self, codes: dict[int, bytes], preamble: str) -> None:
        self.codes = codes
        self.preamble = preamble
        self.sent: list[str] = []
        self._source = 1

    def exchange(self, cmd: ScpiCommand) -> ScpiReply:
        self.sent.append(cmd.text)
        t = SCPI_TABLE
        if cmd.text.startswith(t["waveformSource"].template.split("{")[0]):
            self._source = int(cmd.text.rsplit("CHANnel", 1)[1])
        if not cmd.expectsReply:
            return ScpiReply(text="", ok=True)
        if cmd.text == t["waveformData"].command():
            return ScpiReply(data=self.codes[self._source], ok=True)
        if cmd.text == t["waveformPreamble"].command():
            return ScpiReply(text=self.preamble, ok=True)
        if cmd.text == t["wgenFrequencyQuery"].command():
            return ScpiReply(text="1000.0", ok=True)
        return ScpiReply(text="1", ok=True)


def sine_codes(points: int, cycles: float, peak_counts: float, yref: int = 128) -> bytes:
    """Bytes of a sine of the given peak in counts around yref (rounded, clamped to 0..255)."""
    return bytes(
        min(255, max(0, round(yref + peak_counts * math.cos(2 * math.pi * cycles * k / points))))
        for k in range(points)
    )


def preamble_text(points: int = 1000, xinc: float = 1e-5, yinc: float = 0.01, yorigin: float = 0.0,
                  yref: int = 128) -> str:
    return f"0,0,{points},1,{xinc!r},0,0,{yinc!r},{yorigin!r},{yref}"


# ----- lazy constructors: a missing module fails each test, not the collection of the suite ----
def make_wavegen(link, limits):  # type: ignore[no-untyped-def]
    from fra.instrument.wavegen import WaveGenControl

    return WaveGenControl(link, limits)


def make_acquisition(link, settings=None):  # type: ignore[no-untyped-def]
    from fra.instrument.acquisition import ScopeAcquisition

    return ScopeAcquisition(link, settings if settings is not None else make_settings())
