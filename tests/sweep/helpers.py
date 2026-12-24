"""Shared fixtures and the API contract of part T6 (SweepEngine, the measurement worker).

The tests in this folder are red first: ``fra.sweep`` does not exist yet. The performer builds it so
that every test passes, without changing a test. Requirement wording is the desk text of
``sysml-models/models/FraModel.sysml`` (desk dso-x2014a-fra at the pin of the T6 plan) and
``DsoX2014AScope.sysml``; where the desk is silent the tests assert only what the contracts fix.

API THE PERFORMER MUST IMPLEMENT (package ``fra.sweep``, source ``src/fra/sweep/``)
==================================================================================
``fra.sweep.sweep_frequencies(start, stop, points_per_decade) -> list[float]``
    FRA-SWP-12 (module ``fra/sweep/frequencies.py``). Pure function, no I/O.

``fra.sweep.SweepResponse``  (enum, members named as the desk enum def SweepResponse)
    goToFailedState, stopAndOutputOff, retryPoint, reportOnly, stayAndRefuse.
``fra.sweep.FailureMode``    (frozen dataclass: fault: SweepFault, response: SweepResponse,
    outputOffFirst: bool)  and  ``fra.sweep.FAIL_TABLE: Mapping[SweepFault, FailureMode]``
    The ten rows of the desk fail table (FRA-SWP-09). Module ``fra/sweep/faults.py``.

``fra.sweep.SweepEngine``    (module ``fra/sweep/engine.py``)
    The state machine and SafeOff. Implements ``fra.contracts.ControlPort`` (configure, command,
    status) and ``fra.contracts.LinkEventPort`` (on_link_event). It is single threaded: it runs on
    the worker thread only and calls LinkControl, LinkService, WaveGenPort, AcquirePort and PointPort.

``fra.sweep.SweepWorker``    (module ``fra/sweep/worker.py``) implements ``fra.contracts.WorkerFacade``
    SweepWorker(settings, *, points=None, link_factory=None, wavegen_factory=None,
                acquire_factory=None, settle_wait=None)
      settings          fra.settings.Settings; the engine numbers (retryLimit, connectTimeout,
                        commandTimeout, pointTimeout, safeStopBound) come from it. They are the
                        desk's open decisions maxRetries, pointBudget, safeStopTime; an unset one
                        refuses the start (or the connect, for the two link timeouts).
      points            optional PointPort; every published point goes to ``points.on_point`` and
                        to ``drain_points()``.
      link_factory      f(events: LinkEventPort) -> object that is both LinkControl and
                        LinkService. Default: InstrumentLink(events, command_timeout=settings.commandTimeout).
      wavegen_factory   f(service: LinkService, limits: InstrumentLimits) -> WaveGenPort.
                        Default: fra.instrument.WaveGenControl.
      acquire_factory   f(service: LinkService, settings: Settings) -> AcquirePort that also has
                        ``mark_reset()``. Default: fra.instrument.ScopeAcquisition.
      settle_wait       f(seconds: float) -> None; the wait of the settling sub-state. Default: an
                        abort-aware wait on the worker thread. The sum of the calls before one
                        acquisition is at least settleTime (FRA-SWP-04).
    The worker thread (started by ``start()``) creates and owns the link: ``link_factory`` is
    called on the worker thread, so InstrumentLink's thread owner (FRA-LINK-08) is that thread.
    ``post_command(SweepCommand(requestStop))`` also sets the abort flag at once, from the posting
    thread, so a stop works while a settle wait or an SCPI exchange is in flight (FRA-SWP-10).
    Every change of the SweepStatus fields (state, lastFault, startRefusal, lastWarning,
    pointIndex, pointCount, outputStateUnknown) is queued as one SweepStatus for ``drain_status``.
    A refusal or a link error reaches ``drain_status`` as ``LinkEvent(kind=error, detail=<reason>)``.
    The connected LinkEvent carries ``identification`` (the ``identify`` table entry, *IDN?).

Rules the tests pin (keeper rules for T6, each named in the test that checks it)
-------------------------------------------------------------------------------
* The engine owns the retry of acquisitionFailed (acquire() makes one attempt). With
  ``retryLimit = R`` there are at most R retries after the first attempt; a retry repeats only
  the acquisition and keeps the output on; the next failure is RetryLimitReached.
* The engine calls ``mark_reset()`` of the acquirer after any ``*RST`` and after every reconnect.
* WaveGen link loss is taken from link events (lost, timedOut), not from OutputReply.timedOut.
* Every link open passes an explicit connect timeout (``OpenRequest.timeout`` never None).
* A NaN or non-finite frequency is refused before any command (the start is refused).
* No ``:CHANnel:PROBe`` command is sent (owner decision pending).

PROVISIONAL VALUES (open desk decisions; named constants here, not settled)
---------------------------------------------------------------------------
PROVISIONAL_RETRY_LIMIT, PROVISIONAL_POINT_TIMEOUT, PROVISIONAL_SAFE_STOP_BOUND,
COMMAND_TIMEOUT_S, CONNECT_TIMEOUT_S, the sampling values (PROVISIONAL_MIN_CYCLES and the like,
as in tests/instrument/helpers.py), the WaveGen and DUT limit values (WG_LIMITS_*, DUT_MAX_INPUT) and
the settle time. The semantics "R retries after the first attempt" is the keeper's reading of
maxRetries and is also provisional.
"""
from __future__ import annotations

