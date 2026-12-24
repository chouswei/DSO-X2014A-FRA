"""SweepEngine: the sweep state machine, the point loop and SafeOff (desk Software::SweepEngine).

Single threaded: every method runs on the one worker thread (FRA-LINK-08), which also owns the
link. The worker hands the engine an abort flag that a posted stop sets at once (FRA-SWP-10); the
engine checks it before each point, between SCPI commands (through the guarded LinkService it gives
WaveGenControl and ScopeAcquisition) and during the settle wait. Faults follow FAIL_TABLE
(FRA-SWP-09); link loss and errors are taken from link events, never from a WaveGen reply code.
"""
from __future__ import annotations

import enum
import math
import threading
import time
from collections.abc import Callable
from dataclasses import replace
from typing import Protocol

from fra.analysis import apply_channel_correction
from fra.contracts import (
    AcquireFaultKind,
    AcquirePort,
    AcquireRequest,
    CloseRequest,
    InstrumentLimits,
    LinkControl,
    LinkEvent,
    LinkEventKind,
    LinkEventPort,
    LinkService,
    MeasurementPoint,
    OpenRequest,
    OpenResult,
    OutputLoad,
    PointPort,
    ScpiCommand,
    ScpiReply,
    SetOutputResult,
    StartRefusal,
    StimulusSetting,
    SweepCommand,
    SweepCommandCode,
    SweepConfig,
    SweepFault,
    SweepStateName,
    SweepStatus,
    WaveGenPort,
)
from fra.contracts.scpi_table import SCPI_TABLE
from fra.link import LinkError
from fra.settings import Settings

from .faults import FAIL_TABLE
from .frequencies import sweep_frequencies

ST = SweepStateName
Code = SweepCommandCode

# Commands that end a running sweep: posting one sets the abort flag at once (FRA-SWP-10).
ABORTING_CODES = frozenset({Code.requestStop, Code.requestDisconnect, Code.requestReset, Code.requestAppExit})

_FAULT_EVENT_KINDS = (LinkEventKind.lost, LinkEventKind.timedOut, LinkEventKind.error)


class EngineLink(LinkControl, LinkService, Protocol):
    """What link_factory returns: one object that is both LinkControl and LinkService."""


class ResettableAcquirer(AcquirePort, Protocol):
    """An AcquirePort that is told when the scope state was reset (*RST or a reconnect)."""

    def mark_reset(self) -> None: ...


LinkFactory = Callable[[LinkEventPort], EngineLink]
WaveGenFactory = Callable[[LinkService, InstrumentLimits], WaveGenPort]
AcquireFactory = Callable[[LinkService, Settings], ResettableAcquirer]
Poll = Callable[[], "SweepCommand | SweepConfig | None"]


class _Stop(enum.Enum):
    """The user ended the sweep (stop, disconnect, reset or app exit): no fault."""

    aborted = "aborted"


_Outcome = SweepFault | _Stop | None


class _GuardedService:
    """The LinkService WaveGenControl and ScopeAcquisition use. Between two SCPI commands it sends
    nothing once the abort flag is set or a fault event has arrived; the command in flight is never
    abandoned (SafeOff action def)."""

    def __init__(self, engine: SweepEngine) -> None:
        self._engine = engine

    def exchange(self, cmd: ScpiCommand) -> ScpiReply:
        engine = self._engine
        link = engine._link
        if link is None or engine._halted():
            return ScpiReply(text="", ok=False)
        return link.exchange(cmd)


