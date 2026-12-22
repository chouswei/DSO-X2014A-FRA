"""T1 route checks: toolkit-free settings model."""
import dataclasses
import sys

from fra import settings as s


def test_fresh_settings_all_unset_except_tcp_port_and_probes():
    from fra.contracts import ProbeRatio
    st = s.Settings()
    assert st.tcpPort == 5025
    assert st.host is None
    assert st.inputProbe is ProbeRatio.x1 and st.outputProbe is ProbeRatio.x1  # FRA-SWP-20, FRA-ACQ-11
    for f in dataclasses.fields(st):
        if f.name not in ("tcpPort", "inputProbe", "outputProbe"):
            assert getattr(st, f.name) in (None, [], {}, ()), f.name


def test_json_round_trip_including_skew_table(tmp_path):
    st = s.Settings()
    st.host = "localhost"
    st.minCycles = 4
    st.skewTable = [{"frequency": 1000.0, "gainDb": 0.1, "phaseDeg": -0.5}]
    p = tmp_path / "settings.json"
    s.save(st, p)
    assert s.load(p) == st


def test_load_missing_file_gives_defaults(tmp_path):
    assert s.load(tmp_path / "absent.json") == s.Settings()


def test_limits_from_unset_settings_all_none():
    lim = s.Settings().to_limits()
    assert all(getattr(lim, f.name) is None for f in dataclasses.fields(lim))


def test_limits_carry_set_values():
    st = s.Settings()
    st.wavegenAmplitudeMax = 5.0
    assert s.Settings.to_limits(st).wavegenAmplitudeMax == 5.0


def test_settings_module_is_toolkit_free():
    import importlib
    importlib.reload(s)
    assert not any(m.startswith(("PySide6", "PyQt", "pyqtgraph")) for m in sys.modules)
