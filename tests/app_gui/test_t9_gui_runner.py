# ruff: noqa: E501
"""T9: the GUI started by the DEFAULT runner (``fra.app.default_gui_runner``) offscreen, through the real wiring.

Desk wording (sysml-models/models/FraModel.sysml): FRA-UI-01 (``VerifyGuiOnPc``: "the window offers settings,
connect, start, stop, plot and export"), FRA-UI-02 ("Gain (dB) and phase (degrees) against log frequency, updated
per point"), FRA-UI-03 / FRA-SAFE-01 (Stop switches the WaveGen output off first), FRA-SWP-18/19 (app exit runs
safe-off), FRA-SYS-02. The window is driven from a Qt timer inside ``qt.exec()`` (no ``gui_runner`` double): the
runner under test creates the window, the test finds it in ``QApplication.topLevelWidgets()``.

Red first: the default runner has no smoke test yet (T10 review LATER). The performer changes ``src`` only.
"""
from __future__ import annotations

import os
import threading
import time
from collections.abc import Callable
from typing import Any

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
pytest.importorskip("pyqtgraph")
pytestmark = pytest.mark.gui

from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from fra.gui.controller import SHUTDOWN_TIMEOUT_S  # noqa: E402
from tests.e2e.helpers import OFF_TEXT, ON_TEXT, POINTS, app, rig_settings, sim_factory_for  # noqa: E402

DEADLINE_S = 60.0
SLOW_SETTLE_S = 0.05  # per point: a sweep of ~1 s so a Stop or a close can land mid-sweep


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    return QApplication.instance() or QApplication([])  # type: ignore[return-value]


class Driver:
    """A 20 ms Qt timer state machine run inside the runner's ``qt.exec()``; ``step(window, drv)`` returns True when done."""

    def __init__(self, step: Callable[[Any, "Driver"], bool]) -> None:
        self.step, self.log, self.window = step, {}, None
        self.timed_out = False
        self.start = time.monotonic()
        self.timer = QTimer()
        self.timer.setInterval(20)
        self.timer.timeout.connect(self._tick)

    def _find(self) -> Any:
        from fra.gui.window import MainWindow

        return next((w for w in QApplication.topLevelWidgets() if isinstance(w, MainWindow) and w.isVisible()), None)

    def _tick(self) -> None:
        if time.monotonic() - self.start > DEADLINE_S:
            self.timed_out = True
            self.finish()
            return
        self.window = self.window or self._find()
        if self.window is not None and self.step(self.window, self):
            self.timer.stop()

    def finish(self) -> None:
        self.timer.stop()
        QApplication.closeAllWindows()
        QTimer.singleShot(0, QApplication.quit)

    def run_default_runner(self, argv: list[str], sims: list[Any], **over: Any) -> tuple[int, float]:
        """Call ``fra.app.run`` with NO gui_runner (the default Qt runner); returns (rc, seconds)."""
        self.timer.start()
        t0 = time.monotonic()
        rc = app().run(argv, settings=rig_settings(None, autoScale=True, **over), sim_factory=sim_factory_for(sims))
        return rc, time.monotonic() - t0


def _connect_start(win: Any, d: Driver) -> None:
    state = win.controller.display_state.value
    if state == "disconnected" and not d.log.get("connected"):
        d.log["connected"] = True
        win.connect_button.click()
    elif state == "idle" and not d.log.get("started"):
        d.log["started"] = True
        win.start_button.click()


def test_t9_default_runner_opens_the_window_with_the_desk_controls_and_exits_0_when_it_closes(qapp: QApplication) -> None:
    """FRA-UI-01 VerifyGuiOnPc: settings, connect, start, stop, plot, export; then a clean exit."""
    def step(win: Any, d: Driver) -> bool:
        d.log["visible"] = win.isVisible()
        d.log["title"] = win.windowTitle()
        d.log["controls"] = [bool(getattr(win, n, None)) for n in
                             ("connect_button", "start_button", "stop_button", "export_button", "plot_view", "setup_editors")]
        d.log["state"] = win.controller.display_state.value
        d.finish()
        return True

    d = Driver(step)
    sims: list[Any] = []
    rc, _ = d.run_default_runner(["--sim"], sims)
    assert not d.timed_out and rc == 0
    assert d.log["visible"] is True and d.log["title"]
    assert all(d.log["controls"]) and d.log["state"] == "disconnected"


def test_t9_a_sim_sweep_through_the_default_runner_puts_every_point_on_the_plot_and_in_the_store(qapp: QApplication) -> None:
    """FRA-UI-02 + FRA-SYS-02: per-point plot update, wrapped point in the store, nothing double stored."""
    def step(win: Any, d: Driver) -> bool:
        _connect_start(win, d)
        counts = d.log.setdefault("plot_counts", [])
        n = len(win.plot_view.plot_data.frequencies)
        if not counts or counts[-1] != n:
            counts.append(n)
        if win.controller.display_state.value == "done":
            d.log["gain_xy"] = win.plot_view.gain_curve.getData()
            d.log["phase_xy"] = win.plot_view.phase_curve.getData()
            d.finish()
            return True
        return False

    d = Driver(step)
    sims: list[Any] = []
    rc, _ = d.run_default_runner(["--sim"], sims)
    assert not d.timed_out and rc == 0
    counts = d.log["plot_counts"]
    assert counts == sorted(counts) and counts[-1] == POINTS, counts  # grows, never shrinks, ends at every point
    gx, gy = d.log["gain_xy"]
    px, py = d.log["phase_xy"]
    assert len(gx) == len(gy) == len(px) == len(py) == POINTS
    assert all(a < b for a, b in zip(gx, gx[1:]))  # frequencies ascend, one point each (no double store)
    assert not sims[0].output_is_on() and OFF_TEXT in sims[0].command_log