import importlib
import socket
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from types import ModuleType
from typing import Any

from fra.contracts import (
    AcquireFault,
    AcquireFaultKind,
    AcquireRequest,
    CloseRequest,
    LinkEvent,
    LinkEventKind,
    MeasurementPoint,
    OpenReply,
    OpenRequest,
    OutputLoad,
    ScpiCommand,
    ScpiReply,
    SweepCommand,
    SweepCommandCode,
    SweepConfig,
    SweepStateName,
    SweepStatus,
)
from fra.instrument import ScopeAcquisition
from fra.link import InstrumentLink
from fra.settings import Settings
from fra.sim import RcDut, SimInstrument, running_sim

# ----- provisional values (listed in the module docstring) -----------------------------------
PROVISIONAL_RETRY_LIMIT = 2
PROVISIONAL_POINT_TIMEOUT = 5.0
PROVISIONAL_SAFE_STOP_BOUND = 3.0
PROVISIONAL_MIN_CYCLES = 5
PROVISIONAL_MIN_POINTS_PER_CYCLE = 10
PROVISIONAL_SAMPLE_RATE_MAX = 1e9
PROVISIONAL_MEMORY_DEPTH = 1000
PROVISIONAL_INPUT_AMPLITUDE_FLOOR = 1e-3
PROVISIONAL_FIT_RESIDUAL_LIMIT = 0.05
COMMAND_TIMEOUT_S = 0.5
CONNECT_TIMEOUT_S = 2.0
WG_LIMITS_HIGHZ = (0.02, 5.0)  # Vpp, test values
WG_LIMITS_FIFTY = (0.01, 2.5)
WG_SINE_RANGE = (0.1, 20e6)  # Hz
DUT_MAX_INPUT = 10.0  # V peak, test value
WAIT_S = 15.0  # test-side wait bound for a state or an event

ACQUIRE_IDS = ("digitize", "acquireSingle")
OFF_TEXT = ":WGEN:OUTPut 0"
ON_TEXT = ":WGEN:OUTPut 1"
ST = SweepStateName


def sweep_api() -> ModuleType:
    """The package under test, imported inside the test so a missing package fails that test."""
    return importlib.import_module("fra.sweep")


