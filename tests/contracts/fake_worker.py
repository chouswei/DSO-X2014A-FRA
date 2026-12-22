"""A small in-memory WorkerFacade that behaves as the contract in fra.contracts.worker says.

Later parts' tests (front ends, composition root) can import it instead of writing their
own fake: ``from tests.contracts.fake_worker import FakeWorker``. No threads, no I/O: a
command is handled at once and its events are queued for the drains.

Behaviour (FRA-SWP-15 to FRA-SWP-19, FRA-SWP-17 for connect):

- A SweepConfig posted while a sweep runs is refused with LinkEvent(kind=error,
  detail=reason); the running sweep keeps its setup.
- requestStart carries no setup and uses the last accepted SweepConfig; with none ever
  accepted it is refused with the same kind of error event.
- requestConnect is refused with an error event unless an accepted SweepConfig holds
  hostAddress and tcpPort.
- drain_status and drain_points still return queued items after shutdown.
- shutdown returns True when the worker ended within the wait, False on a timeout, and
  is idempotent. Set ``hang_on_shutdown`` to make the worker miss a finite wait.
"""
from __future__ import annotations

from fra.contracts import (
    LinkEvent,
    LinkEventKind,
    MeasurementPoint,
    SweepCommand,
    SweepCommandCode,
    SweepConfig,
    SweepStateName,
    SweepStatus,
)


class FakeWorker:
    def __init__(self, *, hang_on_shutdown: bool = False) -> None:
        self.hang_on_shutdown = hang_on_shutdown
        self.started = False
        self.shutdown_calls = 0
        self.accepted: SweepConfig | None = None  # last accepted setup
        self.running_config: SweepConfig | None = None  # setup of the running sweep
        self.connected = False
        self._status: list[SweepStatus | LinkEvent] = []
        self._points: list[MeasurementPoint] = []
        self._ended = False

    # --- WorkerFacade -------------------------------------------------------------------------

    def post_command(self, cmd: SweepCommand | SweepConfig) -> None:
        if isinstance(cmd, SweepConfig):
            self._setup(cmd)
        elif cmd.code is SweepCommandCode.requestConnect:
            self._connect()
        elif cmd.code is SweepCommandCode.requestStart:
            self._start_sweep()
        elif cmd.code is SweepCommandCode.requestStop:
            self.finish_sweep()

    def drain_status(self) -> list[SweepStatus | LinkEvent]:
        out, self._status = self._status, []
        return out

    def drain_points(self) -> list[MeasurementPoint]:
        out, self._points = self._points, []
        return out

    def start(self) -> None:
        self.started = True

    def shutdown(self, timeout: float | None = None) -> bool:
        self.shutdown_calls += 1
        if self._ended:
            return True
        if self.hang_on_shutdown and timeout is not None:
            return False
        self._ended = True
        self.running_config = None
        self._status.append(SweepStatus(stateName=SweepStateName.idle, outputStateUnknown=False))
        return True

    # --- test helpers (not part of the facade) -------------------------------------------------

    @property
    def sweeping(self) -> bool:
        return self.running_config is not None

    def produce_point(self, point: MeasurementPoint) -> None:
        self._points.append(point)

    def finish_sweep(self) -> None:
        if self.running_config is not None:
            self.running_config = None
            self._status.append(SweepStatus(stateName=SweepStateName.complete, outputStateUnknown=False))

    # --- behaviour -----------------------------------------------------------------------------

    def _refuse(self, reason: str) -> None:
        self._status.append(LinkEvent(kind=LinkEventKind.error, detail=reason))

    def _setup(self, cfg: SweepConfig) -> None:
        if self.sweeping:
            self._refuse("setup refused: a sweep is running")
            return
        self.accepted = cfg

    def _connect(self) -> None:
        cfg = self.accepted
        if cfg is None or cfg.hostAddress is None or cfg.tcpPort is None:
            self._refuse("connect refused: no setup with host and port accepted")
            return
        self.connected = True
        self._status.append(LinkEvent(kind=LinkEventKind.connected, identification="MAKER,MODEL,SN,1.0"))

    def _start_sweep(self) -> None:
        if self.accepted is None:
            self._refuse("start refused: no setup accepted")
            return
        if self.sweeping:
            self._refuse("start refused: a sweep is running")
            return
        self.running_config = self.accepted
        self._status.append(SweepStatus(stateName=SweepStateName.sweeping, outputStateUnknown=False))
