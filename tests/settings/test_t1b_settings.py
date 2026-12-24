"""T1b red-first checks: to_limits needs a load; load checks the setup rules."""
from __future__ import annotations

import inspect
import json

import pytest

from fra import settings as s
from fra.contracts import OutputLoad


def test_to_limits_load_is_a_required_argument():
    param = inspect.signature(s.Settings.to_limits).parameters["load"]
    assert param.default is inspect.Parameter.empty
    with pytest.raises(TypeError):
        s.Settings().to_limits()  # type: ignore[call-arg]


def test_to_limits_still_follows_the_load_when_given():
    st = s.Settings(wavegenAmplitudeMax=2.5, wavegenAmplitudeMaxHighZ=5.0)
    assert st.to_limits(OutputLoad.fiftyOhm).waveGenAmplitudeMax == 2.5
    assert st.to_limits(OutputLoad.highImpedance).waveGenAmplitudeMax == 5.0
    assert st.to_limits(None).waveGenAmplitudeMax is None


@pytest.mark.parametrize(
    ("data", "rule"),
    [
        (dict(startFrequency=1000.0, stopFrequency=10.0), "startBelowStop"),
        (dict(startFrequency=10.0, stopFrequency=10.0), "startBelowStop"),
        (dict(settleTime=-0.5), "settleNotNegative"),
        (dict(inputChannel=2, outputChannel=2), "channelsDiffer"),
    ],
)
def test_load_refuses_a_setup_rule_violation_and_names_the_rule(tmp_path, data, rule):
    p = tmp_path / "settings.json"
    p.write_text(json.dumps(data))
    with pytest.raises(ValueError, match=rule):
        s.load(p)


def test_load_accepts_a_valid_and_a_partial_setup(tmp_path):
    p = tmp_path / "settings.json"
    p.write_text(json.dumps(dict(startFrequency=10.0, stopFrequency=1000.0, inputChannel=1, outputChannel=2,
                                 settleTime=0.0)))
    assert s.load(p).stopFrequency == 1000.0
    p.write_text(json.dumps(dict(startFrequency=10.0, inputChannel=1)))
    assert s.load(p).startFrequency == 10.0