def make_settings(sim: SimInstrument | None = None, **over: object) -> Settings:
    """Settings for a sweep of 10 Hz to 95 Hz at 5 points per decade (6 points, FRA-SWP-12).
    Override a value, or pass None to leave it unset."""
    values: dict[str, object] = {
        "host": sim.host if sim is not None else "127.0.0.1",
        "tcpPort": sim.port if sim is not None else 5025,
        "connectTimeout": CONNECT_TIMEOUT_S,
        "commandTimeout": COMMAND_TIMEOUT_S,
        "pointTimeout": PROVISIONAL_POINT_TIMEOUT,
        "safeStopBound": PROVISIONAL_SAFE_STOP_BOUND,
        "retryLimit": PROVISIONAL_RETRY_LIMIT,
        "wavegenSineMin": WG_SINE_RANGE[0],
        "wavegenSineMax": WG_SINE_RANGE[1],
        "wavegenAmplitudeMin": WG_LIMITS_FIFTY[0],
        "wavegenAmplitudeMax": WG_LIMITS_FIFTY[1],
        "wavegenAmplitudeMinHighZ": WG_LIMITS_HIGHZ[0],
        "wavegenAmplitudeMaxHighZ": WG_LIMITS_HIGHZ[1],
        "analogChannels": 2,
        "dutMaxInput": DUT_MAX_INPUT,
        "sampleRateMax": PROVISIONAL_SAMPLE_RATE_MAX,
        "memoryDepth": PROVISIONAL_MEMORY_DEPTH,
        "minCycles": PROVISIONAL_MIN_CYCLES,
        "minPointsPerCycle": PROVISIONAL_MIN_POINTS_PER_CYCLE,
        "inputAmplitudeFloor": PROVISIONAL_INPUT_AMPLITUDE_FLOOR,
        "fitResidualLimit": PROVISIONAL_FIT_RESIDUAL_LIMIT,
        "startFrequency": 10.0,
        "stopFrequency": 95.0,
        "pointsPerDecade": 5,
        "amplitude": 1.0,
        "offset": 0.0,
        "outputLoad": OutputLoad.highImpedance,
        "inputChannel": 1,
        "outputChannel": 2,
        "settleTime": 0.0,
        "averages": 1,
        "autoScale": False,
    }
    values.update(over)
    return Settings(**values)  # type: ignore[arg-type]


def cmd(code: SweepCommandCode) -> SweepCommand:
    return SweepCommand(code=code)


class PointSink:
    """A PointPort fake (the result store). ``hook`` runs inside on_point (the storing sub-state)."""

    def __init__(self) -> None:
        self.points: list[MeasurementPoint] = []
        self.hook: Callable[[MeasurementPoint], None] | None = None

    def on_point(self, point: MeasurementPoint) -> None:
        self.points.append(point)
        if self.hook is not None:
            self.hook(point)


class RecordingLink:
    """Wraps the real InstrumentLink: records the thread of every call and every OpenRequest."""

    def __init__(self, inner: InstrumentLink) -> None:
        self.inner = inner
        self.threads: list[int] = []
        self.open_requests: list[OpenRequest] = []
        self.texts: list[str] = []

    def open(self, request: OpenRequest) -> OpenReply:
        self.threads.append(threading.get_ident())
        self.open_requests.append(request)
        return self.inner.open(request)

    def close(self, request: CloseRequest) -> None:
        self.threads.append(threading.get_ident())
        self.inner.close(request)

    def exchange(self, c: ScpiCommand) -> ScpiReply:
        self.threads.append(threading.get_ident())
        self.texts.append(c.text)
        return self.inner.exchange(c)

    def __getattr__(self, name: str) -> Any:
        return getattr(self.inner, name)


@dataclass
class AcquireCall:
    request: AcquireRequest
    output_on: bool  # what the simulated WaveGen output was when acquire() was called
    index: int


