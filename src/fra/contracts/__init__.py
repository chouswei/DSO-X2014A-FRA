"""Shared contracts of the FRA app (SysMLEdge desk dso-x2014a-fra): the Items
enums and dataclasses, the Interfaces port Protocols, the WorkerFacade and the
SCPI command table (import fra.contracts.scpi_table). Data and Protocols only:
no I/O, no threads. Other parts consume this package and do not change it.

Front-end wiring: the WorkerFacade carries commands, status events and points
only. The ResultStore snapshot and the ExportPort (CsvExporter.req) reach the
GUI and the CLI from the composition root (fra.app, Hardware::PcHost), not
through the facade."""
from .enums import (
    AcquireFaultKind,
    AcquireResult,
    CliCommand,
    CliExitCode,
    CommandResult,
    ExportOutcome,
    GuiDisplayState,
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
from .items import (
    AcquireFault,
    AcquireRequest,
    AnalogWave,
    CliResult,
    CloseRequest,
    CsvLayout,
    ExportReply,
    ExportRequest,
    InstrumentLimits,
    LinkEvent,
    MeasurementPoint,
    OpenReply,
    OpenRequest,
    OutputReply,
    ScpiCommand,
    ScpiReply,
    SkewCorrection,
    StimulusSetting,
    SweepCommand,
    SweepConfig,
    SweepStatus,
    WaveformRecord,
)
from .ports import (
    AcquirePort,
    ControlPort,
    EthernetPort,
    ExportPort,
    LinkControl,
    LinkEventPort,
    LinkService,
    PointPort,
    WaveGenPort,
)
from .worker import WorkerFacade

__all__ = [
    "AcquireFault", "AcquireFaultKind", "AcquirePort", "AcquireRequest", "AcquireResult",
    "AnalogWave", "CliCommand", "CliExitCode", "CliResult", "CloseRequest", "CommandResult",
    "ControlPort", "CsvLayout", "EthernetPort", "ExportOutcome", "ExportPort", "ExportReply",
    "ExportRequest", "GuiDisplayState", "InstrumentLimits", "LinkControl", "LinkEvent",
    "LinkEventKind", "LinkEventPort", "LinkService", "MeasurementPoint", "OpenReply",
    "OpenRequest", "OpenResult", "OutputLoad", "OutputReply", "PointPort", "ProbeRatio",
    "ScpiCommand", "ScpiReply", "SelfCheckResult", "SetOutputResult", "SkewCorrection",
    "StartRefusal", "StimulusSetting", "SweepCommand", "SweepCommandCode", "SweepConfig",
    "SweepFault", "SweepStateName", "SweepStatus", "WaveGenPort", "WaveformRecord",
    "WorkerFacade",
]
