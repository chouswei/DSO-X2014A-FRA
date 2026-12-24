# ruff: noqa: E501
"""Shared fixtures and the API contract of part T10 (composition root ``fra.app``, entry point
``python -m fra``, end-to-end tests on the simulator).

The tests in this folder are red first: ``fra.app`` and ``fra.__main__`` do not exist yet. The performer
builds them so every test passes, without changing a test. Requirement wording is the desk text of
``sysml-models/models/FraModel.sysml`` (FRA-SYS-00, FRA-SYS-01, FRA-CLI-09, FRA-CHK-01/02/05, the six
PcHost connect_* connections); no desk id lands in T10 except FRA-SYS-01 (a system level leaf).

API THE PERFORMER MUST IMPLEMENT (module ``fra.app``, source ``src/fra/app.py``; entry ``src/fra/__main__.py``)
=============================================================================================================
``fra.app.WorkerBuilder = Callable[..., WorkerFacade]``; called as ``builder(settings, points=<PointPort | None>)``.
    Default: ``SweepWorker(settings, points=points)``.

``fra.app.build_cli_wiring(*, store=None, worker_builder=None) -> CliWiring``  (frozen dataclass)
    store           ONE ``fra.store.ResultStore`` (the given one, else a new one)
    exporter        ``fra.export.CsvExporter(store)``
    json_exporter   ``fra.export.JsonExporter(store)``
    worker_factory  ``f(settings) -> WorkerFacade`` = ``worker_builder(settings, points=store)``. The CLI
                    never calls ``store.on_point`` (it only reads ``store.snapshot()``), so the worker is
                    the one feeder of the store.

``fra.app.build_gui_wiring(settings, *, store=None, worker_builder=None, settings_path=None) -> GuiWiring``
    store, exporter, json_exporter  as above (one store)
    worker          ``worker_builder(settings, points=None)``, started once (``start()`` called once). The
                    GUI controller calls ``store.on_point`` for every drained point, so the worker gets NO
                    points port (T8 review LATER (b): the store must not also be the worker PointPort).
    controller      ``fra.gui.controller.GuiController(worker, store=store, exporter=exporter,
                    settings=settings, settings_path=settings_path)``. Builds without PySide6.
    Neither builder imports the Qt layer (``fra.gui.window``, ``fra.gui.plot``).

``fra.app.run(argv, *, stdout=None, stderr=None, stop_event=None, settings=None, store=None,
              worker_builder=None, gui_runner=None, sim_factory=None) -> int``
    argv         the arguments after the program name.
    Global switches ``--sim`` and ``--selftest`` are removed from argv before dispatch.
    First remaining token == ``fra.cli.PROVISIONAL_SPEC.subcommand`` -> ``fra.cli.main(rest, ...)``
        (looked up as ``fra.cli.main`` at call time) with worker_factory, store, exporter, json_exporter
        from ``build_cli_wiring``, plus stdout, stderr, stop_event; the return value is the exit code.
    No subcommand -> ``gui_runner(wiring)`` with a ``GuiWiring`` built from ``settings`` (default
        ``fra.settings.load()``); its int is the return value. Default gui_runner: builds the Qt
        MainWindow (not tested here, T9/GUI smoke).
    ``--sim``    enters ``sim_factory()`` (default ``fra.sim.running_sim``; a context manager yielding a
                 started SimInstrument) around the run and points the settings at it: for the GUI the
                 ``host`` and ``tcpPort`` of the settings; for the CLI the options ``hostAddress`` and
                 ``tcpPort`` of the PROVISIONAL_SPEC.options table are appended to the cli argv (an
                 option given by the user is not overridden twice: sim values win). The sim stops when
                 run returns.
    ``--selftest`` runs a headless sweep (settings from ``settings``, else ``fra.settings.load()``)
                 against its own sim from ``sim_factory`` through the same wiring as the GUI and the CLI,
                 and returns 0 when the sweep ended complete with every point valid, else 1. Never opens
                 a GUI.

``python -m fra [args]`` -> ``sys.exit(fra.app.run(sys.argv[1:]))`` (``src/fra/__main__.py``).

PROVISIONAL (not desk decided; named in the code): the names ``--sim``, ``--selftest`` (owned by T10),
the keeper API names above, the sweep rig values below (RC 1k/100n, 20 points 10 Hz..100 kHz, tolerances,
timeouts, limits of ``tests/sweep/helpers.make_settings``), the subcommand and exit numbers (read from
``fra.cli.PROVISIONAL_SPEC`` by key, never hard coded).
"""
from __future__ import annotations

