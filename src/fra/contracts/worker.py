"""WorkerFacade: the one contract between a front end and the measurement worker.

One worker thread owns InstrumentLink and SweepEngine (FRA-LINK-08). The GUI
(MainWindow) and the command-line front end (CliFrontEnd) use only this
facade; they never do instrument I/O. The sweep engine part implements it;
this module is a Protocol only (no threads, no I/O). It realises the Decisions
on Software::SweepEngine (one worker; post a SweepCommand or a SweepConfig;
the facade semantics) and FRA-SWP-15 to FRA-SWP-19; the desk has no separate
interface item for it.

The facade carries commands, status events and points only. The ResultStore
snapshot and the ExportPort are not part of it: the composition root (fra.app)
hands those objects to the GUI and the CLI.

Semantics (each one a desk requirement; the behaviour is the worker's):

- FRA-SWP-17, host and port: the instrument address reaches the worker only
  inside a SweepConfig (SweepConfig.hostAddress, SweepConfig.tcpPort) posted
  before the connect request. A connect request is
  SweepCommand(code=requestConnect) and carries no address; with no accepted
  SweepConfig it is refused with an error event. So identify posts
  SweepConfig(hostAddress=..., tcpPort=...) and then requestConnect.
- FRA-SWP-15, setup while running: a SweepConfig posted while a sweep runs is
  refused with an error event, and the running sweep stays unchanged.
- FRA-SWP-16, start: requestStart carries no setup and uses the last accepted
  SweepConfig; with none ever accepted the start is refused with an error event.
- FRA-SWP-18, drains after shutdown: drain_status and drain_points stay valid
  after shutdown returns. Items the worker produced can still be drained,
  including the last SweepStatus with its outputStateUnknown flag, which a
  front end reads to choose its exit code.
- FRA-SWP-19, shutdown result: shutdown returns True when the worker ended
  within the wait and False when the wait timed out, so a join timeout is
  never silent; outputStateUnknown in the last status stays the signal for the
  WaveGen output.

Every "error event" above is a LinkEvent of kind error (LinkEventKind.error)
that the front end reads from drain_status; its detail says why the command
was refused. The connected LinkEvent from drain_status carries the instrument
identification (LinkEvent.identification).
"""
from __future__ import annotations

from typing import Protocol, runtime_checkable

from .items import LinkEvent, MeasurementPoint, SweepCommand, SweepConfig, SweepStatus


@runtime_checkable
class WorkerFacade(Protocol):
    def post_command(self, cmd: SweepCommand | SweepConfig) -> None:
        """Queue a SweepCommand or a SweepConfig for the worker (ControlPort.command).
        Thread-safe, non-blocking. A SweepConfig is a setup message of its own,
        separate from start; it is refused while a sweep runs (FRA-SWP-15)."""
        ...

    def drain_status(self) -> list[SweepStatus | LinkEvent]:
        """Return and remove the queued status and link events, oldest first.
        Non-blocking; safe from the GUI or CLI thread; still valid after
        shutdown (FRA-SWP-18)."""
        ...

    def drain_points(self) -> list[MeasurementPoint]:
        """Return and remove the queued points, oldest first. Non-blocking;
        still valid after shutdown (FRA-SWP-18)."""
        ...

    def start(self) -> None:
        """Start the worker."""
        ...

    def shutdown(self, timeout: float | None = None) -> bool:
        """Post AppExitRequested, let SafeOff run, join the worker within
        timeout seconds (None waits). Idempotent. Returns True when the worker
        ended within the wait, False when the wait timed out (FRA-SWP-19)."""
        ...
