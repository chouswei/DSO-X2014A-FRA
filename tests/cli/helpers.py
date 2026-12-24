# ruff: noqa: E501
"""Shared fixtures and the API contract of part T12 (the command-line front end ``fra.cli``).

The tests in this folder are red first: ``fra.cli`` does not exist yet. The performer builds it so that
every test passes, without changing a test. Requirement wording is the desk text of
``sysml-models/models/FraModel.sysml`` (CliFrontEnd, FRA-CLI-01..10, CliResult).

API THE PERFORMER MUST IMPLEMENT (module ``fra.cli``, source ``src/fra/cli.py``, or a ``src/fra/cli/`` package)
=============================================================================================================
``fra.cli.main(argv, *, worker_factory=None, store=None, exporter=None, stdout=None, stderr=None,
               stop_event=None) -> int``
    argv           the arguments AFTER the program and the ``cli`` subcommand: ``[<command>, <options>...]``
                   (T10 dispatches ``cli`` to this function).
    worker_factory ``f(settings: fra.settings.Settings) -> WorkerFacade``. The CLI builds the Settings
                   (settings file, then options), calls the factory once, then ``start()``. The default
                   factory is supplied by T10's composition root (not tested here).
    store          the ResultStore snapshot source (``snapshot()``), handed in from the composition root,
                   not carried by the facade. Used for selfCheck, exportResults and the point count.
    exporter       an ``fra.contracts.ExportPort`` (the CsvExporter in the real app).
    stdout, stderr text streams; default ``sys.stdout`` / ``sys.stderr``.
    stop_event     ``threading.Event``; when set it is the same as SIGINT (FRA-CLI-07). It is how the stop
                   is injected on Windows and in tests. ``main`` also installs a SIGINT handler for the
                   duration of the run (main thread only, restored on return).
    Returns the process exit code (an int). ``main`` never raises ``SystemExit`` and never prompts.
    Only ``post_command``, ``drain_status``, ``drain_points``, ``start`` and ``shutdown`` of the facade are
    used. The CLI sends no SCPI and imports no socket, link, instrument, sim or SCPI table module.

Command words are the desk CliCommand names (identify, sweep, selfCheck, exportResults, status); ``argv()``
builds them from the enum, not from the spec table.

``fra.cli.PROVISIONAL_SPEC``  (the ONE provisional spec table, T11 PROVISIONAL CLI SPEC TABLE, flagged
    provisional so the owner's answer is one edit). Frozen dataclass ``fra.cli.CliSpec`` with:
      provisional  True
      subcommand   "cli"
      commands     Mapping[CliCommand, str]    command line spelling of every CliCommand (the desk names)
      exit_codes   Mapping[CliExitCode, int]   six DISTINCT ints; the numbers are OPEN (D-CLI (3))
      options      Mapping[str, str]           option key -> command line flag. Keys: the SweepConfig field
                   names startFrequency, stopFrequency, pointsPerDecade, amplitude, offset, outputLoad,
                   inputChannel, outputChannel, inputProbe, outputProbe, settleTime, averages, autoScale,
                   hostAddress, tcpPort, and settingsFile, progress, exportPath, exportFormat, overwrite.
    Tests build every command line through ``argv()`` below from this table, so names and numbers stay a
    one-edit decision. An option takes one value (``flag value``); enum values are the desk literal
    names (``fiftyOhm``, ``x10``); ``progress`` and ``overwrite`` are switches without a value. The
    value spelling of the boolean autoScale option is not tested (it comes from the settings file).
    exportFormat values: ``csv`` and ``json`` (PROVISIONAL).

Output contract the tests pin (FRA-CLI-04): stdout holds ONE JSON object per command (CliResult: keys are
CliResult field names; enums as their desk names; ``exitCode`` is the number of the exit code table). With
the progress switch there are N JSON point lines (MeasurementPoint field names) before it. ``detail``
carries the instrument identification (identify) and the text of an error event or an export refusal
(the desk CliResult has no identification field, so ``detail`` is the one string slot: listed as a
provisional reading).

Settings: ``--settings-file`` (key ``settingsFile``) reads a JSON file with ``fra.settings.load``; options
override it. No file and no option: the Settings defaults.

PROVISIONAL VALUES (open desk decisions; not settled by these tests)
--------------------------------------------------------------------
Command spelling, subcommand, exit code numbers, progress switch, settings file format and the exportResults
source (D-CLI (1)-(5)); the exit code of a per-point samplingRefused and of a selfCheck fail or notChecked
(D-CLI (6), D-CLI (3)); the exit code of a sweep that ends failed without a start refusal; the timeouts and
limits of ``tests/sweep/helpers.make_settings``.
"""
from __future__ import annotations

