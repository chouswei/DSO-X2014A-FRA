# ruff: noqa: E501
"""Qt layer for FRA-UI-01/02/03, FRA-SYS-02, FRA-SYS-03. Needs PySide6 + pyqtgraph (extra ``gui``, offscreen).

NOTE for the keeper: CI installs only ``.[dev]``, so these tests skip in CI until the workflow installs ``.[gui]``
(``.github/workflows/ci.yml`` belongs to T0, not to this part). They are red locally with the extra installed.
"""
from __future__ import annotations

import os
import socket
import time
from collections.abc import Iterator
from typing import Any

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
pytest.importorskip("pyqtgraph")
pytestmark = pytest.mark.gui

from PySide6.QtWidgets import QApplication, QLabel  # noqa: E402

from fra.contracts import SweepCommandCode, SweepConfig, SweepStateName, SweepStatus  # noqa: E402
from tests.gui.helpers import make_controller, pt  # noqa: E402


@pytest.fixture(scope="module")
def app() -> Iterator[QApplication]:
    yield QApplication.instance() or QApplication([])


def _window(app: QApplication, **kw: Any) -> tuple[Any, Any, Any]:
    from fra.gui.window import MainWindow

    ctl, worker, store = make_controller(**kw)
    win = MainWindow(ctl)
    return win, ctl, worker


def test_fra_ui_01_the_main_window_has_connect_start_stop_export_controls_and_a_status_label(app: QApplication) -> None:
    win, _, _ = _window(app)
    for name in ("connect_button", "start_button", "stop_button", "export_button"):
        assert hasattr(win, name), name
    assert isinstance(win.status_label, QLabel)


def test_fra_ui_01_every_setup_field_has_an_editor_keyed_by_its_settings_name(app: QApplication) -> None:
    win, _, _ = _window(app)
    for key in ("startFrequency", "stopFrequency", "pointsPerDecade", "amplitude", "offset", "outputLoad",
                "inputChannel", "outputChannel", "inputProbe", "outputProbe", "settleTime", "averages",
                "autoScale", "host", "tcpPort"):
        assert key in win.setup_editors, key


def test_fra_ui_01_editing_a_value_reaches_the_controller_and_the_posted_config(app: QApplication) -> None:
    win, ctl, worker = _window(app)
    win.set_setup_value("startFrequency", 25.0)
    win.connect_button.click()
    assert isinstance(worker.accepted, SweepConfig) and worker.accepted.startFrequency == 25.0


def test_fra_ui_01_the_status_label_shows_the_connected_identification_after_a_poll(app: QApplication) -> None:
    win, _, _ = _window(app)
    win.connect_button.click()
    win.poll()
    assert "MAKER,MODEL,SN,1.0" in win.status_label.text()


def test_fra_exp_05_the_export_button_is_enabled_only_in_disconnected_idle_and_done(app: QApplication) -> None:
    win, ctl, worker = _window(app)
    seen = {}
    for name in SweepStateName:
        worker._status.append(SweepStatus(stateName=name, outputStateUnknown=False))
        win.poll()
        seen[name] = win.export_button.isEnabled()
    assert seen == {SweepStateName.idle: True, SweepStateName.connecting: False, SweepStateName.ready: True,
                    SweepStateName.sweeping: False, SweepStateName.complete: True, SweepStateName.failed: True}


def test_fra_ui_03_the_stop_button_is_enabled_while_sweeping_and_posts_request_stop(app: QApplication) -> None:
    win, ctl, worker = _window(app)
    win.connect_button.click()
    win.start_button.click()
    win.poll()
    assert win.stop_button.isEnabled()
    win.stop_button.click()
    win.poll()
    assert not worker.sweeping and not win.stop_button.isEnabled()


def test_fra_ui_03_a_timer_drives_the_poll_with_the_positive_provisional_interval(app: QApplication) -> None:
    from fra.gui.controller import POLL_INTERVAL_MS

    win, _, _ = _window(app)
    assert win.timer.isActive() and win.timer.interval() == POLL_INTERVAL_MS > 0


def test_fra_ui_03_the_window_keeps_working_when_socket_and_sleep_would_raise(app: QApplication, monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*a: object, **k: object) -> None:
        raise AssertionError("the GUI thread must not touch the network or sleep")

    win, _, worker = _window(app)
    monkeypatch.setattr(socket, "socket", boom)
    monkeypatch.setattr(time, "sleep", boom)
    win.connect_button.click()
    win.start_button.click()
    worker.produce_point(pt(10.0))
    win.poll()
    assert len(win.plot_view.plot_data.frequencies) == 1


def test_fra_ui_03_closing_the_window_shuts_the_worker_down(app: QApplication) -> None:
    win, _, worker = _window(app)
    win.close()
    assert worker.shutdown_calls == 1


def test_fra_sys_02_the_bode_view_has_a_gain_curve_and_a_phase_curve_against_log_frequency(app: QApplication) -> None:
    from fra.gui.plot import BodePlotView

    view = BodePlotView()
    assert view.gain_curve is not view.phase_curve
    for plot in view.plots:  # the two pyqtgraph PlotItems: gain on top, phase below
        assert plot.getViewBox().state["logMode"][0] is True
    assert len(view.plots) == 2


def test_fra_sys_02_ten_points_from_the_worker_give_ten_points_on_each_curve(app: QApplication) -> None:
    win, _, worker = _window(app)
    win.connect_button.click()
    win.start_button.click()
    for i in range(10):
        worker.produce_point(pt(10.0 * 1.5**i, phase=-10.0 * i))
    win.poll()
    gx, _gy = win.plot_view.gain_curve.getData()
    px, _py = win.plot_view.phase_curve.getData()
    assert len(gx) == 10 and len(px) == 10


def test_fra_sys_02_the_phase_curve_draws_the_unwrapped_phase(app: QApplication) -> None:
    from fra.gui.plot import BodePlotView

    view = BodePlotView()
    view.add_point(pt(10.0, phase=170.0))
    view.add_point(pt(20.0, phase=-170.0))
    assert list(view.phase_curve.getData()[1]) == [170.0, 190.0]


def test_fra_sys_03_connect_posts_host_and_port_only_through_the_sweep_config_before_request_connect(app: QApplication) -> None:
    from tests.sweep.helpers import make_settings

    win, _, worker = _window(app, settings=make_settings(host="127.0.0.1", tcpPort=5099))
    order: list[object] = []
    orig = worker.post_command
    worker.post_command = lambda c: (order.append(c), orig(c))[1]  # type: ignore[method-assign]
    win.connect_button.click()
    assert isinstance(order[0], SweepConfig) and (order[0].hostAddress, order[0].tcpPort) == ("127.0.0.1", 5099)
    assert order[1].code is SweepCommandCode.requestConnect
