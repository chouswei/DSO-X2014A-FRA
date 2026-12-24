# ruff: noqa: E501
"""FRA-UI-01, FRA-UI-02, FRA-UI-03, FRA-EXP-05 (Qt-free logic). Desk wording in the test docstrings."""
from __future__ import annotations

import ast
import importlib.util
from pathlib import Path

import pytest

from fra.contracts import (
    ExportOutcome,
    GuiDisplayState,
    LinkEvent,
    LinkEventKind,
    SweepCommandCode,
    SweepConfig,
    SweepStateName,
    SweepStatus,
)
from tests.gui.helpers import make_controller, pt

S = SweepStateName
G = GuiDisplayState


def _status(name: SweepStateName, *, unknown: bool = False) -> SweepStatus:
    return SweepStatus(stateName=name, outputStateUnknown=unknown)


# --- FRA-UI-01: a desktop GUI controls the sweep; follows the sweep controller, adds no state machine -----
@pytest.mark.parametrize("state,shown", [
    (S.idle, G.disconnected), (S.failed, G.disconnected), (S.connecting, G.connecting),
    (S.ready, G.idle), (S.sweeping, G.sweeping), (S.complete, G.done)])
def test_fra_ui_01_every_controller_state_maps_to_the_desk_display_state(state: SweepStateName, shown: GuiDisplayState) -> None:
    from fra.gui.display import display_state_for

    assert display_state_for(state) is shown


def test_fra_ui_01_the_display_state_follows_the_status_events_through_the_mapping() -> None:
    ctl, worker, _ = make_controller()
    assert ctl.display_state is G.disconnected
    for name, shown in [(S.connecting, G.connecting), (S.ready, G.idle), (S.sweeping, G.sweeping),
                        (S.complete, G.done), (S.failed, G.disconnected)]:
        worker._status.append(_status(name))
        ctl.poll()
        assert ctl.display_state is shown, name


def test_fra_ui_01_the_connecting_state_is_shown_when_the_controller_reports_it() -> None:
    # T6 cm12 LATER (b): the engine never publishes `connecting` today; the GUI side only has to map it.
    ctl, worker, _ = make_controller()
    worker._status.append(_status(S.connecting))
    ctl.poll()
    assert ctl.display_state is G.connecting


def test_fra_ui_01_configure_requested_takes_done_back_to_idle_and_app_exit_leaves_for_disconnected() -> None:
    ctl, worker, _ = make_controller()
    worker._status.append(_status(S.complete))
    ctl.poll()
    ctl.configure()
    assert ctl.display_state is G.idle
    worker._status.append(_status(S.ready))
    ctl.poll()
    ctl.close()
    assert ctl.display_state is G.disconnected


def test_fra_ui_01_warnings_change_no_display_state_and_are_shown() -> None:
    ctl, worker, _ = make_controller()
    worker._status.append(_status(S.sweeping))
    ctl.poll()
    worker._status.append(SweepStatus(stateName=S.sweeping, outputStateUnknown=False, lastWarning="acquisitionFailed"))
    ctl.poll()
    assert ctl.display_state is G.sweeping and "acquisitionFailed" in " ".join(ctl.warnings)


def test_fra_ui_01_output_state_unknown_is_shown_on_the_status_line() -> None:
    ctl, worker, _ = make_controller()
    worker._status.append(_status(S.failed, unknown=True))
    ctl.poll()
    assert "output state unknown" in ctl.status_text


def test_fra_ui_01_error_event_detail_is_kept_on_the_status_line() -> None:
    ctl, worker, _ = make_controller()
    worker._status.append(LinkEvent(kind=LinkEventKind.error, detail="setup refused: a sweep is running"))
    ctl.poll()
    assert "setup refused: a sweep is running" in ctl.status_text


def test_fra_ui_01_connect_posts_the_setup_first_then_request_connect_and_shows_the_identification() -> None:
    ctl, worker, _ = make_controller()
    posted: list[object] = []
    orig = worker.post_command
    worker.post_command = lambda c: (posted.append(c), orig(c))[1]  # type: ignore[method-assign]
    ctl.connect()
    assert isinstance(posted[0], SweepConfig) and posted[1].code is SweepCommandCode.requestConnect  # type: ignore[attr-defined]
    ctl.poll()
    assert "MAKER,MODEL,SN,1.0" in ctl.status_text


