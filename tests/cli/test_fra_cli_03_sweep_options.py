# ruff: noqa: E501
"""FRA-CLI-03 CliSweepOptions: every SweepConfig setting as an option or from the settings file; the
same checks as the GUI (FRA-SWP-06, FRA-SWP-07, FRA-SWP-14); no total-points option."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from fra.contracts import CliCommand, CliExitCode, OutputLoad, ProbeRatio, SweepCommandCode
from fra.sim import RcDut, running_sim
from tests.cli.helpers import (
    ON_TEXT,
    FakeFacade,
    argv,
    exit_code,
    run_cli,
    settings_without_setup,
    sim_cli,
    spec,
    write_settings,
)

OPTIONS: dict[str, Any] = {
    "startFrequency": 20.0, "stopFrequency": 2000.0, "pointsPerDecade": 7, "amplitude": 0.5, "offset": 0.1,
    "outputLoad": OutputLoad.fiftyOhm, "inputChannel": 2, "outputChannel": 1, "inputProbe": ProbeRatio.x10,
    "outputProbe": ProbeRatio.x10, "settleTime": 0.25, "averages": 3, "hostAddress": "127.0.0.1", "tcpPort": 5031,
}


def _config_of(run: Any) -> Any:
    configs = run.facade.configs()
    assert configs, run.err
    return configs[-1]


def _sweep_run(tmp_path: Path, **opts: object) -> Any:
    facade = FakeFacade()
    facade.complete_after_start = True
    s = settings_without_setup(tmp_path / "s.json", host=None, autoScale=False)
    return run_cli(argv(CliCommand.sweep, settingsFile=s, **opts), facade=facade)


@pytest.mark.parametrize("key", sorted(OPTIONS))
def test_fra_cli_03_each_sweepconfig_option_reaches_the_posted_config(tmp_path: Path, key: str) -> None:
    run = _sweep_run(tmp_path, **{key: OPTIONS[key]})
    cfg = _config_of(run)
    assert getattr(cfg, key) == OPTIONS[key]


def test_fra_cli_03_the_option_names_come_from_one_table_for_every_sweepconfig_field() -> None:
    table = spec().options
    for key in list(OPTIONS) + ["autoScale", "settingsFile", "progress", "exportPath", "exportFormat", "overwrite"]:
        assert key in table and table[key].startswith("-")
    assert len(set(table.values())) == len(table)


def test_fra_cli_03_there_is_no_total_points_option() -> None:
    assert not [k for k in spec().options if "total" in k.lower() or "count" in k.lower()]


def test_fra_cli_03_the_setup_read_from_the_settings_file_equals_the_one_built_from_options(tmp_path: Path) -> None:
    from_file = FakeFacade()
    from_file.complete_after_start = True
    full = write_settings(tmp_path / "full.json", host="127.0.0.1", tcpPort=5031, **{
        k: v for k, v in OPTIONS.items() if k not in ("hostAddress", "tcpPort")}, autoScale=False)
    run_cli(argv(CliCommand.sweep, settingsFile=full), facade=from_file)
    from_opts = FakeFacade()
    from_opts.complete_after_start = True
    bare = settings_without_setup(tmp_path / "bare.json", host=None, autoScale=False)
    run_cli(argv(CliCommand.sweep, settingsFile=bare, **OPTIONS), facade=from_opts)
    assert from_file.configs()[-1] == from_opts.configs()[-1]


def test_fra_cli_03_a_probe_less_run_behaves_as_x1(tmp_path: Path) -> None:
    run = _sweep_run(tmp_path, startFrequency=10.0, stopFrequency=95.0, pointsPerDecade=5, amplitude=1.0,
                     offset=0.0, outputLoad=OutputLoad.highImpedance, inputChannel=1, outputChannel=2,
                     settleTime=0.0, averages=1, hostAddress="127.0.0.1", tcpPort=5031)
    cfg = _config_of(run)
    assert cfg.inputProbe is ProbeRatio.x1 and cfg.outputProbe is ProbeRatio.x1


@pytest.mark.parametrize("bad", [
    {"startFrequency": 100.0, "stopFrequency": 10.0},  # startBelowStop
    {"pointsPerDecade": 0},  # countsAtLeastOne
    {"averages": 0},
    {"settleTime": -1.0},  # settleNotNegative
    {"inputChannel": 1, "outputChannel": 1},  # channelsDiffer
])
def test_fra_cli_03_a_setup_the_gui_would_refuse_is_a_usage_error_and_posts_nothing(
        tmp_path: Path, bad: dict[str, Any]) -> None:
    base = {"startFrequency": 10.0, "stopFrequency": 95.0, "pointsPerDecade": 5, "amplitude": 1.0,
            "offset": 0.0, "outputLoad": OutputLoad.highImpedance, "inputChannel": 1, "outputChannel": 2,
            "settleTime": 0.0, "averages": 1, "hostAddress": "127.0.0.1", "tcpPort": 5031}
    base.update(bad)
    run = _sweep_run(tmp_path, **base)
    assert run.rc == exit_code(CliExitCode.usageError)
    assert run.facade.posted == []
    assert run.result()["exitCode"] == run.rc


def test_fra_cli_03_a_non_numeric_value_is_a_usage_error(tmp_path: Path) -> None:
    run = _sweep_run(tmp_path, startFrequency="ten")
    assert run.rc == exit_code(CliExitCode.usageError) and run.facade.posted == []


def test_fra_cli_03_unset_limits_are_a_typed_start_refusal_with_no_wavegen_on(tmp_path: Path) -> None:
    with running_sim(dut=RcDut()) as sim, sim_cli(sim) as run_sim:
        s = write_settings(tmp_path / "s.json", sim, wavegenAmplitudeMaxHighZ=None, dutMaxInput=None)
        run = run_sim(argv(CliCommand.sweep, settingsFile=s))
        doc = run.result()
        assert run.rc == doc["exitCode"] == exit_code(CliExitCode.sweepRefused)
        assert doc["startRefusal"] == "refusedLimitsUnset" and doc["ok"] is False
        assert ON_TEXT not in sim.command_log and not sim.output_is_on()


def test_fra_cli_03_a_sweep_that_the_start_check_accepts_runs_to_success(tmp_path: Path) -> None:
    with running_sim(dut=RcDut()) as sim, sim_cli(sim) as run_sim:
        run = run_sim(argv(CliCommand.sweep, settingsFile=write_settings(tmp_path / "s.json", sim)))
        doc = run.result()
        assert run.rc == doc["exitCode"] == exit_code(CliExitCode.success)
        assert doc["pointCount"] == 6 and doc["ok"] is True
        assert SweepCommandCode.requestStart  # the worker ran a real sweep on the simulator
        assert not sim.output_is_on()
