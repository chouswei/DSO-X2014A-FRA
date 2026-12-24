"""Command-line front end of the FRA app (CliFrontEnd, FRA-CLI-01..10).

The CLI drives the measurement worker only through the WorkerFacade (post_command, drain_status,
drain_points, start, shutdown). It owns no link, sends no SCPI and imports no GUI toolkit. The worker
(``fra.sweep``) owns the instrument link on its own thread. The result store and the exporter come
from the composition root.

Every open desk decision is a named constant here, listed in ``PROVISIONAL_SPEC`` and in the
``PROVISIONAL_*`` constants below, so the owner's answer is a one-line edit.
"""
from __future__ import annotations

import argparse
import dataclasses
import json
import signal
import sys
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, NoReturn, TextIO

from fra.contracts import (
    CliCommand,
    CliExitCode,
    CliResult,
    ExportOutcome,
    ExportRequest,
    LinkEvent,
    LinkEventKind,
    MeasurementPoint,
    OutputLoad,
    ProbeRatio,
    SelfCheckResult,
    StartRefusal,
    SweepCommand,
    SweepCommandCode,
    SweepFault,
    SweepStateName,
    SweepStatus,
    WorkerFacade,
)
from fra.selfcheck import RcSelfCheck
from fra.settings import Settings, load
from fra.store import ResultStore

# --- provisional spec (open desk decisions the open CLI decisions) ------------------------------------------

# Exit code numbers: OPEN; six distinct integers, success is 0.
PROVISIONAL_EXIT_CODES: Mapping[CliExitCode, int] = {
    CliExitCode.success: 0,
    CliExitCode.usageError: 2,
    CliExitCode.connectionFailure: 3,
    CliExitCode.sweepRefused: 4,
    CliExitCode.aborted: 5,
    CliExitCode.safeStopFailed: 6,
}
# Command line spelling of the desk commands: OPEN.
PROVISIONAL_COMMANDS: Mapping[CliCommand, str] = {
    CliCommand.identify: "identify",
    CliCommand.sweep: "sweep",
    CliCommand.selfCheck: "self-check",
    CliCommand.exportResults: "export-results",
    CliCommand.status: "status",
}
# Option key -> flag. One value per option; progress and overwrite are switches. OPEN.
PROVISIONAL_OPTIONS: Mapping[str, str] = {
    "startFrequency": "--start-frequency",
    "stopFrequency": "--stop-frequency",
    "pointsPerDecade": "--points-per-decade",
    "amplitude": "--amplitude",
    "offset": "--offset",
    "outputLoad": "--output-load",
    "inputChannel": "--input-channel",
    "outputChannel": "--output-channel",
    "inputProbe": "--input-probe",
    "outputProbe": "--output-probe",
    "settleTime": "--settle-time",
    "averages": "--averages",
    "autoScale": "--auto-scale",  # value true or false (spelling not set by the desk)
    "hostAddress": "--host-address",
    "tcpPort": "--tcp-port",
    "settingsFile": "--settings-file",
    "progress": "--progress",
    "exportPath": "--export-path",
    "exportFormat": "--export-format",
    "overwrite": "--overwrite",
}
PROVISIONAL_EXPORT_FORMATS = ("csv", "json")
PROVISIONAL_SUBCOMMAND = "cli"

# Exit code of a sweep that ends failed without a start refusal: link faults read as a
# connection failure, every other fault as sweepRefused.
PROVISIONAL_LINK_FAULTS = frozenset({SweepFault.connectFailed, SweepFault.linkError,
                                     SweepFault.instrumentDisconnected, SweepFault.commandTimeout})
PROVISIONAL_FAILED_SWEEP_EXIT = CliExitCode.sweepRefused
PROVISIONAL_EXPORT_REFUSED_EXIT = CliExitCode.usageError  # any export refusal
PROVISIONAL_SELFCHECK_FAIL_EXIT = CliExitCode.sweepRefused  # selfCheck fail
PROVISIONAL_SELFCHECK_NOT_CHECKED_EXIT = CliExitCode.usageError  # selfCheck notChecked (inputs missing)
# Meaning of the status command: report the worker state (stateName), the stored point count; no connect.
PROVISIONAL_STATUS_MEANING = "worker state and stored point count, without a connect"
# The sweep is exported only when it ended complete.
PROVISIONAL_EXPORT_ONLY_COMPLETE = True

