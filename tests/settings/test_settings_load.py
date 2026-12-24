"""settings file checks beyond the route checks (bad files, load pairs, skew)."""
import json

import pytest

from fra import settings as s
from fra.contracts import OutputLoad, SkewCorrection


def test_unknown_key_and_bad_type_refused(tmp_path):
    p = tmp_path / "settings.json"
    p.write_text(json.dumps({"hots": "x"}))
    with pytest.raises(ValueError):
        s.load(p)
    p.write_text(json.dumps({"tcpPort": "5025"}))
    with pytest.raises(ValueError):
        s.load(p)
    p.write_text(json.dumps({"skewTable": [{"frequency": 1.0}]}))
    with pytest.raises(ValueError):
        s.load(p)


def test_high_z_pair_and_skew_items():
    st = s.Settings(wavegenAmplitudeMax=2.5, wavegenAmplitudeMaxHighZ=5.0,
                    skewTable=[{"frequency": 1e3, "gainDb": 0.0, "phaseDeg": 0.1}])
    assert st.to_limits(OutputLoad.highImpedance).waveGenAmplitudeMax == 5.0
    assert st.to_limits(OutputLoad.fiftyOhm).waveGenAmplitudeMax == 2.5
    assert st.skew_corrections() == [SkewCorrection(frequency=1e3, gainDb=0.0, phaseDeg=0.1)]


def test_default_path_in_user_config_dir(monkeypatch, tmp_path):
    monkeypatch.setattr(s.sys, "platform", "linux")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert s.default_path() == tmp_path / "fra" / "settings.json"
