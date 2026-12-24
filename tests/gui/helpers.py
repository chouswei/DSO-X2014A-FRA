# ruff: noqa: E501
"""API contract for T8 (GUI), written red-first. The performer implements these names in ``src/fra/gui/``.

Qt-free logic (importable with no PySide6, tested everywhere):

* ``fra.gui.display``
    - ``display_state_for(state: SweepStateName) -> GuiDisplayState``  (idle, failed -> disconnected; connecting ->
      connecting; ready -> idle; sweeping -> sweeping; complete -> done)
    - ``export_allowed(state: GuiDisplayState) -> bool``  (disconnected, idle, done only; FRA-EXP-05)
    - ``stop_enabled(state: GuiDisplayState) -> bool``  (sweeping only; FRA-UI-03)
* ``fra.gui.plotdata``
    - ``unwrap_phase(phases: Sequence[float]) -> list[float]``  (adds multiples of 360 so neighbours differ by <= 180)
    - ``PlotData()`` with ``add_point(MeasurementPoint)``; read ``frequencies``, ``gain_db``, ``phase_deg`` (display
      phase, unwrapped), ``clipped_frequencies`` (drawn with a warning mark). Invalid points are not added.
* ``fra.gui.controller.GuiController(facade, *, store, exporter, settings, settings_path=None)``  (the presenter; no Qt)
    - ``display_state -> GuiDisplayState`` (starts ``disconnected``), ``status_text -> str``, ``warnings -> list[str]``
    - ``connect()``: posts ``settings.to_sweep_config()`` THEN ``requestConnect`` (FRA-SWP-17); a ValueError from the
      config is shown in ``status_text`` and nothing is posted. ``start()``, ``stop()`` post requestStart / requestStop.
    - ``poll()``: one drain of ``drain_status`` and ``drain_points`` (the only way the controller reads the worker).
    - ``export(path, *, overwrite=False) -> ExportOutcome``: only in disconnected, idle, done; every refusal is shown.
    - ``close()``: ``facade.shutdown`` once, then one more drain (FRA-SWP-18/19).
    - ``configure()`` (ConfigureRequested: done -> idle), ``plot_data`` (the ``PlotData`` fed by ``poll``),
      ``exporter`` (replaceable attribute).
    - ``setup_values`` dict keyed by Settings field names, ``set_setup(name, value)``, ``save_setup()``, ``load_setup()``.
    - ``POLL_INTERVAL_MS`` module constant in ``fra.gui.controller`` (PROVISIONAL; MainWindow.responseBound is open).
Qt layer (``pytest.importorskip("PySide6")``, offscreen, marker ``gui``):

* ``fra.gui.plot.BodePlotView(parent=None)``: ``gain_curve`` and ``phase_curve`` (pyqtgraph PlotDataItem), log-x axes,
  ``add_point(MeasurementPoint)``, ``plot_data`` (the ``PlotData``), ``plots`` (two PlotItems: gain, phase).
* ``fra.gui.window.MainWindow(controller)``: ``connect_button``, ``start_button``, ``stop_button``, ``export_button``,
  ``status_label`` (QLabel), ``set_setup_value(name, value)``, ``setup_editors`` (dict, key = Settings setup field name, value a widget), ``timer``
  (QTimer driving ``controller.poll``), ``plot_view`` (its ``plot_data`` is the controller's), ``poll()``; closing the window calls ``controller.close()``.
"""
from __future__ import annotations

from typing import Any

from fra.contracts import MeasurementPoint
from fra.export import CsvExporter
from fra.settings import Settings
from fra.store import ResultStore
from tests.contracts.fake_worker import FakeWorker
from tests.sweep.helpers import make_settings

ON_TEXT = ":WGEN:OUTPut 1"


def pt(f: float, gain: float = -3.0, phase: float = -45.0, **kw: Any) -> MeasurementPoint:
    return MeasurementPoint(frequency=f, gainDb=gain, phaseDeg=phase, vinAmpl=1.0, voutAmpl=0.7, **kw)


def make_controller(**over: Any) -> tuple[Any, FakeWorker, ResultStore]:
    from fra.gui.controller import GuiController

    worker = FakeWorker()
    store = ResultStore()
    settings: Settings = over.pop("settings", None) or make_settings()
    ctl = GuiController(worker, store=store, exporter=CsvExporter(store), settings=settings, **over)
    return ctl, worker, store