# Bounds of the waits (open decisions: the desk fixes no value). Used when the setting is unset.
DEFAULT_CONNECT_WAIT_MARGIN = 5.0  # s added to connectTimeout + commandTimeout for the connect wait
DEFAULT_STOP_WAIT = 5.0  # s, wait for the worker after requestStop when commandTimeout is unset
# PROVISIONAL (FRA-CLI-07): the off command's own timeout; the desk has no separate setting, so it is read
# as the per-command timeout. The stop wait is commandTimeout + this.
OFF_COMMAND_TIMEOUT_IS_COMMAND_TIMEOUT = True
DEFAULT_SHUTDOWN_WAIT = 10.0  # s, shutdown join when safeStopBound is unset
ERROR_GRACE = 2.0  # s a lone error event may stand without a status before the sweep counts as refused
POLL_INTERVAL = 0.02  # s between drains

_SETUP_FIELDS = ("startFrequency", "stopFrequency", "pointsPerDecade", "amplitude", "offset", "outputLoad",
                 "inputChannel", "outputChannel", "settleTime", "averages")
_FAIL_KINDS = frozenset({LinkEventKind.failed, LinkEventKind.lost, LinkEventKind.timedOut,
                         LinkEventKind.error})
_SETTLED_STATES = frozenset({SweepStateName.idle, SweepStateName.ready, SweepStateName.complete,
                             SweepStateName.failed})
_SETTING_OF_OPTION = {"hostAddress": "host"}  # option key -> Settings field when the names differ


@dataclass(frozen=True)
class CliSpec:
    provisional: bool
    subcommand: str
    commands: Mapping[CliCommand, str]
    exit_codes: Mapping[CliExitCode, int]
    options: Mapping[str, str]


PROVISIONAL_SPEC = CliSpec(
    provisional=True,
    subcommand=PROVISIONAL_SUBCOMMAND,
    commands=PROVISIONAL_COMMANDS,
    exit_codes=PROVISIONAL_EXIT_CODES,
    options=PROVISIONAL_OPTIONS,
)


class _UsageError(Exception):
    pass


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        raise _UsageError(message)


def _enum_type(enum_cls: type[OutputLoad] | type[ProbeRatio]) -> Callable[[str], Any]:
    def conv(text: str) -> Any:
        if text not in enum_cls.__members__:
            raise argparse.ArgumentTypeError(f"{text!r} is not one of {sorted(enum_cls.__members__)}")
        return enum_cls[text]
    return conv


def _bool_type(text: str) -> bool:
    if text.lower() in ("true", "1", "yes"):
        return True
    if text.lower() in ("false", "0", "no"):
        return False
    raise argparse.ArgumentTypeError(f"{text!r} is not true or false")


_VALUE_TYPES: dict[str, Callable[[str], Any]] = {
    "startFrequency": float, "stopFrequency": float, "pointsPerDecade": int, "amplitude": float,
    "offset": float, "outputLoad": _enum_type(OutputLoad), "inputChannel": int, "outputChannel": int,
    "inputProbe": _enum_type(ProbeRatio), "outputProbe": _enum_type(ProbeRatio), "settleTime": float,
    "averages": int, "autoScale": _bool_type, "hostAddress": str, "tcpPort": int, "settingsFile": str,
    "exportPath": str, "exportFormat": str,
}
_SWITCHES = ("progress", "overwrite")


def _build_parser() -> argparse.ArgumentParser:
    spec = PROVISIONAL_SPEC
    parser = _Parser(prog=f"fra {spec.subcommand}", add_help=False, allow_abbrev=False, exit_on_error=False)
    parser.add_argument("command", choices=sorted(spec.commands.values()))
    for key, conv in _VALUE_TYPES.items():
        if key == "exportFormat":
            parser.add_argument(spec.options[key], dest=key, choices=PROVISIONAL_EXPORT_FORMATS)
        else:
            parser.add_argument(spec.options[key], dest=key, type=conv)
    for key in _SWITCHES:
        parser.add_argument(spec.options[key], dest=key, action="store_true")
    return parser


