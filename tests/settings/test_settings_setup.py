"""T1 fix round (desk d6f6a7f, FRA-SWP-20): sweep setup and per-channel probe ratio are settings."""
import ast
import dataclasses
import json
import pathlib

import pytest

from fra import settings as s
from fra.contracts import OutputLoad, ProbeRatio, SweepConfig

SETUP = ["startFrequency", "stopFrequency", "pointsPerDecade", "amplitude", "offset", "outputLoad",
         "inputChannel", "outputChannel", "inputProbe", "outputProbe", "settleTime", "averages",
         "autoScale"]


def test_settings_hold_every_sweep_setup_name():
    names = {f.name for f in dataclasses.fields(s.Settings)}
    assert set(SETUP) <= names
    assert set(SETUP) <= {f.name for f in dataclasses.fields(SweepConfig)}


def test_fresh_settings_setup_unset_except_probes_x1_and_tcp_port_5025():
    st = s.Settings()
    assert st.tcpPort == 5025
    for n in SETUP:  # FRA-SWP-20: every value unset until given, except the probe ratios (x1)
        if n in ("inputProbe", "outputProbe"):
            assert getattr(st, n) is ProbeRatio.x1, n
        else:
            assert getattr(st, n) is None, n


def test_loaded_settings_without_probe_values_hold_x1(tmp_path):
    p = tmp_path / "settings.json"
    p.write_text(json.dumps({"host": "localhost"}), encoding="utf-8")
    back = s.load(p)
    assert back.inputProbe is ProbeRatio.x1 and back.outputProbe is ProbeRatio.x1


def test_setup_round_trip_with_per_channel_probe_pair(tmp_path):
    st = s.Settings(startFrequency=10.0, stopFrequency=1e5, pointsPerDecade=5, amplitude=0.5, offset=0.0,
                    outputLoad=OutputLoad.highImpedance, inputChannel=1, outputChannel=2,
                    inputProbe=ProbeRatio.x1, outputProbe=ProbeRatio.x10, settleTime=0.01,
                    averages=4, autoScale=True)
    p = tmp_path / "settings.json"
    s.save(st, p)
    back = s.load(p)
    assert back == st and back.inputProbe is ProbeRatio.x1 and back.outputProbe is ProbeRatio.x10
    json.loads(p.read_text(encoding="utf-8"))  # plain JSON


def test_probe_pair_is_independent_per_channel(tmp_path):
    st = s.Settings(inputProbe=ProbeRatio.x10)
    p = tmp_path / "settings.json"
    s.save(st, p)
    back = s.load(p)
    assert back.inputProbe is ProbeRatio.x10 and back.outputProbe is ProbeRatio.x1


def test_to_sweep_config_fills_setup_and_limits_for_the_output_load():
    st = s.Settings(startFrequency=10.0, stopFrequency=1000.0, pointsPerDecade=3,
                    outputLoad=OutputLoad.highImpedance,
                    inputChannel=1, outputChannel=2, outputProbe=ProbeRatio.x10,
                    wavegenAmplitudeMax=2.5, wavegenAmplitudeMaxHighZ=5.0)
    cfg = st.to_sweep_config()
    assert isinstance(cfg, SweepConfig)
    assert (cfg.startFrequency, cfg.stopFrequency, cfg.pointsPerDecade) == (10.0, 1000.0, 3)
    assert cfg.outputLoad is OutputLoad.highImpedance
    assert cfg.limits.waveGenAmplitudeMax == 5.0  # limits from to_limits(outputLoad)
    assert cfg.outputProbe is ProbeRatio.x10
    assert cfg.inputProbe is ProbeRatio.x1  # default x1 (FRA-SWP-20, FRA-ACQ-11)


def test_to_sweep_config_from_fresh_settings_is_all_unset():
    cfg = s.Settings().to_sweep_config()
    assert cfg.startFrequency is None and cfg.limits.waveGenAmplitudeMax is None


def test_to_sweep_config_refuses_a_bad_setup():
    with pytest.raises(ValueError):
        s.Settings(startFrequency=100.0, stopFrequency=10.0).to_sweep_config()


@pytest.mark.parametrize("bad", [{"tcpPort": -1}, {"tcpPort": 0}, {"tcpPort": 70000}, {"retryLimit": -1},
                                 {"minCycles": 0}, {"minPointsPerCycle": 0}])
def test_load_refuses_out_of_range_values(tmp_path, bad):
    p = tmp_path / "settings.json"
    p.write_text(json.dumps(bad), encoding="utf-8")
    with pytest.raises(ValueError):
        s.load(p)


def test_load_refuses_unknown_probe_ratio(tmp_path):
    p = tmp_path / "settings.json"
    p.write_text(json.dumps({"inputProbe": "x100"}), encoding="utf-8")
    with pytest.raises(ValueError):
        s.load(p)


# --- toolkit-free: static import check that fails when a toolkit is imported ------------------------------

TOOLKITS = ("PySide6", "PyQt5", "PyQt6", "pyqtgraph", "tkinter")


def toolkit_imports(source: str) -> set[str]:
    found = set()
    for node in ast.walk(ast.parse(source)):
        mods = ([a.name for a in node.names] if isinstance(node, ast.Import)
                else [node.module or ""] if isinstance(node, ast.ImportFrom) else [])
        found |= {m.split(".")[0] for m in mods if m.split(".")[0] in TOOLKITS}
    return found


def test_toolkit_check_bites_on_a_planted_import():
    assert toolkit_imports("import json\nfrom PySide6 import QtCore") == {"PySide6"}


def test_settings_source_imports_no_toolkit():
    src = pathlib.Path(s.__file__).read_text(encoding="utf-8")
    assert toolkit_imports(src) == set()