class ScriptedAcquire:
    """An AcquirePort over the real ScopeAcquisition. ``script(call_index, request)`` may return
    "fail" (acquisitionFailed), "sampling" (samplingRefused), "clip" (clipped point and fault),
    "slow:<seconds>" (sleep, then the real acquire) or None (the real acquire)."""

    def __init__(self, real: ScopeAcquisition, sim: SimInstrument,
                 script: Callable[[int, AcquireRequest], str | None] | None,
                 timeline: list[tuple[str, float]]) -> None:
        self.real = real
        self.sim = sim
        self.script = script
        self.timeline = timeline
        self.calls: list[AcquireCall] = []
        self.resets: list[int] = []  # len(calls) at each mark_reset()
        self.reset_log_len: list[int] = []  # len(sim.command_log) at each mark_reset()
        self.last_point_input_probe: Any = None

    def mark_reset(self) -> None:
        self.resets.append(len(self.calls))
        self.reset_log_len.append(len(self.sim.command_log))
        self.real.mark_reset()

    def acquire(self, request: AcquireRequest) -> tuple[MeasurementPoint | None, AcquireFault | None]:
        i = len(self.calls)
        self.calls.append(AcquireCall(request=request, output_on=self.sim.output_is_on(), index=i))
        self.timeline.append(("acquire", float(i)))
        action = self.script(i, request) if self.script is not None else None
        if action == "fail":
            return None, AcquireFault(kind=AcquireFaultKind.acquisitionFailed, detail="scripted")
        if action == "sampling":
            return None, AcquireFault(kind=AcquireFaultKind.samplingRefused, detail="scripted")
        if action is not None and action.startswith("slow:"):
            time.sleep(float(action.split(":", 1)[1]))
        point, fault = self.real.acquire(request)
        if action == "clip" and point is not None:
            clip = AcquireFault(kind=AcquireFaultKind.clipped, detail="scripted")
            return replace(point, clipped=True), clip
        return point, fault


@dataclass
class Rig:
    """A running simulator, a SweepWorker on it and everything the tests read back."""

    sim: SimInstrument
    settings: Settings
    worker: Any
    sink: PointSink
    holder: dict[str, Any] = field(default_factory=dict)
    timeline: list[tuple[str, float]] = field(default_factory=list)
    statuses: list[SweepStatus] = field(default_factory=list)
    link_events: list[LinkEvent] = field(default_factory=list)
    items: list[SweepStatus | LinkEvent] = field(default_factory=list)  # both, in order
    drained_points: list[MeasurementPoint] = field(default_factory=list)
    log_base: int = 0

    @property
    def link(self) -> RecordingLink:
        """The link the worker built (exists once the worker thread has made it)."""
        return self.holder["link"]  # type: ignore[no-any-return]

    @property
    def acquirer(self) -> ScriptedAcquire:
        return self.holder["acq"]  # type: ignore[no-any-return]

    # ----- posting and draining -----
    def post(self, *items: Any) -> None:
        for item in items:
            self.worker.post_command(item)

    def pump(self) -> None:
        for item in self.worker.drain_status():
            self.items.append(item)
            if isinstance(item, SweepStatus):
                self.statuses.append(item)
            else:
                self.link_events.append(item)
        self.drained_points.extend(self.worker.drain_points())

    def wait_for(self, predicate: Callable[[], bool], timeout: float = WAIT_S) -> bool:
        end = time.monotonic() + timeout
        while True:
            self.pump()
            if predicate():
                return True
            if time.monotonic() > end:
                return False
            time.sleep(0.005)

    def wait_state(self, state: SweepStateName, since: int = 0, timeout: float = WAIT_S) -> bool:
        return self.wait_for(lambda: any(s.stateName is state for s in self.statuses[since:]), timeout)

    def wait_event(self, kind: LinkEventKind, since: int = 0, timeout: float = WAIT_S) -> bool:
        return self.wait_for(lambda: any(e.kind is kind for e in self.link_events[since:]), timeout)

    @property
    def last(self) -> SweepStatus | None:
        return self.statuses[-1] if self.statuses else None

    # ----- steps -----
    def config(self, **over: object) -> SweepConfig:
        s = replace(self.settings, **over) if over else self.settings
        return s.to_sweep_config()

    def connect(self, timeout: float = WAIT_S) -> None:
        """Post the setup, connect, and wait until the engine is ready."""
        n = len(self.statuses)
        self.post(self.config(), cmd(SweepCommandCode.requestConnect))
        assert self.wait_state(ST.ready, since=n, timeout=timeout), f"no ready state: {self.statuses!r}"

    def start_and_wait(self, state: SweepStateName = ST.complete, timeout: float = 60.0) -> None:
        n = len(self.statuses)
        self.post(cmd(SweepCommandCode.requestStart))
        assert self.wait_state(state, since=n, timeout=timeout), (
            f"no {state.name}: statuses={self.statuses[n:]!r} events={self.link_events!r}")

    def mark(self) -> int:
        """Position in the simulator log: later ``ids_since`` and ``texts_since`` start here."""
        return len(self.sim.command_log)

    def entries_since(self, mark: int) -> list[tuple[str | None, str]]:
        """(table id, text) of the commands after ``mark``, without the error-queue reads the link adds."""
        ids = self.sim.command_ids[mark:]
        texts = self.sim.command_log[mark:]
        return [(i, t) for i, t in zip(ids, texts, strict=False) if i != "errorQuery"]

    def texts_since(self, mark: int) -> list[str]:
        return [t for _, t in self.entries_since(mark)]

    def ids_since(self, mark: int) -> list[str | None]:
        return [i for i, _ in self.entries_since(mark)]

    def stop_worker(self) -> bool:
        ok = bool(self.worker.shutdown(timeout=20.0))
        self.pump()
        return ok