import importlib
import io
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from types import ModuleType
from typing import Any

from fra.contracts import CliExitCode, LinkEvent, MeasurementPoint, SweepStateName, SweepStatus
from fra.settings import Settings
from fra.sim import RcDut, SimInstrument, running_sim
from fra.sweep import sweep_frequencies
from tests.sweep.helpers import make_settings

ON_TEXT = ":WGEN:OUTPut 1"
OFF_TEXT = ":WGEN:OUTPut 0"
R_OHM, C_FARAD = 1000.0, 100e-9
START_HZ, STOP_HZ, PPD = 10.0, 100_000.0, 5
POINTS = len(sweep_frequencies(START_HZ, STOP_HZ, PPD))
DEADLINE_S = 30.0


def app() -> ModuleType:
    """The module under test, imported inside the test so a missing module fails that test."""
    return importlib.import_module("fra.app")


def cli_spec() -> Any:
    return importlib.import_module("fra.cli").PROVISIONAL_SPEC


def exit_code(key: CliExitCode) -> int:
    return int(cli_spec().exit_codes[key])


def rig_settings(sim: SimInstrument | None = None, **over: object) -> Settings:
    """The sweep of the acceptance text: 10 Hz..100 kHz, RC self-check values measured as nominal."""
    values: dict[str, object] = {
        "startFrequency": START_HZ, "stopFrequency": STOP_HZ, "pointsPerDecade": PPD,
        "measuredR": R_OHM, "measuredC": C_FARAD,
        "selfCheckToleranceDb": 0.5, "selfCheckTolerancePhaseDeg": 3.0,
        "throughToleranceDb": 0.1, "throughTolerancePhaseDeg": 1.0,
    }
    values.update(over)
    return make_settings(sim, **values)


@contextmanager
def sim_rig(**params: Any) -> Iterator[SimInstrument]:
    params.setdefault("dut", RcDut(R_OHM, C_FARAD))
    with running_sim(**params) as sim:
        yield sim


def sim_factory_for(captured: list[SimInstrument], **params: Any) -> Callable[[], Any]:
    """A ``sim_factory`` for ``fra.app.run`` that records the started sim for the test."""
    @contextmanager
    def factory() -> Iterator[SimInstrument]:
        p = dict(params)
        p.setdefault("dut", RcDut(R_OHM, C_FARAD))
        with running_sim(**p) as sim:
            captured.append(sim)
            yield sim
    return factory


def wait_until(predicate: Callable[[], bool], timeout: float = DEADLINE_S) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if predicate():
            return True
        time.sleep(0.01)
    return predicate()


@dataclass
class GuiRun:
    """Drives a GuiWiring through the controller, as the GUI timer would (poll only drains)."""
    wiring: Any
    states: list[SweepStateName]
    events: list[LinkEvent]

    @property
    def controller(self) -> Any:
        return self.wiring.controller

    def poll(self) -> None:
        self.controller.poll()

    def until_state(self, name: str, timeout: float = DEADLINE_S) -> bool:
        return wait_until(lambda: (self.poll(), self.controller.display_state.value == name)[1], timeout)

    def until_status_contains(self, text: str, timeout: float = DEADLINE_S) -> bool:
        return wait_until(lambda: (self.poll(), text in self.controller.status_text)[1], timeout)

    def sweep(self) -> bool:
        """connect, wait idle, start, wait done."""
        self.controller.connect()
        if not self.until_state("idle"):
            return False
        self.controller.start()
        return self.until_state("done")

    def close(self) -> bool:
        self.controller.close()
        return True


def gui_run(settings: Settings, **kw: Any) -> GuiRun:
    wiring = app().build_gui_wiring(settings, **kw)
    return GuiRun(wiring=wiring, states=[], events=[])


def cli_via_app(args: list[str], *, sim_factory: Callable[[], Any] | None = None,
                stop_event: threading.Event | None = None, store: Any = None, **kw: Any) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    rc = app().run(args, stdout=out, stderr=err, stop_event=stop_event, store=store,
                   sim_factory=sim_factory, **kw)
    return rc, out.getvalue(), err.getvalue()


def status_items(items: list[Any]) -> list[SweepStatus]:
    return [i for i in items if isinstance(i, SweepStatus)]


def point_count(points: list[MeasurementPoint]) -> int:
    return len(points)
