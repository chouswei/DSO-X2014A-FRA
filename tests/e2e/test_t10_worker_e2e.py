# ruff: noqa: E501
"""FRA-SYS-01 / FRA-CHK-01, -02, -05 end to end, no GUI window: GuiWiring (real worker, store, exporter, controller)
against the TCP simulator on loopback."""
from __future__ import annotations

import csv
import dataclasses
import json
from pathlib import Path

from fra.contracts import ExportOutcome, LinkEvent, LinkEventKind, SelfCheckResult
from fra.selfcheck import RcSelfCheck
from fra.selfcheck.through import check_through
from tests.e2e.helpers import (
    OFF_TEXT,
    ON_TEXT,
    POINTS,
    gui_run,
    rig_settings,
    sim_rig,
    wait_until,
)


def test_fra_sys_01_a_20_point_rc_sweep_runs_end_to_end_and_the_rc_self_check_passes(tmp_path: Path) -> None:
    assert POINTS == 21  # 5 points per decade over 4 decades, ends included (FRA-SWP-12); the row says "20-point"
    with sim_rig() as sim:
        # autoScale on: at a fixed 1 V/div the 8 bit record of the RC output (gain 0.016 at 100 kHz) is under 1 LSB (FRA-ACQ-03)
        s = rig_settings(sim, autoScale=True)
        g = gui_run(s)
        try:
            assert g.sweep(), g.controller.status_text
            pts = g.wiring.store.snapshot()
            assert len(pts) == POINTS  # exactly once each (store wired once)
            assert all(p.valid for p in pts)
            assert RcSelfCheck(s).run(g.wiring.store) is SelfCheckResult["pass"]  # FRA-CHK-01, -02
            out = tmp_path / "r.csv"
            assert g.controller.export(out) is ExportOutcome.exported
            rows = list(csv.DictReader(out.open()))
            assert len(rows) == POINTS
            assert [float(r["frequency_Hz"]) for r in rows] == [p.frequency for p in pts]
        finally:
            g.close()
        assert not sim.output_is_on() and sim.command_log[-1] != ON_TEXT


def test_fra_sys_01_the_setup_is_posted_before_connect_and_drains_work_after_shutdown() -> None:
    from fra.contracts import SweepCommandCode, SweepConfig
    with sim_rig() as sim:
        posted: list[object] = []
        g = gui_run(rig_settings(sim))
        real = g.wiring.worker.post_command
        g.wiring.worker.post_command = lambda c: (posted.append(c), real(c))[1]  # type: ignore[method-assign]
        try:
            assert g.sweep()
        finally:
            ended = g.wiring.worker.shutdown(10.0)
        assert ended is True
        kinds = [c.code if hasattr(c, "code") else SweepConfig for c in posted]
        assert kinds.index(SweepConfig) < kinds.index(SweepCommandCode.requestConnect)  # FRA-SWP-17
        g.wiring.worker.drain_status()  # valid after shutdown, no raise (FRA-SWP-18)
        g.wiring.worker.drain_points()


def test_fra_sys_01_the_json_export_of_the_same_store_has_the_same_points(tmp_path: Path) -> None:
    from fra.contracts import ExportRequest
    with sim_rig() as sim:
        g = gui_run(rig_settings(sim))
        try:
            assert g.sweep()
            path = tmp_path / "r.json"
            assert g.wiring.json_exporter.export(ExportRequest(path=str(path))).result is ExportOutcome.exported
            assert len(json.loads(path.read_text())) == POINTS
        finally:
            g.close()


# --- fault injection ---------------------------------------------------------------------------------------
def test_fra_safe_01_a_link_drop_mid_sweep_reports_failure_and_the_front_end_sees_the_lost_event() -> None:
    with sim_rig() as sim:
        g = gui_run(rig_settings(sim))
        try:
            g.controller.connect()
            assert g.until_state("idle")
            sim.inject_drop_connection("wgenFrequencySet", times=1)
            g.controller.start()
            assert g.until_status_contains("lost") or g.until_state("disconnected")
            assert g.controller.display_state.value == "disconnected"  # failed maps to disconnected
            assert "output state unknown" in g.controller.status_text or "lost" in g.controller.status_text
        finally:
            g.close()