# --- the session ------------------------------------------------------------------------------------------

WorkerFactory = Callable[[Settings], WorkerFacade]


def _default_worker_factory(store: ResultStore) -> WorkerFactory:
    def factory(settings: Settings) -> WorkerFacade:
        from fra.sweep import SweepWorker  # the worker owns the link; the CLI never opens one

        return SweepWorker(settings, points=store)
    return factory


class CliSession:
    """One CLI invocation: the commands are methods on this one object."""

    def __init__(self, settings: Settings, facade: WorkerFacade | None, store: ResultStore, exporter: Any,
                 out: TextIO, err: TextIO, stop: threading.Event, *, progress: bool, overwrite: bool,
                 export_path: str | None, export_format: str | None, json_exporter: Any = None) -> None:
        self.json_exporter = json_exporter
        self.settings = settings
        self.facade = facade
        self.store = store
        self.exporter = exporter
        self.out = out
        self.err = err
        self.stop = stop
        self.progress = progress
        self.overwrite = overwrite
        self.export_path = export_path
        self.export_format = export_format
        self.stopped = False
        self.points_seen = 0
        self.last_status: SweepStatus | None = None
        self.any_unknown = False
        self.last_fault: SweepFault | None = None
        self.start_refusal: StartRefusal | None = None
        self.identification: str | None = None
        self.event_failures: list[LinkEvent] = []
        self.shutdown_ok = True

    # --- output --------------------------------------------------------------------------------------

    def log(self, text: str) -> None:
        self.err.write(text + "\n")
        self.err.flush()

    def emit(self, result: CliResult) -> int:
        code = PROVISIONAL_EXIT_CODES[result.exitCode]
        doc: dict[str, Any] = {
            "command": result.command.value,
            "ok": result.ok,
            "exitCode": code,
            "startRefusal": result.startRefusal.value if result.startRefusal else None,
            "lastFault": result.lastFault.value if result.lastFault else None,
            "outputStateUnknown": result.outputStateUnknown,
            "selfCheckResult": result.selfCheckResult.value if result.selfCheckResult else None,
            "pointCount": result.pointCount,
            "detail": result.detail,
        }
        write_json(self.out, doc)
        return code

    # --- worker plumbing -------------------------------------------------------------------------------

    def _post(self, code: SweepCommandCode) -> None:
        assert self.facade is not None
        self.facade.post_command(SweepCommand(code=code))

    def _drain(self) -> list[SweepStatus | LinkEvent]:
        """One drain of points and status; updates the session record; returns the new items."""
        assert self.facade is not None
        for p in self.facade.drain_points():
            self.points_seen += 1
            if self.progress:
                write_json(self.out, dataclasses.asdict(p))
        items = self.facade.drain_status()
        for item in items:
            if isinstance(item, SweepStatus):
                self.last_status = item
                self.any_unknown = self.any_unknown or item.outputStateUnknown
                if item.lastFault is not None:
                    self.last_fault = item.lastFault
                if item.startRefusal is not None:
                    self.start_refusal = item.startRefusal
            else:
                if item.identification is not None:
                    self.identification = item.identification
                if item.kind in _FAIL_KINDS:
                    self.event_failures.append(item)
                    self.log(f"{item.kind.name}: {item.detail}")
        self._check_stop()
        return items

    def _check_stop(self) -> None:
        if not self.stopped and self.stop.is_set():
            self.stopped = True
            self._post(SweepCommandCode.requestStop)
            command_timeout = self.settings.commandTimeout or DEFAULT_STOP_WAIT
            off_timeout = command_timeout if OFF_COMMAND_TIMEOUT_IS_COMMAND_TIMEOUT else 0.0
            self.stop_deadline = time.monotonic() + command_timeout + off_timeout

    stop_deadline = 0.0

    def _wait(self, done: Callable[[list[SweepStatus | LinkEvent]], bool], deadline: float | None) -> bool:
        """Drain until ``done(new_items)`` is true, the stop wait ends, or the deadline passes.
        Returns True when done."""
        while True:
            items = self._drain()
            if done(items):
                return True
            if self.stopped:
                if time.monotonic() >= self.stop_deadline or self._settled_after_stop(items):
                    return False
            elif deadline is not None and time.monotonic() >= deadline:
                return False
            time.sleep(POLL_INTERVAL)

    def _settled_after_stop(self, items: list[SweepStatus | LinkEvent]) -> bool:
        return any(isinstance(i, SweepStatus) and i.stateName in _SETTLED_STATES for i in items)

    def _begin(self, command: CliCommand) -> bool:
        """Start the worker, post the setup, connect, and wait for the connect. False: not connected."""
        assert self.facade is not None
        self.facade.start()
        self.facade.post_command(self.settings.to_sweep_config())
        missing = self._missing(command)
        if missing:  # the setup went to the worker as given; the CLI names what is absent (FRA-CLI-06)
            self.log("usage error: missing " + ", ".join(missing))
            self.missing = missing
            return False
        self._post(SweepCommandCode.requestConnect)
        s = self.settings
        deadline = time.monotonic() + (s.connectTimeout or 0.0) + (s.commandTimeout or 0.0) \
            + DEFAULT_CONNECT_WAIT_MARGIN
        mark = len(self.event_failures)
        ok = self._wait(lambda _items: self.identification is not None or len(self.event_failures) > mark,
                        deadline)
        return ok and self.identification is not None

    missing: list[str] = []

    def _missing(self, command: CliCommand) -> list[str]:
        names = list(_SETUP_FIELDS) if command is CliCommand.sweep else []
        out = [k for k in names if getattr(self.settings, k) is None]
        if self.settings.host is None:
            out.append("hostAddress")
        return out

    def _usage_exit(self, command: CliCommand) -> int:
        return self.emit(self._result(command, False, CliExitCode.usageError,
                                      detail="missing setting: " + ", ".join(self.missing)))

    def _finish_worker(self) -> None:
        assert self.facade is not None
        self.shutdown_ok = bool(self.facade.shutdown(self.settings.safeStopBound or DEFAULT_SHUTDOWN_WAIT))
        self._drain()  # FRA-SWP-18: the last status is still readable after shutdown

    def _unknown(self) -> bool:
        return self.any_unknown or not self.shutdown_ok

    # --- commands ---------------------------------------------------------------------------------------

    def identify(self) -> int:
        connected = self._begin(CliCommand.identify)
        if connected:
            self._post(SweepCommandCode.requestDisconnect)
        self._finish_worker()
        if self.missing:
            return self._usage_exit(CliCommand.identify)
        if self.stopped:
            return self.emit(self._result(CliCommand.identify, False, self._abort_code(),
                                          detail="stopped"))
        if connected:
            return self.emit(self._result(CliCommand.identify, True, CliExitCode.success,
                                          detail=self.identification))
        return self.emit(self._result(CliCommand.identify, False, CliExitCode.connectionFailure,
                                      detail=self._failure_text() or "no reply from the worker"))

    def sweep(self) -> int:
        connected = self._begin(CliCommand.sweep)
        complete = False
        if connected and not self.stopped:
            complete = self._run_sweep()
        self._finish_worker()
        if self.missing:
            return self._usage_exit(CliCommand.sweep)
        if self.stopped:
            return self.emit(self._result(CliCommand.sweep, False, self._abort_code(), detail="stopped"))
        if self._unknown():
            return self.emit(self._result(CliCommand.sweep, False, CliExitCode.safeStopFailed,
                                          detail="the output state is unknown"))
        if not connected:
            return self.emit(self._result(CliCommand.sweep, False, CliExitCode.connectionFailure,
                                          detail=self._failure_text() or "no connection"))
        if self.start_refusal is not None:
            return self.emit(self._result(CliCommand.sweep, False, CliExitCode.sweepRefused,
                                          detail=self._failure_text()))
        if not complete:
            link = self.last_fault in PROVISIONAL_LINK_FAULTS
            code = CliExitCode.connectionFailure if link else PROVISIONAL_FAILED_SWEEP_EXIT
            return self.emit(self._result(CliCommand.sweep, False, code, detail=self._failure_text()))
        if self.export_path is not None:
            return self._export_after_sweep()
        return self.emit(self._result(CliCommand.sweep, True, CliExitCode.success))

    def _run_sweep(self) -> bool:
        """Start, run to a terminal status. True when the sweep ended complete."""
        self._post(SweepCommandCode.requestStart)
        error_since: list[float] = []

        def terminal(items: list[SweepStatus | LinkEvent]) -> bool:
            st = self.last_status
            if st is not None and (st.stateName in (SweepStateName.complete, SweepStateName.failed)
                                   or st.startRefusal is not None):
                return True
            if any(isinstance(i, LinkEvent) and i.kind in _FAIL_KINDS for i in items):
                error_since.append(time.monotonic())
            return bool(error_since) and time.monotonic() - error_since[0] > ERROR_GRACE

        self._wait(terminal, None)
        st = self.last_status
        return st is not None and st.stateName is SweepStateName.complete and not self.stopped

    def _failure_text(self) -> str | None:
        parts = [f"{e.kind.name}: {e.detail}" for e in self.event_failures]
        return "; ".join(parts) or None

    def _abort_code(self) -> CliExitCode:
        return CliExitCode.safeStopFailed if self._unknown() else CliExitCode.aborted

    def _result(self, command: CliCommand, ok: bool, code: CliExitCode, *, detail: str | None = None,
                count: int | None = None, check: Any = None) -> CliResult:
        has_worker = self.facade is not None and command in (CliCommand.identify, CliCommand.sweep,
                                                             CliCommand.status)
        return CliResult(
            command=command, ok=ok, exitCode=code,
            startRefusal=self.start_refusal,
            lastFault=self.last_fault,
            outputStateUnknown=self._unknown() if has_worker else False,
            selfCheckResult=check,
            pointCount=count if count is not None else (self.points_seen if command is CliCommand.sweep
                                                        else None),
            detail=detail,
        )

    def self_check(self) -> int:
        points: list[MeasurementPoint] = self.store.snapshot()
        verdict = RcSelfCheck(self.settings).check(points)
        if verdict.name == "pass":
            return self.emit(self._result(CliCommand.selfCheck, True, CliExitCode.success, check=verdict,
                                          count=len(points)))
        code = (PROVISIONAL_SELFCHECK_NOT_CHECKED_EXIT if verdict is SelfCheckResult["notChecked"]
                else PROVISIONAL_SELFCHECK_FAIL_EXIT)
        return self.emit(self._result(CliCommand.selfCheck, False, code, check=verdict, count=len(points),
                                      detail=f"selfCheck {verdict.name}"))

    def _export(self) -> tuple[bool, str | None]:
        n = len(self.store.snapshot())
        if self.export_path is None:
            return False, "usage: exportPath is required"
        fmt = self.export_format or "csv"
        if fmt not in PROVISIONAL_EXPORT_FORMATS:
            return False, f"usage: unknown exportFormat {fmt}"
        exporter = self.json_exporter if fmt == "json" else self.exporter
        if exporter is None:
            return False, "usage: no exporter is available"
        reply = exporter.export(ExportRequest(path=self.export_path, overwriteConfirmed=self.overwrite))
        if reply.result is ExportOutcome.exported:
            return True, f"exported {n} points to {self.export_path}"
        return False, reply.result.value

    def export_results(self) -> int:
        ok, detail = self._export()
        count = len(self.store.snapshot())
        code = CliExitCode.success if ok else PROVISIONAL_EXPORT_REFUSED_EXIT
        return self.emit(self._result(CliCommand.exportResults, ok, code, detail=detail, count=count))

    def _export_after_sweep(self) -> int:
        ok, detail = self._export()
        code = CliExitCode.success if ok else PROVISIONAL_EXPORT_REFUSED_EXIT
        return self.emit(self._result(CliCommand.sweep, ok, code, detail=detail))

    def status(self) -> int:
        assert self.facade is not None
        self.facade.start()
        self._drain()
        self._finish_worker()
        st = self.last_status
        name = st.stateName.name if st is not None else SweepStateName.idle.name
        return self.emit(self._result(CliCommand.status, True, CliExitCode.success,
                                      detail=f"stateName={name}", count=len(self.store.snapshot())))