def switch_output_on(sim: SimInstrument) -> None:
    """Leave the simulated WaveGen output on, as an earlier session would (FRA-SAFE-04)."""
    with socket.create_connection((sim.host, sim.port), 2.0) as s:
        s.sendall(b"*CLS\n:WGEN:OUTPut 1\n:WGEN:OUTPut?\n")
        s.settimeout(2.0)
        s.recv(64)
    assert sim.output_is_on()


@contextmanager
def rig(
    *,
    sim_params: dict[str, Any] | None = None,
    script: Callable[[int, AcquireRequest], str | None] | None = None,
    settle_wait: Callable[[float], None] | None = None,
    output_on_at_start: bool = False,
    start_worker: bool = True,
    wavegen_factory: Callable[[Any, Any], Any] | None = None,
    **settings_over: object,
) -> Iterator[Rig]:
    """Loopback simulator plus a started SweepWorker (real link, WaveGenControl, ScopeAcquisition).
    The link and the acquirer are wrapped to record threads, open requests and acquire calls."""
    api = sweep_api()
    params: dict[str, Any] = {"dut": RcDut()}
    params.update(sim_params or {})
    with running_sim(**params) as sim:
        if output_on_at_start:
            switch_output_on(sim)
        settings = make_settings(sim, **settings_over)
        sink = PointSink()
        timeline: list[tuple[str, float]] = []
        holder: dict[str, Any] = {}

        def link_factory(events: Any) -> RecordingLink:
            link = RecordingLink(InstrumentLink(events, command_timeout=settings.commandTimeout or 1.0))
            holder["link"] = link
            return link

        def acquire_factory(service: Any, s: Settings) -> ScriptedAcquire:
            acq = ScriptedAcquire(ScopeAcquisition(service, s), sim, script, timeline)
            holder["acq"] = acq
            return acq

        def wait(seconds: float) -> None:
            timeline.append(("settle", float(seconds)))
            if settle_wait is not None:
                settle_wait(seconds)

        worker = api.SweepWorker(
            settings, points=sink, link_factory=link_factory, acquire_factory=acquire_factory,
            wavegen_factory=wavegen_factory,
            settle_wait=wait if settle_wait is not None else None,
        )
        r = Rig(sim=sim, settings=settings, worker=worker, sink=sink, timeline=timeline, holder=holder)
        if start_worker:
            worker.start()
        try:
            yield r
        finally:
            try:
                worker.shutdown(timeout=20.0)
            except Exception:  # noqa: BLE001 - a failing shutdown must not hide the test failure
                pass