def test_fra_safe_01_an_scpi_error_shows_as_a_link_event_error_with_detail_in_the_drained_events() -> None:
    # Desk FRA-LINK-05 "shall report each SCPI or link error to its caller" and FRA-LINK-07 "report ... the events connected,
    # failed, error, lost and timedOut"; no desk requirement keeps the detail in the status text after the sweep ends failed.
    drained: list[object] = []

    def recording_builder(settings: object, *, points: object = None) -> object:
        from fra.sweep import SweepWorker

        worker = SweepWorker(settings, points=points)  # type: ignore[arg-type]
        inner = worker.drain_status

        def drain() -> list[object]:
            items = inner()
            drained.extend(items)
            return items

        worker.drain_status = drain  # type: ignore[method-assign]
        return worker

    with sim_rig() as sim:
        g = gui_run(rig_settings(sim), worker_builder=recording_builder)
        try:
            g.controller.connect()
            assert g.until_state("idle")
            sim.inject_error("wgenFrequencySet", code=-200, message="Execution error", times=1)
            g.controller.start()
            assert wait_until(lambda: (g.poll(), any(
                isinstance(i, LinkEvent) and i.kind is LinkEventKind.error and "Execution error" in (i.detail or "")
                for i in drained))[1]), g.controller.status_text
        finally:
            g.close()


def test_fra_safe_01_after_a_stop_the_sim_output_is_off() -> None:
    with sim_rig() as sim:
        g = gui_run(rig_settings(sim, settleTime=0.05))
        try:
            g.controller.connect()
            assert g.until_state("idle")
            g.controller.start()
            assert g.until_state("sweeping")
            g.controller.stop()
            assert g.until_state("idle") or g.until_state("disconnected")
        finally:
            g.close()
        assert not sim.output_is_on()
        assert OFF_TEXT in sim.command_log


# --- FRA-CHK-05 through reference and the skew correction ----------------------------------------------------
def test_fra_chk_05_through_run_with_a_channel_dt_fails_then_passes_after_its_own_correction_is_applied() -> None:
    from fra.sim import ThroughDut
    with sim_rig(dut=ThroughDut(), channel_dt_s=2e-6) as sim:  # 360*f*dt: 7.2 deg at 10 kHz
        s1 = rig_settings(sim)
        g1 = gui_run(s1)
        try:
            assert g1.sweep()
            first = g1.wiring.store.snapshot()
        finally:
            g1.close()
        res = check_through(first, tolerance_db=s1.throughToleranceDb, tolerance_phase_deg=s1.throughTolerancePhaseDeg)
        assert res.result is SelfCheckResult["fail"]  # the skew exceeds the tolerance
        table = [{"frequency": c.frequency, "gainDb": c.gainDb, "phaseDeg": c.phaseDeg} for c in res.corrections]
        s2 = dataclasses.replace(rig_settings(sim), skewTable=table)
        g2 = gui_run(s2)
        try:
            assert g2.sweep()
            second = g2.wiring.store.snapshot()
        finally:
            g2.close()
        again = check_through(second, tolerance_db=s2.throughToleranceDb, tolerance_phase_deg=s2.throughTolerancePhaseDeg)
        assert again.result is SelfCheckResult["pass"]  # FRA-ANA-08 applied the first run's correction


def test_fra_chk_05_an_offset_beyond_the_tolerance_fails_the_through_check() -> None:
    from fra.sim import ThroughDut
    with sim_rig(dut=ThroughDut(), freq_offset_hz=0.0, channel_dt_s=5e-6) as sim:
        s = rig_settings(sim, throughTolerancePhaseDeg=0.5)
        g = gui_run(s)
        try:
            assert g.sweep()
            pts = g.wiring.store.snapshot()
        finally:
            g.close()
        res = check_through(pts, tolerance_db=s.throughToleranceDb, tolerance_phase_deg=s.throughTolerancePhaseDeg)
        assert res.result is SelfCheckResult["fail"]


def test_t10_the_link_events_of_a_good_sweep_have_no_error_kind() -> None:
    with sim_rig() as sim:
        g = gui_run(rig_settings(sim))
        events: list[object] = []
        real = g.wiring.worker.drain_status
        g.wiring.worker.drain_status = lambda: (lambda xs: (events.extend(xs), xs)[1])(real())  # type: ignore[method-assign]
        try:
            assert g.sweep()
        finally:
            g.close()
        assert not [e for e in events if getattr(e, "kind", None) is LinkEventKind.error]
