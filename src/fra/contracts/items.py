"""Items of FraModel::Items (desk dso-x2014a-fra@e23dc01) as frozen dataclasses.

Attribute names are the desk names. Quantities are plain floats in SI base
units: frequency in Hz, voltage in V, duration in s, resistance in ohm.
A desk multiplicity [0..1] is ``X | None`` with default None.

Code-side extras (not on the desk; offered to the owner as desk follow-ups):
- LinkEvent.identification: the identification string the worker reads on
  connect, so a facade client (the CLI identify command) gets it without SCPI.
- WaveformRecord.actualFrequency and MeasurementPoint.actualFrequency: the
  frequency read back from the instrument after setting it (FRA-SWP-13).
"""
from __future__ import annotations

import math
from dataclasses import InitVar, dataclass, field

from .enums import (
    AcquireFaultKind,
    CliCommand,
    CliExitCode,
    ExportOutcome,
    LinkEventKind,
    OpenResult,
    OutputLoad,
    ProbeRatio,
    SelfCheckResult,
    SetOutputResult,
    StartRefusal,
    SweepCommandCode,
    SweepFault,
    SweepStateName,
)


@dataclass(frozen=True, kw_only=True)
class ScpiCommand:
    """One SCPI command. suppressTimeoutEvent is true for the safe-off command:
    its timeout raises no timedOut link event (FRA-SAFE-07)."""

    text: str
    expectsReply: bool
    suppressTimeoutEvent: bool = False


@dataclass(frozen=True, kw_only=True)
class ScpiReply:
    text: str
    ok: bool


@dataclass(frozen=True, kw_only=True)
class AnalogWave:
    amplitude: float
    frequency: float


@dataclass(frozen=True, kw_only=True)
class InstrumentLimits:
    """Limits the start check needs (FRA-SWP-07, FRA-SWP-14). Every field is
    optional: an unset waveGenAmplitudeMax or dutMaxInput refuses the start
    (StartRefusal.refusedLimitsUnset; the check runs in the sweep engine).
    The amplitude pair is the one of the chosen output load (Vpp)."""

    waveGenAmplitudeMin: float | None = None
    waveGenAmplitudeMax: float | None = None
    waveGenSineMin: float | None = None
    waveGenSineMax: float | None = None
    analogChannels: int | None = None
    dutMaxInput: float | None = None
    sourceImpedance: float | None = None
    dutInputImpedance: float | None = None

    @property
    def wavegenAmplitudeMax(self) -> float | None:
        """Read-only alias of waveGenAmplitudeMax (the Settings spelling)."""
        return self.waveGenAmplitudeMax


@dataclass(frozen=True, kw_only=True)
class SweepConfig:
    """Sweep settings (FRA-SWP-06 range rules). Values not yet set (None) are
    unchecked; the rules hold for the values that are set. amplitude is Vpp at
    the output load given by outputLoad.

    Short keyword aliases are accepted by the constructor only: start, stop,
    points, settle, ch1, ch2 for startFrequency, stopFrequency, pointsPerDecade,
    settleTime, inputChannel, outputChannel. Raises ValueError when a rule
    (startBelowStop, countsAtLeastOne, settleNotNegative, channelsDiffer) fails.
    """

    startFrequency: float | None = None
    stopFrequency: float | None = None
    pointsPerDecade: int | None = None
    amplitude: float | None = None
    offset: float | None = None
    outputLoad: OutputLoad | None = None
    inputChannel: int | None = None
    outputChannel: int | None = None
    inputProbe: ProbeRatio = ProbeRatio.x1
    outputProbe: ProbeRatio = ProbeRatio.x1
    settleTime: float | None = None
    averages: int | None = None
    autoScale: bool | None = None
    hostAddress: str | None = None
    tcpPort: int | None = None
    limits: InstrumentLimits = field(default_factory=InstrumentLimits)

    start: InitVar[float | None] = None
    stop: InitVar[float | None] = None
    points: InitVar[int | None] = None
    settle: InitVar[float | None] = None
    ch1: InitVar[int | None] = None
    ch2: InitVar[int | None] = None

    def __post_init__(
        self,
        start: float | None,
        stop: float | None,
        points: int | None,
        settle: float | None,
        ch1: int | None,
        ch2: int | None,
    ) -> None:
        aliases = (
            ("startFrequency", start),
            ("stopFrequency", stop),
            ("pointsPerDecade", points),
            ("settleTime", settle),
            ("inputChannel", ch1),
            ("outputChannel", ch2),
        )
        for name, value in aliases:
            if value is None:
                continue
            if getattr(self, name) is not None:
                raise ValueError(f"{name} given twice (by name and by alias)")
            object.__setattr__(self, name, value)
        self._check()

    def _check(self) -> None:
        for name in ("startFrequency", "stopFrequency", "amplitude", "offset", "settleTime"):
            v = getattr(self, name)
            if v is not None and (isinstance(v, bool) or not math.isfinite(v)):
                raise ValueError(f"{name} must be a finite number")
        for name in ("pointsPerDecade", "averages", "inputChannel", "outputChannel", "tcpPort"):
            v = getattr(self, name)
            if v is not None and (isinstance(v, bool) or not isinstance(v, int)):
                raise ValueError(f"{name} must be an integer")
        s, e = self.startFrequency, self.stopFrequency
        if s is not None and e is not None and not s < e:
            raise ValueError("startBelowStop: startFrequency must be below stopFrequency")
        if self.pointsPerDecade is not None and self.pointsPerDecade < 1:
            raise ValueError("countsAtLeastOne: pointsPerDecade must be at least 1")
        if self.averages is not None and self.averages < 1:
            raise ValueError("countsAtLeastOne: averages must be at least 1")
        if self.settleTime is not None and self.settleTime < 0:
            raise ValueError("settleNotNegative: settleTime must not be negative")
        i, o = self.inputChannel, self.outputChannel
        if i is not None and o is not None and i == o:
            raise ValueError("channelsDiffer: inputChannel and outputChannel must differ")
        for name in ("inputChannel", "outputChannel"):
            ch = getattr(self, name)
            if ch is not None and ch < 1:
                raise ValueError(f"{name} must be a positive channel number")