def write_json(stream: TextIO, doc: Mapping[str, Any]) -> None:
    stream.write(json.dumps(doc) + "\n")
    stream.flush()


def _usage_result(out: TextIO, err: TextIO, message: str, command: CliCommand | None = None) -> int:
    code = PROVISIONAL_EXIT_CODES[CliExitCode.usageError]
    err.write(f"usage error: {message}\n")
    write_json(out, {"command": command.value if command else None, "ok": False, "exitCode": code,
                     "startRefusal": None, "lastFault": None, "outputStateUnknown": False,
                     "selfCheckResult": None, "pointCount": None, "detail": message})
    return code


def _settings_from(ns: argparse.Namespace, command: CliCommand) -> Settings:
    """Settings file first, then the options. ValueError when a rule fails or an input is missing."""
    path = ns.settingsFile
    if path is not None and not Path(path).exists():
        raise ValueError(f"settings file not found: {path}")
    settings = load(path)
    over: dict[str, Any] = {}
    for key in _VALUE_TYPES:
        if key in ("settingsFile", "exportPath", "exportFormat"):
            continue
        value = getattr(ns, key)
        if value is not None:
            over[_SETTING_OF_OPTION.get(key, key)] = value
    settings = dataclasses.replace(settings, **over)
    settings.to_sweep_config()  # the GUI's range rules (FRA-SWP-06); ValueError names the rule
    return settings


