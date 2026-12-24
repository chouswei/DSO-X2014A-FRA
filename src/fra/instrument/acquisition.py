"""ScopeAcquisition (desk Software::ScopeAcquisition): measure one point (FRA-ACQ-01, -03 to -12).

Implements ``AcquirePort``. One ``acquire`` call makes ``request.averages`` acquisitions and no retry:
the sweep engine retries a failed point (FRA-ACQ-05). Every SCPI string is rendered from
``SCPI_TABLE``. Averaging is done in software; the instrument stays in NORMal acquire type.
"""
from __future__ import annotations

import dataclasses
from collections.abc import Sequence

from fra.analysis import measure_point
from fra.contracts import (
    AcquireFault,
    AcquireFaultKind,
    AcquireRequest,
    LinkService,
    MeasurementPoint,
    ScpiCommand,
    ScpiReply,
    WaveformRecord,
)
from fra.contracts.scpi_table import SCPI_TABLE, ReplyKind
from fra.link import LinkError, LinkOwnerError
from fra.settings import Settings

from .probe import probe_factor
from .records import RecordClass, classify_codes, decode_record, parse_preamble
from .sampling import SamplingPlan, plan_sampling

# Named constants of the vertical-scale search (V per division at the scope input). Not owner
# decisions; they bound the search only.
INITIAL_SCALE_V = 1.0
MIN_SCALE_V = 1e-3
MAX_SCALE_V = 5.0
TARGET_DIVISIONS = 3.0  # a settled signal peaks at this many of the 4 divisions above the centre
SHRINK_BELOW_DIVISIONS = 1.0  # a first record peaking below this is re-acquired at a tighter scale
GROW_FACTOR = 2.0
MAX_RESCALES = 8
_HORIZONTAL_DIVISIONS = 10.0


class _Failed(Exception):
    """A step of the transfer did not complete; becomes acquisitionFailed."""


def _cmd(entry_id: str, **values: object) -> ScpiCommand:
    entry = SCPI_TABLE[entry_id]
    return ScpiCommand(text=entry.command(**values), expectsReply=entry.reply_kind is not ReplyKind.none)


def _number(value: float) -> str:
    return repr(float(value))


@dataclasses.dataclass
class _Pass:
    records: dict[int, WaveformRecord]
    classes: dict[int, RecordClass]