@dataclass(frozen=True, kw_only=True)
class MeasurementPoint:
    """One averaged point, H = Vout / Vin (FRA-SWP-05, FRA-ANA-05). vinAmpl and
    voutAmpl are peak amplitudes. valid is false below the input amplitude
    floor (FRA-ANA-06) or above the residual limit (FRA-ANA-07). frequency is
    the requested frequency; actualFrequency (code-side extra) is the one read
    back from the instrument (FRA-SWP-13)."""

    frequency: float
    gainDb: float
    phaseDeg: float
    vinAmpl: float
    voutAmpl: float
    clipped: bool = False
    valid: bool = True
    fitResidual: float | None = None
    actualFrequency: float | None = None


@dataclass(frozen=True, kw_only=True)
class StimulusSetting:
    """amplitude is Vpp at the output load given by outputLoad."""

    frequency: float
    amplitude: float
    offset: float
    outputLoad: OutputLoad
    outputOn: bool


@dataclass(frozen=True, kw_only=True)
class OutputReply:
    result: SetOutputResult


@dataclass(frozen=True, kw_only=True)
class WaveformRecord:
    """One record of one channel, samples in volts after scaling. actualFrequency
    (code-side extra) is the stimulus frequency read back from the instrument,
    which the sine fit uses (FRA-SWP-13)."""

    channel: int
    sampleInterval: float | None = None
    pointCount: int | None = None
    yIncrement: float | None = None
    yOrigin: float | None = None
    samples: tuple[float, ...] = ()
    actualFrequency: float | None = None


@dataclass(frozen=True, kw_only=True)
class CsvLayout:
    """Layout of the exported CSV (FRA-EXP-03); defaults are the desk values."""

    headerRow: bool = True
    headerNames: str = "frequency_Hz,gain_dB,phase_deg,vin_V,vout_V,clipped,valid"
    delimiter: str = ","
    decimalMark: str = "."
    encoding: str = "UTF-8 without byte order mark"
    lineEnding: str = "CRLF"
    emptyForInvalid: bool = True


@dataclass(frozen=True, kw_only=True)
class AcquireRequest:
    """One request gives one averaged point (FRA-SWP-05). frequency is the
    requested frequency; each channel uses its own probe ratio (FRA-ACQ-10)."""

    inputChannel: int
    outputChannel: int
    inputProbe: ProbeRatio
    outputProbe: ProbeRatio
    frequency: float
    averages: int
    autoScale: bool


@dataclass(frozen=True, kw_only=True)
class AcquireFault:
    kind: AcquireFaultKind
    detail: str | None = None


@dataclass(frozen=True, kw_only=True)
class SkewCorrection:
    """Stored correction of one frequency from the through reference run
    (FRA-CHK-05), subtracted from every result (FRA-ANA-08)."""

    frequency: float
    gainDb: float
    phaseDeg: float


@dataclass(frozen=True, kw_only=True)
class OpenRequest:
    hostAddress: str
    tcpPort: int | None = None
    timeout: float | None = None


@dataclass(frozen=True, kw_only=True)
class OpenReply:
    result: OpenResult


@dataclass(frozen=True, kw_only=True)
class CloseRequest:
    orderly: bool


@dataclass(frozen=True, kw_only=True)
class LinkEvent:
    """Link event. identification (code-side extra) is set only on a connected
    event, by the worker, from the identification read on connect."""

    kind: LinkEventKind
    detail: str | None = None
    identification: str | None = None


@dataclass(frozen=True, kw_only=True)
class SweepCommand:
    """A front-end command; code maps 1:1 to a sweep controller event."""

    code: SweepCommandCode


@dataclass(frozen=True, kw_only=True)
class SweepStatus:
    """outputStateUnknown is true when the last output-off could not be
    delivered (linkDead or timedOut)."""

    stateName: SweepStateName
    outputStateUnknown: bool
    lastFault: SweepFault | None = None
    startRefusal: StartRefusal | None = None
    lastWarning: AcquireFaultKind | None = None
    pointIndex: int | None = None
    pointCount: int | None = None


@dataclass(frozen=True, kw_only=True)
class CliResult:
    """The one JSON object a CLI command writes to stdout (FRA-CLI-04)."""

    command: CliCommand
    ok: bool
    exitCode: CliExitCode
    startRefusal: StartRefusal | None = None
    lastFault: SweepFault | None = None
    outputStateUnknown: bool | None = None
    selfCheckResult: SelfCheckResult | None = None
    pointCount: int | None = None
    detail: str | None = None


@dataclass(frozen=True, kw_only=True)
class ExportRequest:
    path: str
    overwriteConfirmed: bool = False


@dataclass(frozen=True, kw_only=True)
class ExportReply:
    result: ExportOutcome
