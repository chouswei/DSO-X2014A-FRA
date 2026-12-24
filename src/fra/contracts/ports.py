"""Port defs of FraModel::Interfaces (SysMLEdge desk dso-x2014a-fra) as Protocols.

Rule: each Protocol is the call surface of the side that RECEIVES the port's
request flow; a reply flow is the return value. A port with only an out flow
(LinkEventPort, PointPort) is the receiver's callback. Calls are synchronous
and run on the one worker thread (FRA-LINK-08); no Protocol here does I/O.

PcHost wiring (Hardware::PcHost connections; the composition root wires them):
  mainWindow.ctl            -> sweepEngine.ctl          ControlPort
  sweepEngine.link          -> instrumentLink.ctl       LinkControl
  instrumentLink.events     -> sweepEngine.linkEvents   LinkEventPort
  sweepEngine.wg            -> waveGenControl.ctl       WaveGenPort
  sweepEngine.acq           -> scopeAcquisition.acq     AcquirePort
  sweepEngine.pts           -> resultStore.ingest       PointPort
  waveGenControl.link, scopeAcquisition.link -> instrumentLink.svc  LinkService
  instrumentLink.lan        -> DsoX2014A.lan            EthernetPort
  mainWindow.exportReq      -> csvExporter.req          ExportPort
"""
from __future__ import annotations

from typing import Protocol, runtime_checkable

from .items import (
    AcquireFault,
    AcquireRequest,
    CloseRequest,
    ExportReply,
    ExportRequest,
    LinkEvent,
    MeasurementPoint,
    OpenReply,
    OpenRequest,
    OutputReply,
    ScpiCommand,
    ScpiReply,
    StimulusSetting,
    SweepCommand,
    SweepConfig,
    SweepStatus,
)


@runtime_checkable
class EthernetPort(Protocol):
    """Interfaces::EthernetPort {out tx: ScpiCommand; in rx: ScpiReply}.
    Implemented by the instrument end (the DSO or the simulator)."""

    def transact(self, tx: ScpiCommand) -> ScpiReply | None:
        """Send one command; return its reply, or None when none is expected."""
        ...


@runtime_checkable
class LinkService(Protocol):
    """Interfaces::LinkService {in cmd: ScpiCommand; out reply: ScpiReply}.
    Implemented by InstrumentLink.svc; used by WaveGenControl and ScopeAcquisition."""

    def exchange(self, cmd: ScpiCommand) -> ScpiReply:
        ...


@runtime_checkable
class LinkControl(Protocol):
    """Interfaces::LinkControl {in open; in close; out openReply}.
    Implemented by InstrumentLink.ctl; used by SweepEngine.link."""

    def open(self, request: OpenRequest) -> OpenReply:
        ...

    def close(self, request: CloseRequest) -> None:
        ...


@runtime_checkable
class LinkEventPort(Protocol):
    """Interfaces::LinkEventPort {out evt: LinkEvent}.
    Implemented by SweepEngine.linkEvents; InstrumentLink calls it."""

    def on_link_event(self, evt: LinkEvent) -> None:
        ...


@runtime_checkable
class WaveGenPort(Protocol):
    """Interfaces::WaveGenPort {in setting: StimulusSetting; out reply: OutputReply}.
    Implemented by WaveGenControl.ctl."""

    def apply(self, setting: StimulusSetting) -> OutputReply:
        ...


@runtime_checkable
class AcquirePort(Protocol):
    """Interfaces::AcquirePort {in request; out result: MeasurementPoint; out fault}.
    Implemented by ScopeAcquisition.acq. Returns (point, fault): a failed or
    sampling-refused acquisition gives (None, fault); a clipped one gives the
    point with clipped=True and a clipped fault; a clean one (point, None)."""

    def acquire(
        self, request: AcquireRequest
    ) -> tuple[MeasurementPoint | None, AcquireFault | None]:
        ...


@runtime_checkable
class ControlPort(Protocol):
    """Interfaces::ControlPort {in config; in command; out status}.
    Implemented by SweepEngine.ctl (inside the worker; front ends reach it only
    through the WorkerFacade)."""

    def configure(self, config: SweepConfig) -> None:
        ...

    def command(self, command: SweepCommand) -> None:
        ...

    def status(self) -> SweepStatus:
        ...


@runtime_checkable
class PointPort(Protocol):
    """Interfaces::PointPort {out point: MeasurementPoint}.
    Implemented by ResultStore.ingest; SweepEngine.pts calls it."""

    def on_point(self, point: MeasurementPoint) -> None:
        ...


@runtime_checkable
class ExportPort(Protocol):
    """Interfaces::ExportPort {out request: ExportRequest; in reply: ExportReply}.
    Implemented by CsvExporter.req; MainWindow.exportReq calls it."""

    def export(self, request: ExportRequest) -> ExportReply:
        ...