def test_fra_ui_01_a_setup_that_fails_the_config_checks_is_shown_and_nothing_is_posted() -> None:
    from tests.sweep.helpers import make_settings

    ctl, worker, _ = make_controller(settings=make_settings(startFrequency=500.0, stopFrequency=10.0))
    ctl.connect()
    assert worker.accepted is None and not worker.connected and ctl.status_text


def test_fra_ui_01_start_and_stop_post_the_commands_for_the_worker_thread() -> None:
    ctl, worker, _ = make_controller()
    ctl.connect()
    ctl.start()
    assert worker.sweeping
    ctl.stop()
    assert not worker.sweeping


def test_fra_ui_01_settings_edited_in_the_gui_round_trip_through_the_settings_file(tmp_path: Path) -> None:
    ctl, _, _ = make_controller(settings_path=tmp_path / "s.json")
    ctl.set_setup("startFrequency", 25.0)
    ctl.set_setup("inputProbe", "x10")
    ctl.save_setup()
    ctl2, _, _ = make_controller(settings_path=tmp_path / "s.json")
    ctl2.load_setup()
    assert ctl2.setup_values["startFrequency"] == 25.0 and str(ctl2.setup_values["inputProbe"]).endswith("x10")


def test_fra_ui_01_probe_ratios_are_x1_unless_set() -> None:
    ctl, _, _ = make_controller()
    assert str(ctl.setup_values["inputProbe"]).endswith("x1") and str(ctl.setup_values["outputProbe"]).endswith("x1")


def test_fra_ui_01_a_refused_settings_load_is_shown_not_raised(tmp_path: Path) -> None:
    bad = tmp_path / "s.json"
    bad.write_text("{not json", encoding="utf-8")
    ctl, _, _ = make_controller(settings_path=bad)
    ctl.load_setup()
    assert ctl.status_text


# --- FRA-UI-02: live plot, phase unwrapped for display only ------------------------------------------------
def test_fra_ui_02_unwrap_adds_multiples_of_360_so_neighbours_differ_by_at_most_180() -> None:
    from fra.gui.plotdata import unwrap_phase

    assert unwrap_phase([170.0, -170.0]) == [170.0, 190.0]
    assert unwrap_phase([-170.0, 170.0]) == [-170.0, -190.0]
    out = unwrap_phase([10.0, 120.0, -130.0, -20.0, 100.0, -150.0])
    assert all(abs(b - a) <= 180.0 for a, b in zip(out, out[1:]))
    assert all((o - i) % 360 == 0 for o, i in zip(out, [10.0, 120.0, -130.0, -20.0, 100.0, -150.0]))


def test_fra_ui_02_the_plot_data_holds_the_unwrapped_display_phase_and_the_store_keeps_the_wrapped_one() -> None:
    from fra.gui.plotdata import PlotData

    ctl, worker, store = make_controller()
    data = PlotData()
    for f, ph in [(10.0, 170.0), (20.0, -170.0)]:
        p = pt(f, phase=ph)
        worker.produce_point(p)
        store.on_point(p)
        data.add_point(p)
    assert data.phase_deg == [170.0, 190.0]
    assert [p.phaseDeg for p in store.snapshot()] == [170.0, -170.0]


def test_fra_ui_02_invalid_points_are_not_drawn_and_clipped_points_are_marked() -> None:
    from fra.gui.plotdata import PlotData

    data = PlotData()
    data.add_point(pt(10.0))
    data.add_point(pt(20.0, valid=False))
    data.add_point(pt(30.0, clipped=True))
    assert data.frequencies == [10.0, 30.0] and data.clipped_frequencies == [30.0]


def test_fra_ui_02_the_controller_hands_each_drained_point_to_the_plot_after_each_poll() -> None:
    ctl, worker, _ = make_controller()
    for f in (10.0, 20.0, 40.0):
        worker.produce_point(pt(f))
    ctl.poll()
    assert ctl.plot_data.frequencies == [10.0, 20.0, 40.0]


# --- FRA-UI-03: Stop available while sweeping; never blocks on instrument I/O ------------------------------
def test_fra_ui_03_stop_is_enabled_for_as_long_as_a_sweep_is_running_and_only_then() -> None:
    from fra.gui.display import stop_enabled

    assert [g for g in G if stop_enabled(g)] == [G.sweeping]


def test_fra_ui_03_poll_reads_the_worker_only_through_the_two_drains() -> None:
    ctl, worker, _ = make_controller()
    calls: list[str] = []
    worker.drain_status = lambda: (calls.append("s"), [])[1]  # type: ignore[method-assign]
    worker.drain_points = lambda: (calls.append("p"), [])[1]  # type: ignore[method-assign]
    ctl.poll()
    assert sorted(calls) == ["p", "s"]


