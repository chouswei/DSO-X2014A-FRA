# ruff: noqa: E501
"""T10 composition root: who owns which object (the six PcHost connections, B1/T8/T12 wiring LATERs)."""
from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any

from fra.contracts import ExportOutcome, ExportRequest, LinkEvent, MeasurementPoint, SweepStatus
from fra.export import CsvExporter, JsonExporter
from fra.settings import Settings
from fra.store import ResultStore
from tests.e2e.helpers import app, cli_spec

P = MeasurementPoint(frequency=100.0, gainDb=-3.0, phaseDeg=-45.0, vinAmpl=1.0, voutAmpl=0.7)


class FakeWorker:
    """A WorkerFacade that records how the root built it. ``feed_port`` mimics the real worker: with a
    points port it calls ``on_point`` itself and also queues the point for drain_points."""

    def __init__(self, settings: Settings, points: Any) -> None:
        self.settings, self.points = settings, points
        self.started = 0
        self._q: list[MeasurementPoint] = []

    def post_command(self, cmd: Any) -> None: ...

    def feed_port(self, p: MeasurementPoint) -> None:
        if self.points is not None:
            self.points.on_point(p)
        self._q.append(p)

    def drain_status(self) -> list[SweepStatus | LinkEvent]:
        return []

    def drain_points(self) -> list[MeasurementPoint]:
        out, self._q = self._q, []
        return out

    def start(self) -> None:
        self.started += 1

    def shutdown(self, timeout: float | None = None) -> bool:
        return True


class Builder:
    def __init__(self) -> None:
        self.made: list[FakeWorker] = []

    def __call__(self, settings: Settings, *, points: Any = None) -> FakeWorker:
        w = FakeWorker(settings, points)
        self.made.append(w)
        return w


# --- the ResultStore is wired once ------------------------------------------------------------------------
def test_t10_gui_wiring_gives_the_worker_no_points_port_so_the_store_is_fed_only_by_the_controller() -> None:
    b = Builder()
    w = app().build_gui_wiring(Settings(), worker_builder=b)
    assert len(b.made) == 1 and b.made[0].points is None
    b.made[0].feed_port(P)
    w.controller.poll()
    assert len(w.store) == 1  # not 2: the controller's on_point is the only feeder (T8 LATER (b))


def test_t10_gui_wiring_starts_the_worker_once() -> None:
    b = Builder()
    app().build_gui_wiring(Settings(), worker_builder=b)
    assert b.made[0].started == 1


def test_t10_cli_wiring_gives_the_worker_the_store_as_points_port() -> None:
    b = Builder()
    w = app().build_cli_wiring(worker_builder=b)
    worker = w.worker_factory(Settings())
    assert worker.points is w.store  # the CLI never calls store.on_point, the worker is the feeder
    worker.feed_port(P)
    assert len(w.store) == 1


def test_t10_one_store_serves_the_exporters_and_the_front_end(tmp_path: Path) -> None:
    for w in (app().build_cli_wiring(), app().build_gui_wiring(Settings(), worker_builder=Builder())):
        assert isinstance(w.store, ResultStore)
        assert isinstance(w.exporter, CsvExporter) and isinstance(w.json_exporter, JsonExporter)
        w.store.on_point(P)
        csv_path, json_path = tmp_path / f"{id(w)}.csv", tmp_path / f"{id(w)}.json"
        assert w.exporter.export(ExportRequest(path=str(csv_path))).result is ExportOutcome.exported
        assert w.json_exporter.export(ExportRequest(path=str(json_path))).result is ExportOutcome.exported
        assert len(csv_path.read_text().splitlines()) == 2  # header + the one point
        assert len(json.loads(json_path.read_text())) == 1


def test_t10_a_given_store_is_the_one_used() -> None:
    st = ResultStore()
    assert app().build_cli_wiring(store=st).store is st
    assert app().build_gui_wiring(Settings(), store=st, worker_builder=Builder()).store is st


def test_t10_the_default_worker_builder_is_the_sweep_worker() -> None:
    from fra.sweep import SweepWorker
    w = app().build_cli_wiring()
    worker = w.worker_factory(Settings())
    try:
        assert isinstance(worker, SweepWorker)
    finally:
        worker.shutdown(1.0)


def test_t10_building_the_gui_wiring_needs_no_qt_layer() -> None:
    import subprocess
    import sys
    code = ("import sys\nfor m in ('PySide6','pyqtgraph'): sys.modules[m]=None\n"
            "from fra.settings import Settings\nimport fra.app as a\n"
            "class W:\n def post_command(s,c): pass\n def drain_status(s): return []\n"
            " def drain_points(s): return []\n def start(s): pass\n def shutdown(s,timeout=None): return True\n"
            "w = a.build_gui_wiring(Settings(), worker_builder=lambda s, points=None: W())\n"
            "assert w.controller is not None\n")
    src = str(Path(__file__).resolve().parents[2] / "src")
    proc = subprocess.run([sys.executable, "-c", code], env={"PYTHONPATH": src}, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr


# --- the CLI main receives the real exporters (T12/CLI-2 LATER) -------------------------------------------
def test_t10_the_cli_subcommand_calls_cli_main_with_the_wiring_and_returns_its_code(monkeypatch: Any) -> None:
    import fra.cli
    seen: dict[str, Any] = {}

    def fake_main(argv: Any, **kw: Any) -> int:
        seen["argv"], seen["kw"] = list(argv), kw
        return 42

    monkeypatch.setattr(fra.cli, "main", fake_main)
    spec = cli_spec()
    out, err, stop = io.StringIO(), io.StringIO(), __import__("threading").Event()
    rc = app().run([spec.subcommand, spec.commands[next(iter(spec.commands))], "x"], stdout=out, stderr=err,
                   stop_event=stop)
    assert rc == 42
    kw = seen["kw"]
    assert seen["argv"] == [spec.commands[next(iter(spec.commands))], "x"]  # the subcommand is consumed
    assert isinstance(kw["store"], ResultStore)
    assert isinstance(kw["exporter"], CsvExporter) and isinstance(kw["json_exporter"], JsonExporter)
    assert kw["stdout"] is out and kw["stderr"] is err and kw["stop_event"] is stop
    assert callable(kw["worker_factory"])


def test_t10_no_subcommand_runs_the_gui_runner_with_the_gui_wiring_and_not_the_cli(monkeypatch: Any) -> None:
    import fra.cli

    def boom(*a: Any, **k: Any) -> int:
        raise AssertionError("cli.main must not run")

    monkeypatch.setattr(fra.cli, "main", boom)
    got: list[Any] = []

    def runner(w: Any) -> int:
        got.append(w)
        return 7

    rc = app().run([], settings=Settings(), worker_builder=Builder(), gui_runner=runner)
    assert rc == 7 and len(got) == 1
    assert got[0].controller is not None and got[0].worker is not None

