"""Enums of FraModel::Items (SysMLEdge desk dso-x2014a-fra).

Member names are the desk literal names, spelled as on the desk; each member's
value is the same string, so JSON output (CliResult, settings) can use ``.value``.
"""
from __future__ import annotations

import enum


class SweepCommandCode(enum.Enum):
    """FraModel::Items::SweepCommandCode (mapping to events: see SweepCommand)."""

    requestConnect = "requestConnect"
    requestDisconnect = "requestDisconnect"
    requestStart = "requestStart"
    requestStop = "requestStop"
    requestReset = "requestReset"
    requestConfigure = "requestConfigure"
    requestAppExit = "requestAppExit"


class SweepFault(enum.Enum):
    """FraModel::Items::SweepFault."""

    startRefused = "startRefused"
    connectFailed = "connectFailed"
    linkError = "linkError"
    instrumentDisconnected = "instrumentDisconnected"
    acquisitionFailed = "acquisitionFailed"
    clipping = "clipping"
    retryLimitReached = "retryLimitReached"
    commandTimeout = "commandTimeout"
    pointTimeout = "pointTimeout"
    samplingRefused = "samplingRefused"


class SweepStateName(enum.Enum):
    """FraModel::Items::SweepStateName (SweepStatus.stateName)."""

    idle = "idle"
    connecting = "connecting"
    ready = "ready"
    sweeping = "sweeping"
    complete = "complete"
    failed = "failed"


class StartRefusal(enum.Enum):
    """FraModel::Items::StartRefusal: why a start was refused (FRA-SWP-06, -07, -14)."""

    refusedBadSettings = "refusedBadSettings"
    refusedInstrumentLimit = "refusedInstrumentLimit"
    refusedStimulusLimit = "refusedStimulusLimit"
    refusedLimitsUnset = "refusedLimitsUnset"
    refusedNotReady = "refusedNotReady"


class CommandResult(enum.Enum):
    """FraModel::Items::CommandResult."""

    applied = "applied"
    refused = "refused"
    linkDead = "linkDead"
    timedOut = "timedOut"


class AcquireResult(enum.Enum):
    """FraModel::Items::AcquireResult."""

    acquired = "acquired"
    acquisitionFailed = "acquisitionFailed"
    clipped = "clipped"
    linkDead = "linkDead"
    timedOut = "timedOut"
    samplingRefused = "samplingRefused"


class ExportOutcome(enum.Enum):
    """FraModel::Items::ExportOutcome."""

    exported = "exported"
    refusedNoPoints = "refusedNoPoints"
    refusedPathInvalid = "refusedPathInvalid"
    refusedWriteFailed = "refusedWriteFailed"
    refusedFileExists = "refusedFileExists"


# FraModel::Items::SelfCheckResult. The desk literal ``pass`` is a Python
# keyword, so the functional form keeps the desk name: SelfCheckResult["pass"].
SelfCheckResult = enum.Enum(
    "SelfCheckResult",
    [("pass", "pass"), ("fail", "fail"), ("notChecked", "notChecked")],
    module=__name__,
)


class SetOutputResult(enum.Enum):
    """FraModel::Items::SetOutputResult: result of one set-output command."""

    applied = "applied"
    refused = "refused"
    linkDead = "linkDead"
    timedOut = "timedOut"


class OutputLoad(enum.Enum):
    """FraModel::Items::OutputLoad: load setting of the WaveGen output."""

    fiftyOhm = "fiftyOhm"
    highImpedance = "highImpedance"


class LinkEventKind(enum.Enum):
    """FraModel::Items::LinkEventKind."""

    connected = "connected"
    failed = "failed"
    error = "error"
    lost = "lost"
    timedOut = "timedOut"


class OpenResult(enum.Enum):
    """FraModel::Items::OpenResult."""

    opened = "opened"
    refusedByHost = "refusedByHost"
    timedOut = "timedOut"
    invalidAddress = "invalidAddress"


class AcquireFaultKind(enum.Enum):
    """FraModel::Items::AcquireFaultKind."""

    acquisitionFailed = "acquisitionFailed"
    clipped = "clipped"
    samplingRefused = "samplingRefused"


class ProbeRatio(enum.Enum):
    """FraModel::Items::ProbeRatio: probe ratio of one scope channel (FRA-ACQ-10)."""

    x1 = "x1"
    x10 = "x10"


class CliCommand(enum.Enum):
    """FraModel::Items::CliCommand. Command-line spelling is an open owner decision."""

    identify = "identify"
    sweep = "sweep"
    selfCheck = "selfCheck"
    exportResults = "exportResults"
    status = "status"


class CliExitCode(enum.Enum):
    """FraModel::Items::CliExitCode. Keys only: the numbers are an open owner decision."""

    success = "success"
    usageError = "usageError"
    connectionFailure = "connectionFailure"
    sweepRefused = "sweepRefused"
    aborted = "aborted"
    safeStopFailed = "safeStopFailed"


class GuiDisplayState(enum.Enum):
    """FraModel::Items::GuiDisplayState (MainWindow.displayState)."""

    disconnected = "disconnected"
    connecting = "connecting"
    idle = "idle"
    sweeping = "sweeping"
    done = "done"