def test_fra_ui_03_the_gui_package_does_no_instrument_io_and_never_sleeps() -> None:
    found = importlib.util.find_spec("fra.gui")
    assert found is not None and found.submodule_search_locations
    banned = ("socket", "fra.link", "fra.instrument", "fra.sim", "fra.sweep")
    for path in Path(next(iter(found.submodule_search_locations))).rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            mods = [a.name for a in node.names] if isinstance(node, ast.Import) else (
                [node.module or ""] if isinstance(node, ast.ImportFrom) else [])
            assert not [m for m in mods if any(m == b or m.startswith(b + ".") for b in banned)], (path.name, mods)
            if isinstance(node, ast.Attribute) and node.attr == "sleep":
                raise AssertionError(f"{path.name}: sleep call")


def test_fra_ui_03_the_poll_interval_is_a_positive_named_provisional_constant() -> None:
    from fra.gui import controller

    assert controller.POLL_INTERVAL_MS > 0


def test_fra_ui_03_closing_shuts_the_worker_down_once_and_drains_once_more() -> None:
    ctl, worker, _ = make_controller()
    drains: list[int] = []
    orig = worker.drain_status
    worker.drain_status = lambda: (drains.append(worker.shutdown_calls), orig())[1]  # type: ignore[method-assign]
    ctl.close()
    ctl.close()
    assert worker.shutdown_calls == 1 and drains and drains[-1] == 1


# --- FRA-EXP-05: export in disconnected, idle and done ----------------------------------------------------
def test_fra_exp_05_export_is_allowed_exactly_in_disconnected_idle_and_done() -> None:
    from fra.gui.display import export_allowed

    assert {g for g in G if export_allowed(g)} == {G.disconnected, G.idle, G.done}


def test_fra_exp_05_a_partial_curve_can_be_exported_after_a_link_error(tmp_path: Path) -> None:
    ctl, worker, store = make_controller()
    for f in (10.0, 20.0):
        p = pt(f)
        worker.produce_point(p)
    ctl.poll()
    worker._status.append(_status(S.failed))
    ctl.poll()
    assert ctl.display_state is G.disconnected
    out = tmp_path / "r.csv"
    assert ctl.export(out) is ExportOutcome.exported
    assert len(out.read_text(encoding="utf-8").splitlines()) == 3


def test_fra_exp_05_export_while_sweeping_is_refused_and_writes_nothing(tmp_path: Path) -> None:
    ctl, worker, _ = make_controller()
    worker.produce_point(pt(10.0))
    worker._status.append(_status(S.sweeping))
    ctl.poll()
    ctl.export(tmp_path / "r.csv")
    assert not (tmp_path / "r.csv").exists() and ctl.status_text


@pytest.mark.parametrize("outcome", [o for o in ExportOutcome if o is not ExportOutcome.exported])
def test_fra_exp_05_every_export_refusal_is_shown(tmp_path: Path, outcome: ExportOutcome) -> None:
    ctl, _, _ = make_controller()
    ctl.exporter = type("E", (), {"export": lambda self, r: type("R", (), {"result": outcome, "detail": None})()})()
    assert ctl.export(tmp_path / "r.csv") is outcome
    assert outcome.value in ctl.status_text


# --- FRA-SYS-03: the PC operates the instrument over Ethernet, through the worker only -------------------
def test_fra_sys_03_the_host_and_port_reach_the_worker_only_inside_the_posted_config() -> None:
    from tests.sweep.helpers import make_settings

    ctl, worker, _ = make_controller(settings=make_settings(host="127.0.0.1", tcpPort=5099))
    ctl.connect()
    assert worker.accepted is not None and (worker.accepted.hostAddress, worker.accepted.tcpPort) == ("127.0.0.1", 5099)
    assert worker.connected


def test_fra_sys_03_a_connect_with_no_host_is_refused_by_the_worker_and_the_refusal_is_shown() -> None:
    from tests.sweep.helpers import make_settings

    ctl, worker, _ = make_controller(settings=make_settings(host=None))
    ctl.connect()
    ctl.poll()
    assert not worker.connected and ctl.status_text


def test_fra_sys_02_the_plot_data_x_axis_is_the_requested_frequency_in_hz() -> None:
    from fra.gui.plotdata import PlotData

    data = PlotData()
    data.add_point(pt(1000.0))
    assert data.frequencies == [1000.0] and data.gain_db == [-3.0]
