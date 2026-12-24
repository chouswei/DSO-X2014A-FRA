"""Composition root (desk Hardware::PcHost connections, FRA-SYS-00, FRA-SYS-01, FRA-CLI-09).

It builds the one ResultStore, the exporters and the worker (which owns the link on its own thread)
and hands them to the GUI or to the CLI. The ResultStore is wired once: the GUI controller feeds it
from the drained points, so the GUI worker gets no points port; the CLI never calls ``on_point``, so
the CLI worker is the one feeder. Stdlib only; the Qt layer is imported lazily by the default GUI runner,
so the CLI path runs without a GUI toolkit. The link is opened only by the worker, with the explicit
connect timeout of the settings (the engine refuses a connect while it is unset).

PROVISIONAL (owner decisions open, not desk text): the switch names ``--sim`` and ``--selftest``;
SELFTEST_TIMEOUT_S; the keeper API names. The CLI subcommand name, option flags and exit numbers are read
from ``fra.cli.PROVISIONAL_SPEC``.
"""
from __future__ import annotations

import contextlib
import dataclasses
import sys
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TextIO

from fra import cli
from fra import settings as settings_io
from fra.contracts import (
    ExportPort,
    LinkEvent,
    LinkEventKind,
    MeasurementPoint,
    PointPort,
    SweepStateName,
    SweepStatus,
    WorkerFacade,
)
from fra.export import CsvExporter, JsonExporter
from fra.settings import Settings
from fra.store import ResultStore

WorkerBuilder = Callable[..., WorkerFacade]  # builder(settings, points=<PointPort | None>)
GuiRunner = Callable[["GuiWiring"], int]

SIM_SWITCH = "--sim"  # PROVISIONAL name
SELFTEST_SWITCH = "--selftest"  # PROVISIONAL name
SELFTEST_TIMEOUT_S = 120.0  # PROVISIONAL: wall bound of the headless self test sweep
SELFTEST_POLL_S = 0.01
_SELFTEST_FAIL_KINDS = frozenset({LinkEventKind.failed, LinkEventKind.lost, LinkEventKind.timedOut,
                                  LinkEventKind.error})


def _default_builder(settings: Settings, *, points: PointPort | None = None) -> WorkerFacade:
    from fra.sweep import SweepWorker

    return SweepWorker(settings, points=points)


@dataclass(frozen=True)
class CliWiring:
    store: ResultStore
    exporter: ExportPort
    json_exporter: ExportPort
    worker_factory: Callable[[Settings], WorkerFacade]


@dataclass(frozen=True)
class GuiWiring:
    store: ResultStore
    exporter: ExportPort
    json_exporter: ExportPort
    worker: WorkerFacade
    controller: Any  # fra.gui.controller.GuiController (Qt free)


def build_cli_wiring(*, store: ResultStore | None = None,
                     worker_builder: WorkerBuilder | None = None) -> CliWiring:
    st = store if store is not None else ResultStore()
    builder = worker_builder if worker_builder is not None else _default_builder

    def factory(settings: Settings) -> WorkerFacade:
        return builder(settings, points=st)  # the CLI never feeds the store: the worker does

    return CliWiring(store=st, exporter=CsvExporter(st), json_exporter=JsonExporter(st),
                     worker_factory=factory)


def build_gui_wiring(settings: Settings, *, store: ResultStore | None = None,
                     worker_builder: WorkerBuilder | None = None,
                     settings_path: Path | str | None = None) -> GuiWiring:
    from fra.gui.controller import GuiController  # Qt free

    st = store if store is not None else ResultStore()
    builder = worker_builder if worker_builder is not None else _default_builder
    exporter = CsvExporter(st)
    worker = builder(settings, points=None)  # the controller feeds the store
    worker.start()
    controller = GuiController(worker, store=st, exporter=exporter, settings=settings,
                               settings_path=settings_path)
    return GuiWiring(store=st, exporter=exporter, json_exporter=JsonExporter(st), worker=worker,
                     controller=controller)


def default_gui_runner(wiring: GuiWiring) -> int:
    """The Qt window (needs the gui extra); imported here so nothing else needs Qt."""
    from PySide6.QtWidgets import QApplication

    from fra.gui.window import MainWindow

    qt = QApplication.instance() or QApplication(sys.argv[:1])
    window = MainWindow(wiring.controller)
    window.show()
    code = qt.exec()
    wiring.controller.close()
    return int(code)


def _strip_switch(argv: Sequence[str], name: str) -> tuple[list[str], bool]:
    rest = [a for a in argv if a != name]
    return rest, len(rest) != len(argv)