class ScopeAcquisition:
    def __init__(self, link: LinkService, settings: Settings) -> None:
        self._link = link
        self._settings = settings
        self._setup_done = False
        self._probe_done = False
        self._scales: dict[int, float] = {}

    def mark_reset(self) -> None:
        """The scope was reset (*RST): send the setup and probe hold again, forget the scales."""
        self._setup_done = False
        self._probe_done = False
        self._scales.clear()

    # ----- AcquirePort ------------------------------------------------------------------
    def acquire(
        self, request: AcquireRequest
    ) -> tuple[MeasurementPoint | None, AcquireFault | None]:
        s = self._settings
        plan = plan_sampling(
            request.actualFrequency if request.actualFrequency is not None else request.frequency,
            min_cycles=s.minCycles,
            min_points_per_cycle=s.minPointsPerCycle,
            sample_rate_max=s.sampleRateMax,
            memory_depth=s.memoryDepth,
        )
        if plan is None:
            return None, AcquireFault(kind=AcquireFaultKind.samplingRefused,
                                      detail="sampling rule not met or a sampling limit is unset")
        if s.inputAmplitudeFloor is None or s.fitResidualLimit is None:
            return None, AcquireFault(kind=AcquireFaultKind.acquisitionFailed,
                                      detail="inputAmplitudeFloor or fitResidualLimit is unset")
        try:
            return self._measure(request, plan)
        except LinkOwnerError:
            raise
        except (_Failed, LinkError, ValueError) as exc:
            detail = str(exc) or type(exc).__name__
            return None, AcquireFault(kind=AcquireFaultKind.acquisitionFailed, detail=detail)

    # ----- one point --------------------------------------------------------------------
    def _measure(
        self, req: AcquireRequest, plan: SamplingPlan
    ) -> tuple[MeasurementPoint | None, AcquireFault | None]:
        s = self._settings
        assert s.inputAmplitudeFloor is not None and s.fitResidualLimit is not None
        if req.averages < 1:
            raise _Failed("averages must be at least 1")
        chans = (req.inputChannel, req.outputChannel)
        factors = {req.inputChannel: probe_factor(req.inputProbe),
                   req.outputChannel: probe_factor(req.outputProbe)}
        self._setup()
        self._setup_probes(chans)
        self._send(_cmd("timebaseScaleSet",
                        scale=_number(plan.nSamples / (_HORIZONTAL_DIVISIONS * plan.fs))))
        self._send(_cmd("waveformPoints", count=plan.nSamples))
        for ch in chans:
            self._scales.setdefault(ch, INITIAL_SCALE_V)
            self._send_scale(ch)

        ins: list[WaveformRecord] = []
        outs: list[WaveformRecord] = []
        clipped_any = False
        rescales = 0
        shrunk = False
        while len(ins) < req.averages:
            one = self._one_pass(chans, req.actualFrequency)
            if RecordClass.hole in one.classes.values():
                raise _Failed("record with a hole (code 0)")
            clipped = [ch for ch in chans if one.classes[ch] is RecordClass.clipped]
            if req.autoScale and rescales < MAX_RESCALES:
                if clipped:
                    if self._grow(clipped):
                        rescales += 1
                        continue
                elif not ins and not shrunk and self._shrink(chans, one):
                    shrunk = True
                    rescales += 1
                    continue
            clipped_any = clipped_any or bool(clipped)
            ins.append(self._scaled(one.records[req.inputChannel], factors[req.inputChannel]))
            outs.append(self._scaled(one.records[req.outputChannel], factors[req.outputChannel]))
            last = one
        if req.autoScale and not clipped_any:
            for ch in chans:  # the next point starts near the settled scale (sent with its setup)
                self._scales[ch] = self._target_scale(last.records[ch], self._scales[ch])
        point = measure_point(
            ins, outs, frequency=req.frequency,
            input_amplitude_floor=s.inputAmplitudeFloor, fit_residual_limit=s.fitResidualLimit,
            clipped=clipped_any,
        )
        if clipped_any:
            return point, AcquireFault(kind=AcquireFaultKind.clipped)
        return point, None

    # ----- steps ------------------------------------------------------------------------
    def _send(self, cmd: ScpiCommand) -> ScpiReply:
        reply = self._link.exchange(cmd)
        if not reply.ok:
            raise _Failed(f"no good reply to {cmd.text.split()[0]}")
        return reply

    def _setup(self) -> None:
        if self._setup_done:
            return
        for entry_id in ("acquireTypeSet", "waveformUnsignedSet", "waveformFormatByte"):
            self._send(_cmd(entry_id))
        self._setup_done = True

    def _setup_probes(self, chans: tuple[int, int]) -> None:
        """FRA-ACQ-13: probe ratio 1 on each channel in use, once per setup (never another ratio)."""
        if self._probe_done:
            return
        for ch in chans:
            self._send(_cmd("channelProbeSet", channel=ch, ratio=1))
        self._probe_done = True

    def _send_scale(self, channel: int) -> None:
        self._send(_cmd("channelScaleSet", channel=channel, scale=_number(self._scales[channel])))

    def _one_pass(self, chans: tuple[int, int], actual_frequency: float | None) -> _Pass:
        """One acquisition of both channels, then the transfer of each (FRA-ACQ-07)."""
        self._send(_cmd("digitize", ch_a=chans[0], ch_b=chans[1]))
        records: dict[int, WaveformRecord] = {}
        classes: dict[int, RecordClass] = {}
        for ch in chans:
            self._send(_cmd("waveformSource", channel=ch))
            text = self._send(_cmd("waveformPreamble")).text
            data = self._send(_cmd("waveformData")).data
            if text is None or data is None:
                raise _Failed("empty transfer")
            pre = parse_preamble(text)
            if pre.points != len(data):
                raise _Failed("record length differs from the preamble")
            classes[ch] = classify_codes(data)
            records[ch] = decode_record(ch, pre, data, actual_frequency=actual_frequency)
        return _Pass(records=records, classes=classes)

    def _grow(self, channels: Sequence[int]) -> bool:
        """Raise the scale of each clipped channel; False when every one is at the largest scale."""
        grown = False
        for ch in channels:
            new = min(self._scales[ch] * GROW_FACTOR, MAX_SCALE_V)
            if new > self._scales[ch]:
                self._scales[ch] = new
                self._send_scale(ch)
                grown = True
        return grown

    def _shrink(self, chans: tuple[int, int], one: _Pass) -> bool:
        """Tighten a scale far above the signal (more counts of resolution); True if any changed."""
        changed = False
        for ch in chans:
            scale = self._scales[ch]
            if self._peak(one.records[ch]) < SHRINK_BELOW_DIVISIONS * scale:
                new = self._target_scale(one.records[ch], scale)
                if new < scale:
                    self._scales[ch] = new
                    self._send_scale(ch)
                    changed = True
        return changed

    @staticmethod
    def _peak(record: WaveformRecord) -> float:
        return max((abs(v) for v in record.samples), default=0.0)

    def _target_scale(self, record: WaveformRecord, current: float) -> float:
        peak = self._peak(record)
        if peak <= 0.0:
            return current
        return min(max(peak / TARGET_DIVISIONS, MIN_SCALE_V), MAX_SCALE_V)

    @staticmethod
    def _scaled(record: WaveformRecord, factor: float) -> WaveformRecord:
        """Scope volts times the probe factor: volts at the probe tip (FRA-ACQ-10)."""
        if factor == 1.0:
            return record
        return dataclasses.replace(record, samples=tuple(v * factor for v in record.samples))