def main(argv: Sequence[str], *, worker_factory: WorkerFactory | None = None,
         store: ResultStore | None = None, exporter: Any = None, json_exporter: Any = None,
         stdout: TextIO | None = None, stderr: TextIO | None = None,
         stop_event: threading.Event | None = None) -> int:
    """Run one CLI command; ``argv`` is the argument list after the ``cli`` subcommand. Returns the exit
    code. Never raises SystemExit and never prompts."""
    out = stdout if stdout is not None else sys.stdout
    err = stderr if stderr is not None else sys.stderr
    try:
        ns = _build_parser().parse_args(list(argv))
    except (_UsageError, argparse.ArgumentError) as exc:
        return _usage_result(out, err, str(exc))
    command = next(c for c, name in PROVISIONAL_COMMANDS.items() if name == ns.command)
    try:
        settings = _settings_from(ns, command)
    except (ValueError, OSError) as exc:
        return _usage_result(out, err, str(exc), command)
    st = store if store is not None else ResultStore()
    stop = stop_event if stop_event is not None else threading.Event()
    facade: WorkerFacade | None = None
    if command in (CliCommand.identify, CliCommand.sweep, CliCommand.status):
        factory = worker_factory if worker_factory is not None else _default_worker_factory(st)
        facade = factory(settings)
    session = CliSession(settings, facade, st, exporter, out, err, stop, progress=ns.progress,
                         overwrite=ns.overwrite, export_path=ns.exportPath, export_format=ns.exportFormat,
                         json_exporter=json_exporter)
    handler: Any = None
    installed = threading.current_thread() is threading.main_thread()
    if installed:
        handler = signal.signal(signal.SIGINT, lambda _n, _f: stop.set())
    try:
        run = {
            CliCommand.identify: session.identify,
            CliCommand.sweep: session.sweep,
            CliCommand.selfCheck: session.self_check,
            CliCommand.exportResults: session.export_results,
            CliCommand.status: session.status,
        }[command]
        return run()
    finally:
        if installed:
            signal.signal(signal.SIGINT, handler)
