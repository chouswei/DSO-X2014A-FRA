"""SweepWorker: the WorkerFacade over one worker thread that owns the link and the engine.

Front ends post SweepCommand and SweepConfig items from any thread; the worker thread takes them
in order and hands them to the SweepEngine. A posted stop (or disconnect, reset, app exit) sets the
abort flag at once from the posting thread (FRA-SWP-10), and while a sweep runs the engine takes
queued items only up to the first such command, so SafeOff runs ahead of what is queued behind it.
The link is made by ``link_factory`` on the worker thread, which therefore owns it (FRA-LINK-08).
"""
from __future__ import annotations

import threading
from collections import deque
from collections.abc import Callable
from typing import TypeVar

from fra.contracts import (
    InstrumentLimits,
    LinkEvent,
    LinkEventPort,
    LinkService,
    MeasurementPoint,
    PointPort,
    SweepCommand,
    SweepCommandCode,
    SweepConfig,
    SweepStatus,
    WaveGenPort,
)
from fra.instrument import ScopeAcquisition, WaveGenControl
from fra.link import InstrumentLink
from fra.settings import Settings

from .engine import (
    ABORTING_CODES,
    AcquireFactory,
    EngineLink,
    LinkFactory,
    ResettableAcquirer,
    SweepEngine,
    WaveGenFactory,
)

_T = TypeVar("_T")
_Item = SweepCommand | SweepConfig


def _is_aborting(item: _Item) -> bool:
    return isinstance(item, SweepCommand) and item.code in ABORTING_CODES


def _drain(queue: deque[_T]) -> list[_T]:
    out: list[_T] = []
    while True:
        try:
            out.append(queue.popleft())
        except IndexError:
            return out


class SweepWorker:
    """WorkerFacade: post_command, drain_status, drain_points, start, shutdown."""

    def __init__(
        self,
        settings: Settings,
        *,
        points: PointPort | None = None,
        link_factory: LinkFactory | None = None,
        wavegen_factory: WaveGenFactory | None = None,
        acquire_factory: AcquireFactory | None = None,
        settle_wait: Callable[[float], None] | None = None,
    ) -> None:
        self._settings = settings
        self._cond = threading.Condition()
        self._inbox: deque[_Item] = deque()
        self._pending_aborts = 0
        self._abort = threading.Event()
        self._status_out: deque[SweepStatus | LinkEvent] = deque()
        self._points_out: deque[MeasurementPoint] = deque()
        self._thread: threading.Thread | None = None
        self._exit_posted = False
        self._engine = SweepEngine(
            settings,
            emit=self._status_out.append,
            publish=self._points_out.append,
            abort=self._abort,
            link_factory=link_factory if link_factory is not None else self._default_link,
            wavegen_factory=wavegen_factory if wavegen_factory is not None else _default_wavegen,
            acquire_factory=acquire_factory if acquire_factory is not None else _default_acquirer,
            points=points,
            poll=self._poll,
            settle_wait=settle_wait,
        )

    # ----- WorkerFacade ----------------------------------------------------------------------

    def post_command(self, cmd: SweepCommand | SweepConfig) -> None:
        with self._cond:
            if _is_aborting(cmd):
                self._pending_aborts += 1
                self._abort.set()
            self._inbox.append(cmd)
            self._cond.notify()

    def drain_status(self) -> list[SweepStatus | LinkEvent]:
        return _drain(self._status_out)

    def drain_points(self) -> list[MeasurementPoint]:
        return _drain(self._points_out)

    def start(self) -> None:
        with self._cond:
            if self._thread is not None:
                return
            self._thread = threading.Thread(target=self._run, name="fra-sweep-worker", daemon=True)
        self._thread.start()

    def shutdown(self, timeout: float | None = None) -> bool:
        with self._cond:
            thread = self._thread
            post_exit = thread is not None and not self._exit_posted
            self._exit_posted = True
        if thread is None:
            return True
        if post_exit:
            self.post_command(SweepCommand(code=SweepCommandCode.requestAppExit))
        thread.join(timeout)
        return not thread.is_alive()

    # ----- the worker thread -----------------------------------------------------------------

    def _run(self) -> None:
        engine = self._engine
        while not engine.exited:
            with self._cond:
                while not self._inbox:
                    self._cond.wait()
                item = self._inbox.popleft()
            try:
                if isinstance(item, SweepConfig):
                    engine.configure(item)
                else:
                    engine.command(item)
            finally:
                if _is_aborting(item):
                    with self._cond:
                        self._pending_aborts -= 1
                        if self._pending_aborts == 0:
                            self._abort.clear()

    def _poll(self) -> _Item | None:
        """The next queued item for a running sweep, or None at an aborting command."""
        with self._cond:
            if not self._inbox or _is_aborting(self._inbox[0]):
                return None
            return self._inbox.popleft()

    def _default_link(self, events: LinkEventPort) -> EngineLink:
        timeout = self._settings.commandTimeout
        assert timeout is not None  # the engine refuses a connect while it is unset
        return InstrumentLink(events, command_timeout=timeout)


def _default_wavegen(service: LinkService, limits: InstrumentLimits) -> WaveGenPort:
    return WaveGenControl(service, limits)


def _default_acquirer(service: LinkService, settings: Settings) -> ResettableAcquirer:
    return ScopeAcquisition(service, settings)