def _without_option(argv: Sequence[str], flag: str) -> list[str]:
    out: list[str] = []
    skip = False
    for a in argv:
        if skip:
            skip = False
        elif a == flag:
            skip = True
        elif not a.startswith(flag + "="):
            out.append(a)
    return out


def _cli_args_for_sim(rest: list[str], host: str, port: int) -> list[str]:
    opts = cli.PROVISIONAL_SPEC.options
    host_flag, port_flag = opts["hostAddress"], opts["tcpPort"]
    cleaned = _without_option(_without_option(rest, host_flag), port_flag)
    return [*cleaned, host_flag, host, port_flag, str(port)]


class _Tee:
    """A WorkerFacade that passes everything through and keeps the drained status items."""

    def __init__(self, inner: WorkerFacade) -> None:
        self._inner = inner
        self.status: list[SweepStatus | LinkEvent] = []

    def post_command(self, cmd: Any) -> None:
        self._inner.post_command(cmd)

    def drain_status(self) -> list[SweepStatus | LinkEvent]:
        items = self._inner.drain_status()
        self.status.extend(items)
        return items

    def drain_points(self) -> list[MeasurementPoint]:
        return self._inner.drain_points()

    def start(self) -> None:
        self._inner.start()

    def shutdown(self, timeout: float | None = None) -> bool:
        return self._inner.shutdown(timeout)


def _selftest(settings: Settings, store: ResultStore | None, builder: WorkerBuilder | None) -> int:
    """One headless sweep through the GUI wiring; 0 when complete with every point valid, else 1."""
    tees: list[_Tee] = []
    inner_builder = builder if builder is not None else _default_builder

    def build(s: Settings, *, points: PointPort | None = None) -> WorkerFacade:
        tee = _Tee(inner_builder(s, points=points))
        tees.append(tee)
        return tee

    wiring = build_gui_wiring(settings, store=store, worker_builder=build)
    ctl, tee = wiring.controller, tees[0]
    ok = False
    try:
        ctl.connect()
        started = False
        end = time.monotonic() + SELFTEST_TIMEOUT_S
        while time.monotonic() < end:
            ctl.poll()
            state = ctl.display_state.value
            if any(isinstance(i, LinkEvent) and i.kind in _SELFTEST_FAIL_KINDS for i in tee.status):
                break
            if any(isinstance(i, SweepStatus) and (i.startRefusal is not None
                                                   or i.stateName is SweepStateName.failed)
                   for i in tee.status):
                break
            if state == "idle" and not started:
                started = True
                ctl.start()
            elif state == "done":
                points = wiring.store.snapshot()
                ok = bool(points) and all(p.valid for p in points)
                break
            time.sleep(SELFTEST_POLL_S)
    finally:
        ctl.close()
    return 0 if ok else 1


def run(argv: Sequence[str], *, stdout: TextIO | None = None, stderr: TextIO | None = None,
        stop_event: threading.Event | None = None, settings: Settings | None = None,
        store: ResultStore | None = None, worker_builder: WorkerBuilder | None = None,
        gui_runner: GuiRunner | None = None, sim_factory: Callable[[], Any] | None = None) -> int:
    """Dispatch: ``--selftest`` | CLI subcommand | GUI. ``--sim`` wraps the run in a started simulator."""
    rest, sim = _strip_switch(list(argv), SIM_SWITCH)
    rest, selftest = _strip_switch(rest, SELFTEST_SWITCH)
    is_cli = not selftest and bool(rest) and rest[0] == cli.PROVISIONAL_SPEC.subcommand
    with contextlib.ExitStack() as stack:
        sim_host: str | None = None
        sim_port = 0
        if sim or selftest:
            if sim_factory is None:
                from fra.sim import running_sim

                sim_factory = running_sim
            inst = stack.enter_context(sim_factory())
            sim_host, sim_port = inst.host, inst.port
        if is_cli:
            cli_args = rest[1:]
            if sim_host is not None:
                cli_args = _cli_args_for_sim(cli_args, sim_host, sim_port)
            wiring = build_cli_wiring(store=store, worker_builder=worker_builder)
            return int(cli.main(cli_args, worker_factory=wiring.worker_factory, store=wiring.store,
                                exporter=wiring.exporter, json_exporter=wiring.json_exporter,
                                stdout=stdout, stderr=stderr, stop_event=stop_event))
        base = settings if settings is not None else settings_io.load()
        if sim_host is not None:
            base = dataclasses.replace(base, host=sim_host, tcpPort=sim_port)
        if selftest:
            return _selftest(base, store, worker_builder)
        runner = gui_runner if gui_runner is not None else default_gui_runner
        gui = build_gui_wiring(base, store=store, worker_builder=worker_builder)
        try:
            return int(runner(gui))
        finally:
            gui.controller.close()