class SweepEngine:
    """ControlPort (configure, command, status) and LinkEventPort (on_link_event) of the engine."""

    def __init__(
        self,
        settings: Settings,
        *,
        emit: Callable[[SweepStatus | LinkEvent], None],
        publish: Callable[[MeasurementPoint], None],
        abort: threading.Event,
        link_factory: LinkFactory,
        wavegen_factory: WaveGenFactory,
        acquire_factory: AcquireFactory,
        points: PointPort | None = None,
        poll: Poll | None = None,
        settle_wait: Callable[[float], None] | None = None,
    ) -> None:
        self._settings = settings
        self._emit = emit
        self._publish = publish
        self._abort = abort
        self._link_factory = link_factory
        self._wavegen_factory = wavegen_factory
        self._acquire_factory = acquire_factory
        self._points = points
        self._poll: Poll = poll if poll is not None else (lambda: None)
        self._settle_wait = settle_wait if settle_wait is not None else self._abortable_wait
        self._service = _GuardedService(self)
        self._link: EngineLink | None = None
        self._acquirer: ResettableAcquirer | None = None
        self._config: SweepConfig | None = None
        self._status = SweepStatus(stateName=ST.idle, outputStateUnknown=False)
        self._link_open = False  # opened, and not closed or lost since
        self._ever_opened = False
        self._output_known_off = False
        self._fault_events: list[LinkEvent] = []
        self._hold_connected = False
        self._connected_detail: str | None = None
        self._exited = False

    # ----- ControlPort ---------------------------------------------------------------------

    def configure(self, config: SweepConfig) -> None:
        if self._status.stateName is ST.sweeping:
            self._error("setup refused: a sweep is running (FRA-SWP-15)")
            return
        self._config = config

    def command(self, command: SweepCommand) -> None:
        if self._exited:
            return
        handlers: dict[SweepCommandCode, Callable[[], None]] = {
            Code.requestConnect: self._connect,
            Code.requestDisconnect: self._disconnect,
            Code.requestStart: self._start,
            Code.requestStop: self._stop,
            Code.requestReset: self._reset,
            Code.requestAppExit: self._app_exit,
        }
        handler = handlers.get(command.code)
        if handler is None:
            return  # requestConfigure: the setup travels as a SweepConfig of its own
        try:
            handler()
        except LinkError as exc:
            self._recover(f"link error: {exc}", SweepFault.linkError)
        except Exception as exc:  # an unexpected bug must not leave the output on (FRA-SYS-04)
            self._recover_unexpected(exc)

    def status(self) -> SweepStatus:
        return self._status

    # ----- LinkEventPort -------------------------------------------------------------------

    def on_link_event(self, evt: LinkEvent) -> None:
        if evt.kind is LinkEventKind.lost:
            self._link_open = False
        if evt.kind in _FAULT_EVENT_KINDS:
            self._fault_events.append(evt)
        if evt.kind is LinkEventKind.connected and self._hold_connected:
            self._connected_detail = evt.detail  # re-sent with the identification after *IDN?
            return
        self._emit(evt)

    # ----- worker side ---------------------------------------------------------------------

    @property
    def exited(self) -> bool:
        """True once requestAppExit was handled: the worker thread ends."""
        return self._exited

    # ----- commands ------------------------------------------------------------------------

    def _connect(self) -> None:
        cfg = self._config
        if cfg is None:
            self._error("connect refused: no SweepConfig with the instrument address was accepted")
            return
        if self._status.stateName is ST.sweeping:
            self._error("connect refused: a sweep is running")
            return
        timeout = self._settings.connectTimeout
        if timeout is None or self._settings.commandTimeout is None:
            self._error("connect refused: connectTimeout and commandTimeout must be set")
            return
        # The connecting state lasts only inside this call; the status shows where it ends.
        cleared: dict[str, object] = {"lastFault": None, "startRefusal": None, "lastWarning": None}
        link = self._ensure_link()
        self._fault_events.clear()
        self._hold_connected = True
        try:
            request = OpenRequest(hostAddress=cfg.hostAddress or "", tcpPort=cfg.tcpPort, timeout=timeout)
            reply = link.open(request)
        finally:
            self._hold_connected = False
        if reply.result is not OpenResult.opened:
            self._link_open = False
            self._set(**{**cleared, "stateName": ST.failed, "lastFault": SweepFault.connectFailed})
            return
        self._link_open = True
        self._ever_opened = True
        self._output_known_off = False  # a new session: the output state is unknown (FRA-SAFE-04)
        self._safe_off()
        idn = self._exchange_raw(ScpiCommand(text=SCPI_TABLE["identify"].command(), expectsReply=True))
        if not self._link_open or not idn.ok:
            self._close_link()
            self._set(**{**cleared, "stateName": ST.failed, "lastFault": SweepFault.connectFailed})
            return
        self._emit(LinkEvent(kind=LinkEventKind.connected, detail=self._connected_detail,
                             identification=idn.text))
        self._mark_reset()
        self._set(**cleared, stateName=ST.ready)

    def _disconnect(self) -> None:
        if self._link_open:
            self._safe_off()
        self._close_link()
        self._set(stateName=ST.idle)

    def _stop(self) -> None:
        """A stop outside a sweep: the sweep loop already ended a running sweep."""
        if self._status.stateName is ST.complete:
            self._set(stateName=ST.ready)

    def _reset(self) -> None:
        self._mark_reset()
        if self._status.stateName in (ST.failed, ST.complete):
            state = ST.ready if self._link_open else ST.idle
            self._set(stateName=state, lastFault=None, startRefusal=None, lastWarning=None)

    def _app_exit(self) -> None:
        if self._link_open:
            self._safe_off()
        self._close_link()
        self._exited = True

    def _start(self) -> None:
        cfg = self._config
        if cfg is None:
            self._error("start refused: no SweepConfig was accepted (FRA-SWP-16)")
            return
        if self._status.stateName not in (ST.ready, ST.complete) or not self._link_open:
            self._refuse(StartRefusal.refusedNotReady, "start refused: the instrument is not connected")
            return
        checked = self._start_check(cfg)
        if isinstance(checked, tuple):
            self._refuse(*checked)
            return
        self._sweep(cfg, checked)

    # ----- start check (FRA-SWP-06, -07, -12, -14) -------------------------------------------

    def _start_check(self, cfg: SweepConfig) -> list[float] | tuple[StartRefusal, str]:
        bad = StartRefusal.refusedBadSettings
        s = self._settings
        if s.retryLimit is None or s.pointTimeout is None or s.safeStopBound is None:
            return bad, "start refused: retryLimit, pointTimeout and safeStopBound must be set"
        if s.retryLimit < 0 or not s.pointTimeout > 0 or not s.safeStopBound > 0:
            return bad, "start refused: retryLimit, pointTimeout or safeStopBound out of range"
        needed = {
            "startFrequency": cfg.startFrequency, "stopFrequency": cfg.stopFrequency,
            "pointsPerDecade": cfg.pointsPerDecade, "amplitude": cfg.amplitude, "offset": cfg.offset,
            "outputLoad": cfg.outputLoad, "inputChannel": cfg.inputChannel,
            "outputChannel": cfg.outputChannel, "settleTime": cfg.settleTime, "averages": cfg.averages,
            "autoScale": cfg.autoScale,
        }
        unset = [name for name, value in needed.items() if value is None]
        if unset:
            return bad, f"start refused: unset settings {', '.join(unset)}"
        assert cfg.startFrequency is not None and cfg.stopFrequency is not None
        assert cfg.pointsPerDecade is not None and cfg.amplitude is not None and cfg.offset is not None
        assert cfg.settleTime is not None and cfg.averages is not None
        assert cfg.inputChannel is not None and cfg.outputChannel is not None
        try:
            freqs = sweep_frequencies(cfg.startFrequency, cfg.stopFrequency, cfg.pointsPerDecade)
        except ValueError as exc:
            return bad, f"start refused: {exc}"
        numbers = (cfg.amplitude, cfg.offset, cfg.settleTime)
        if not all(math.isfinite(v) for v in numbers) or cfg.amplitude <= 0 or cfg.settleTime < 0:
            return bad, "start refused: amplitude, offset or settleTime is not a valid number"
        channels = (cfg.inputChannel, cfg.outputChannel)
        if cfg.averages < 1 or min(channels) < 1 or channels[0] == channels[1]:
            return bad, "start refused: averages or channels out of range"
        lim = cfg.limits
        if lim.waveGenAmplitudeMax is None or lim.dutMaxInput is None:
            return StartRefusal.refusedLimitsUnset, "start refused: WaveGen amplitude or DUT limit unset"
        inst = StartRefusal.refusedInstrumentLimit
        if lim.waveGenSineMin is not None and freqs[0] < lim.waveGenSineMin:
            return inst, "start refused: start frequency below the WaveGen sine minimum"
        if lim.waveGenSineMax is not None and freqs[-1] > lim.waveGenSineMax:
            return inst, "start refused: stop frequency above the WaveGen sine maximum"
        if lim.analogChannels is not None and max(cfg.inputChannel, cfg.outputChannel) > lim.analogChannels:
            return inst, "start refused: a channel above the analog channel count"
        stim = StartRefusal.refusedStimulusLimit
        if cfg.amplitude > lim.waveGenAmplitudeMax or (
                lim.waveGenAmplitudeMin is not None and cfg.amplitude < lim.waveGenAmplitudeMin):
            return stim, "start refused: amplitude outside the WaveGen range of the chosen load"
        if _dut_peak(cfg.amplitude, cfg.offset, cfg.outputLoad, lim) > lim.dutMaxInput:
            return stim, "start refused: the DUT input peak would exceed its maximum"
        return freqs

    # ----- the sweep ------------------------------------------------------------------------

    def _sweep(self, cfg: SweepConfig, freqs: list[float]) -> None:
        wavegen = self._wavegen_factory(self._service, cfg.limits)
        self._fault_events.clear()
        self._set(stateName=ST.sweeping, lastFault=None, startRefusal=None, lastWarning=None,
                  pointIndex=None, pointCount=len(freqs))
        outcome: _Outcome = None
        try:
            for index, frequency in enumerate(freqs):
                self._take_queued()
                if self._abort.is_set():
                    outcome = _Stop.aborted
                    break
                outcome = self._point(index, frequency, cfg, wavegen)
                if outcome is not None:
                    break
        except LinkError as exc:
            self._error(f"link error: {exc}")
            outcome = self._event_fault() or SweepFault.linkError
        except Exception as exc:  # an unexpected bug: the output state is unknown, switch it off
            self._error(f"unexpected error: {type(exc).__name__}: {exc}")
            self._output_known_off = False
            outcome = SweepFault.linkError
        self._end_sweep(outcome)

    def _point(self, index: int, frequency: float, cfg: SweepConfig, wavegen: WaveGenPort) -> _Outcome:
        assert cfg.amplitude is not None and cfg.offset is not None and cfg.outputLoad is not None
        assert cfg.settleTime is not None and cfg.averages is not None and cfg.autoScale is not None
        assert cfg.inputChannel is not None and cfg.outputChannel is not None
        assert self._acquirer is not None
        started = time.monotonic()
        self._output_known_off = False
        reply = wavegen.apply(StimulusSetting(frequency=frequency, amplitude=cfg.amplitude, offset=cfg.offset,
                                              outputLoad=cfg.outputLoad, outputOn=True))
        stop = self._interrupted(started)
        if stop is not None:
            return stop
        if reply.result is not SetOutputResult.applied:
            self._error(f"WaveGen setting not applied: {reply.result.value}")
            return SweepFault.linkError
        self._settle_wait(cfg.settleTime)
        stop = self._interrupted(started)
        if stop is not None:
            return stop
        request = AcquireRequest(inputChannel=cfg.inputChannel, outputChannel=cfg.outputChannel,
                                 inputProbe=cfg.inputProbe, outputProbe=cfg.outputProbe, frequency=frequency,
                                 averages=cfg.averages, autoScale=cfg.autoScale,
                                 actualFrequency=reply.actualFrequency)
        retries = 0
        retry_limit = self._settings.retryLimit or 0
        while True:
            point, fault = self._acquirer.acquire(request)
            stop = self._interrupted(started)
            if stop is not None:
                return stop
            failed = point is None and (fault is None or fault.kind is AcquireFaultKind.acquisitionFailed)
            if not failed:
                break
            if retries >= retry_limit:  # FAIL_TABLE: acquisitionFailed retries the point (FRA-ACQ-05)
                return SweepFault.retryLimitReached
            retries += 1
            self._take_queued()
        if fault is not None and fault.kind is AcquireFaultKind.samplingRefused:
            self._set(lastWarning=AcquireFaultKind.samplingRefused)  # reportOnly: the point is skipped
            return None
        assert point is not None
        if point.clipped or (fault is not None and fault.kind is AcquireFaultKind.clipped):
            self._set(lastWarning=AcquireFaultKind.clipped)  # reportOnly: the point is kept
        point = self._corrected(point)
        if self._points is not None:
            self._points.on_point(point)
        self._publish(point)
        self._set(pointIndex=index)
        return None

    def _interrupted(self, started: float) -> _Outcome:
        fault = self._event_fault()
        if fault is not None:
            return fault
        if self._abort.is_set():
            return _Stop.aborted
        budget = self._settings.pointTimeout
        if budget is not None and time.monotonic() - started > budget:
            return SweepFault.pointTimeout
        return None

    def _event_fault(self) -> SweepFault | None:
        kinds = {e.kind for e in self._fault_events}
        if LinkEventKind.lost in kinds or not self._link_open:
            return SweepFault.instrumentDisconnected
        if LinkEventKind.timedOut in kinds:
            return SweepFault.commandTimeout
        if LinkEventKind.error in kinds:
            return SweepFault.linkError
        return None

    def _end_sweep(self, outcome: _Outcome) -> None:
        if isinstance(outcome, SweepFault):
            if FAIL_TABLE[outcome].outputOffFirst:
                self._safe_off()
            self._set(stateName=ST.failed, lastFault=outcome)
            return
        self._safe_off()
        if not self._link_open:  # the off itself lost the link
            self._set(stateName=ST.failed, lastFault=SweepFault.instrumentDisconnected)
            return
        self._set(stateName=ST.complete if outcome is None else ST.ready, lastFault=None)

    def _take_queued(self) -> None:
        """Handle what was posted during the sweep, up to the first aborting command."""
        while (item := self._poll()) is not None:
            if isinstance(item, SweepConfig):
                self.configure(item)
            elif item.code in (Code.requestStart, Code.requestConnect):
                self._error(f"{item.code.value} refused: a sweep is running")

    def _corrected(self, point: MeasurementPoint) -> MeasurementPoint:
        table = self._settings.skew_corrections()
        if not table:
            return point
        result = apply_channel_correction(point.gainDb, point.phaseDeg, point.frequency, table)
        if not result.corrected:
            return point
        return replace(point, gainDb=result.gainDb, phaseDeg=result.phaseDeg)

    # ----- SafeOff (FRA-SAFE-01, -04, -05, -07, -08) ---------------------------------------------

    def _safe_off(self) -> None:
        """The one output-off action: skipped when the link never opened or the output is known
        off; best effort on a dead link; its timeout raises no event and no fault."""
        if not self._ever_opened or self._output_known_off:
            return
        if not self._link_open:
            self._set(outputStateUnknown=True)
            return
        off = ScpiCommand(text=SCPI_TABLE["wgenOutputSet"].command(state="0"), expectsReply=False,
                          suppressTimeoutEvent=True)
        reply = self._exchange_raw(off)
        self._output_known_off = reply.ok
        self._set(outputStateUnknown=not reply.ok)

    # ----- helpers --------------------------------------------------------------------------

    def _halted(self) -> bool:
        return self._abort.is_set() or not self._link_open or bool(self._fault_events)

    def _ensure_link(self) -> EngineLink:
        if self._link is None:
            self._link = self._link_factory(self)
            self._acquirer = self._acquire_factory(self._service, self._settings)
        return self._link

    def _exchange_raw(self, cmd: ScpiCommand) -> ScpiReply:
        assert self._link is not None
        if not self._link_open:
            return ScpiReply(text="", ok=False)
        reply = self._link.exchange(cmd)
        if cmd.text.strip().upper() == SCPI_TABLE["reset"].command().upper():
            self._mark_reset()
        return reply

    def _mark_reset(self) -> None:
        if self._acquirer is not None:
            self._acquirer.mark_reset()

    def _close_link(self) -> None:
        if self._link is not None and self._link_open:
            self._link.close(CloseRequest(orderly=True))
        self._link_open = False

    def _recover(self, detail: str, fault: SweepFault) -> None:
        self._error(detail)
        self._safe_off()
        self._set(stateName=ST.failed, lastFault=fault)

    def _recover_unexpected(self, exc: Exception) -> None:
        """Any other exception from a command handler: output off first, then failed; the worker
        loop goes on (FRA-SYS-04, FRA-SAFE-01). The output state is unknown, so off is always sent."""
        self._error(f"unexpected error: {type(exc).__name__}: {exc}")
        self._output_known_off = False
        try:
            self._safe_off()
        except Exception:  # noqa: BLE001 - best effort; the failed state must still be published
            self._set(outputStateUnknown=True)
        self._set(stateName=ST.failed, lastFault=SweepFault.linkError)

    def _refuse(self, refusal: StartRefusal, detail: str) -> None:
        self._error(detail)
        self._set(startRefusal=refusal, lastFault=SweepFault.startRefused)

    def _error(self, detail: str) -> None:
        self._emit(LinkEvent(kind=LinkEventKind.error, detail=detail))

    def _set(self, **changes: object) -> None:
        new = replace(self._status, **changes)  # type: ignore[arg-type]
        if new != self._status:
            self._status = new
            self._emit(new)

    def _abortable_wait(self, seconds: float) -> None:
        if seconds > 0:
            self._abort.wait(seconds)


def _dut_peak(amplitude: float, offset: float, load: OutputLoad | None, lim: InstrumentLimits) -> float:
    """Peak voltage at the DUT input (FRA-SWP-14): offset plus half the Vpp on either side, doubled
    for the open-circuit voltage of a 50 ohm setting, divided down only when both impedances are set."""
    peak = max(abs(offset + amplitude / 2), abs(offset - amplitude / 2))
    if load is OutputLoad.fiftyOhm:
        peak *= 2
    zs, zin = lim.sourceImpedance, lim.dutInputImpedance
    if zs is not None and zin is not None and zs + zin > 0:
        peak *= zin / (zs + zin)
    return peak