import importlib
import io
import json
import socket
import threading
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any

from fra.contracts import (
    CliCommand,
    CliExitCode,
    ExportOutcome,
    ExportReply,
    ExportRequest,
    LinkEvent,
    MeasurementPoint,
    SweepCommand,
    SweepCommandCode,
    SweepConfig,
    SweepStateName,
    SweepStatus,
)
from fra.settings import Settings, save
from fra.sim import SimInstrument
from fra.store import ResultStore
from tests.contracts.fake_worker import FakeWorker
from tests.sweep.helpers import make_settings

ON_TEXT = ":WGEN:OUTPut 1"
OFF_TEXT = ":WGEN:OUTPut 0"
IDN = "MAKER,MODEL,SN,1.0"  # what tests.contracts.fake_worker.FakeWorker reports
EXIT_KEYS = tuple(CliExitCode)


def cli_api() -> ModuleType:
    """The module under test, imported inside the test so a missing module fails that test."""
    return importlib.import_module("fra.cli")


def spec() -> Any:
    return cli_api().PROVISIONAL_SPEC


def argv(command: CliCommand, *flags: str, **options: object) -> list[str]:
    """A command line from the provisional spec table: command, then ``key=value`` options by key.
    A value of True is a switch (no value); a list is not allowed."""
    table = spec()
    out = [command.value]  # the desk spelling (CliCommand enum, FRA-CLI-02), not the provisional table
    for key in flags:  # switches
        out.append(table.options[key])
    for key, value in options.items():
        if value is None:
            continue
        out.append(table.options[key])
        out.append(value.value if hasattr(value, "value") else str(value))
    return out


@dataclass
class Run:
    rc: int
    out: str
    err: str
    facade: Any = None

    def result(self) -> dict[str, Any]:
        """The whole stdout parsed as ONE JSON object (progress off)."""
        doc = json.loads(self.out)
        assert isinstance(doc, dict), self.out
        return doc

    def lines(self) -> list[dict[str, Any]]:
        return [json.loads(line) for line in self.out.splitlines() if line.strip()]


class FakeFacade(FakeWorker):
    """tests.contracts.fake_worker.FakeWorker plus a record of every call and of every posted item.
    ``on_drain`` runs at each drain_status (after the base class answered) so a test can script the worker."""

    def __init__(self, *, store: ResultStore | None = None, **kw: Any) -> None:
        super().__init__(**kw)
        self.calls: list[str] = []
        self.posted: list[SweepCommand | SweepConfig] = []
        self.store = store
        self.on_drain: Callable[[FakeFacade], None] | None = None
        self.points_to_produce: list[MeasurementPoint] = []
        self.complete_after_start = False
        self.fail_with: SweepStatus | None = None

    def post_command(self, cmd: SweepCommand | SweepConfig) -> None:
        self.calls.append("post_command")
        self.posted.append(cmd)
        super().post_command(cmd)
        if isinstance(cmd, SweepCommand) and cmd.code is SweepCommandCode.requestStart and self.sweeping:
            for p in self.points_to_produce:
                self.produce_point(p)
            if self.fail_with is not None:
                self.running_config = None
                self._status.append(self.fail_with)
            elif self.complete_after_start:
                self.finish_sweep(len(self.points_to_produce))

    def produce_point(self, point: MeasurementPoint) -> None:
        super().produce_point(point)
        if self.store is not None:
            self.store.on_point(point)

    def finish_sweep(self, count: int | None = None) -> None:  # type: ignore[override]
        if self.running_config is not None:
            self.running_config = None
            self._status.append(SweepStatus(stateName=SweepStateName.complete, outputStateUnknown=False,
                                            pointIndex=count, pointCount=count))

    def drain_status(self) -> list[SweepStatus | LinkEvent]:
        self.calls.append("drain_status")
        out = super().drain_status()
        if self.on_drain is not None:
            self.on_drain(self)
        return out

    def drain_points(self) -> list[MeasurementPoint]:
        self.calls.append("drain_points")
        return super().drain_points()

    def start(self) -> None:
        self.calls.append("start")
        super().start()

    def shutdown(self, timeout: float | None = None) -> bool:
        self.calls.append("shutdown")
        return super().shutdown(timeout)

    def codes(self) -> list[SweepCommandCode]:
        return [c.code for c in self.posted if isinstance(c, SweepCommand)]

    def configs(self) -> list[SweepConfig]:
        return [c for c in self.posted if isinstance(c, SweepConfig)]

    def push(self, item: SweepStatus | LinkEvent) -> None:
        self._status.append(item)


