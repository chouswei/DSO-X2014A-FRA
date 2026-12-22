"""WorkerFacade: the one contract between a front end and the measurement worker.

One worker thread owns InstrumentLink and SweepEngine (FRA-LINK-08). The GUI
(T8) and the CLI (T12) use only this facade; they never do instrument I/O.
T6 implements it; this module is a Protocol only (no threads, no I/O).

The facade input is the ControlPort input: a SweepCommand, or a SweepConfig
(ControlPort.config) posted before requestConfigure / requestStart.
The connected LinkEvent from drain_status carries the instrument
identification (LinkEvent.identification, code-side extra).
"""
from __future__ import annotations

from typing import Protocol, runtime_checkable

from .items import LinkEvent, MeasurementPoint, SweepCommand, SweepConfig, SweepStatus


@runtime_checkable
class WorkerFacade(Protocol):
    def post_command(self, cmd: SweepCommand | SweepConfig) -> None:
        """Queue a command or a config for the worker. Thread-safe, non-blocking."""
        ...

    def drain_status(self) -> list[SweepStatus | LinkEvent]:
        """Return and remove the queued status and link events, oldest first.
        Non-blocking; safe from the GUI or CLI thread."""
        ...

    def drain_points(self) -> list[MeasurementPoint]:
        """Return and remove the queued points, oldest first. Non-blocking."""
        ...

    def start(self) -> None:
        """Start the worker."""
        ...

    def shutdown(self, timeout: float | None = None) -> None:
        """Post AppExitRequested, let SafeOff run, join the worker within
        timeout seconds (None waits). Idempotent."""
        ...