def test_t9_the_runner_wiring_keeps_one_store_fed_once_per_point(qapp: QApplication) -> None:
    """T8 review LATER (b), T10 wiring: the store behind the window holds POINTS points, not 2 x POINTS."""
    seen: dict[str, Any] = {}
    real_build = app().build_gui_wiring

    def spy(*a: Any, **k: Any) -> Any:
        w = real_build(*a, **k)
        seen["wiring"] = w
        return w

    def step(win: Any, d: Driver) -> bool:
        _connect_start(win, d)
        if win.controller.display_state.value == "done":
            seen["stored"] = len(seen["wiring"].store.snapshot())
            d.finish()
            return True
        return False

    d = Driver(step)
    mp = pytest.MonkeyPatch()
    mp.setattr(app(), "build_gui_wiring", spy)
    try:
        rc, _ = d.run_default_runner(["--sim"], [])
    finally:
        mp.undo()
    assert not d.timed_out and rc == 0
    assert seen["stored"] == POINTS


def test_t9_stop_in_the_window_runs_safe_off_within_the_bound_and_keeps_the_window_usable(qapp: QApplication) -> None:
    """FRA-SAFE-01 / FRA-UI-03: Stop sends the WaveGen off command; the window returns to idle; the points so far stay."""
    sims: list[Any] = []

    def step(win: Any, d: Driver) -> bool:
        _connect_start(win, d)
        state = win.controller.display_state.value
        n = len(win.plot_view.plot_data.frequencies)
        if state == "sweeping" and n >= 2 and "stop_at" not in d.log:
            d.log["stop_enabled"] = win.stop_button.isEnabled()
            d.log["stop_at"] = time.monotonic()
            win.stop_button.click()
        elif "stop_at" in d.log and state == "idle":
            d.log["stopped_in_s"] = time.monotonic() - d.log["stop_at"]
            d.log["points_kept"] = len(win.plot_view.plot_data.frequencies)
            d.log["output_on_after_stop"] = sims[0].output_is_on()
            d.log["start_enabled_again"] = win.start_button.isEnabled()
            d.finish()
            return True
        return False

    d = Driver(step)
    rc, _ = d.run_default_runner(["--sim"], sims, settleTime=SLOW_SETTLE_S)
    assert not d.timed_out and rc == 0
    assert d.log["stop_enabled"] is True
    assert d.log["output_on_after_stop"] is False
    assert d.log["stopped_in_s"] < SHUTDOWN_TIMEOUT_S  # the bound of the GUI (provisional, safeStopTime open)
    assert 2 <= d.log["points_kept"] < POINTS
    assert d.log["start_enabled_again"] is True
    log = sims[0].command_log
    assert log.index(OFF_TEXT, log.index(ON_TEXT)) > log.index(ON_TEXT)


def test_t9_closing_the_window_mid_sweep_runs_safe_off_and_stops_the_worker_within_the_bound(qapp: QApplication) -> None:
    """FRA-SWP-18/19 AppExitRequested: close while sweeping -> output off, worker thread gone, runner returns 0 fast."""
    sims: list[Any] = []
    before = {t.ident for t in threading.enumerate()}

    def step(win: Any, d: Driver) -> bool:
        _connect_start(win, d)
        if win.controller.display_state.value == "sweeping" and len(win.plot_view.plot_data.frequencies) >= 2:
            d.log["closed_at"] = time.monotonic()
            win.close()
            return True
        return False

    d = Driver(step)
    rc, _ = d.run_default_runner(["--sim"], sims, settleTime=SLOW_SETTLE_S)
    assert not d.timed_out and rc == 0
    assert time.monotonic() - d.log["closed_at"] < SHUTDOWN_TIMEOUT_S + 2.0
    assert not sims[0].output_is_on()
    assert OFF_TEXT in sims[0].command_log[sims[0].command_log.index(ON_TEXT):]
    leaked = [t for t in threading.enumerate() if t.ident not in before and t.is_alive() and "sim" not in t.name.lower()]
    assert not leaked, [t.name for t in leaked]


def test_t9_the_gui_runner_returns_the_exit_code_of_qt_and_closes_the_controller_once(qapp: QApplication) -> None:
    """The runner's contract: after exec() the controller is closed (shutdown once); a second close is a no-op."""
    shutdowns: list[int] = []
    real_build = app().build_gui_wiring

    def spy(*a: Any, **k: Any) -> Any:
        w = real_build(*a, **k)
        inner = w.worker.shutdown
        w.worker.shutdown = lambda timeout=None: (shutdowns.append(1), inner(timeout))[1]
        return w

    def step(win: Any, d: Driver) -> bool:
        d.finish()
        return True

    d = Driver(step)
    mp = pytest.MonkeyPatch()
    mp.setattr(app(), "build_gui_wiring", spy)
    try:
        rc, _ = d.run_default_runner(["--sim"], [])
    finally:
        mp.undo()
    assert rc == 0 and len(shutdowns) == 1