class RecordingExporter:
    """An ExportPort stub: returns ``outcome`` and records the requests."""

    def __init__(self, outcome: ExportOutcome = ExportOutcome.exported) -> None:
        self.outcome = outcome
        self.requests: list[ExportRequest] = []

    def export(self, request: ExportRequest) -> ExportReply:
        self.requests.append(request)
        return ExportReply(result=self.outcome)


def point(f: float, gain: float = -3.0, phase: float = -45.0, **kw: Any) -> MeasurementPoint:
    return MeasurementPoint(frequency=f, gainDb=gain, phaseDeg=phase, vinAmpl=1.0, voutAmpl=0.7, **kw)


def points(n: int) -> list[MeasurementPoint]:
    return [point(10.0 * (k + 1), gain=-0.1 * k, phase=-5.0 * k) for k in range(n)]


def write_settings(path: Path, sim: SimInstrument | None = None, **over: object) -> Path:
    """A settings JSON file in the T1 format (``fra.settings.save``) from make_settings; pass None to unset."""
    save(make_settings(sim, **over), path)
    return path


def settings_without_setup(path: Path, sim: SimInstrument | None = None, **over: object) -> Path:
    """Limits and timeouts only: every sweep setup field unset, so the options must supply it."""
    unset = {k: None for k in ("startFrequency", "stopFrequency", "pointsPerDecade", "amplitude", "offset",
                               "outputLoad", "inputChannel", "outputChannel", "settleTime", "averages")}
    unset.update(over)
    return write_settings(path, sim, **unset)


def run_cli(args: Sequence[str], *, facade: Any = None, store: ResultStore | None = None,
            exporter: Any = None, json_exporter: Any = None,
            stop_event: threading.Event | None = None) -> Run:
    """Call ``fra.cli.main`` with a fake facade (or the given worker factory); capture stdout and stderr."""
    api = cli_api()
    out, err = io.StringIO(), io.StringIO()
    factory: Callable[[Settings], Any] | None = (lambda _s: facade) if facade is not None else None
    rc = api.main(list(args), worker_factory=factory, store=store, exporter=exporter,
                  json_exporter=json_exporter, stdout=out, stderr=err, stop_event=stop_event)
    return Run(rc=rc, out=out.getvalue(), err=err.getvalue(), facade=facade)


@contextmanager
def sim_cli(sim: SimInstrument, store: ResultStore | None = None) -> Iterator[Callable[..., Run]]:
    """``run(args, stop_event=None, exporter=..., json_exporter=...)`` against the T6 worker over the simulator
    on loopback."""
    from fra.export import CsvExporter, JsonExporter
    from fra.sweep import SweepWorker

    st = store if store is not None else ResultStore()

    def run(args: Sequence[str], stop_event: threading.Event | None = None, exporter: Any = None,
            json_exporter: Any = None) -> Run:
        api = cli_api()
        out, err = io.StringIO(), io.StringIO()
        rc = api.main(list(args), worker_factory=lambda s: SweepWorker(s, points=st), store=st,
                      exporter=exporter if exporter is not None else CsvExporter(st),
                      json_exporter=json_exporter if json_exporter is not None else JsonExporter(st),
                      stdout=out, stderr=err, stop_event=stop_event)
        return Run(rc=rc, out=out.getvalue(), err=err.getvalue())

    yield run


def closed_port() -> int:
    """A loopback port nothing listens on."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def exit_code(key: CliExitCode) -> int:
    return int(spec().exit_codes[key])


