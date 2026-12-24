"""T1b red-first checks: contract doc and shape clean-ups (B1r LATER items)."""
from __future__ import annotations

import dataclasses
import re
from pathlib import Path

import pytest

from fra import contracts as c
from fra.contracts import worker

SRC = Path(c.__file__).resolve().parent.parent


def test_worker_doc_names_the_error_event_as_a_link_event_of_kind_error():
    doc = worker.__doc__ or ""
    assert "LinkEventKind.error" in doc or "LinkEvent of kind error" in doc or "LinkEvent kind error" in doc
    assert "drain_status" in doc


def test_no_desk_revision_pin_in_contract_sources():
    pin = re.compile(r"dso-x2014a-fra@[0-9a-f]{7,}")
    for path in [*(SRC / "contracts").glob("*.py"), SRC / "settings.py"]:
        assert not pin.search(path.read_text(encoding="utf-8")), path.name


def test_enums_first_line_has_no_revision():
    first = (SRC / "contracts" / "enums.py").read_text(encoding="utf-8").splitlines()[0]
    assert "@" not in first


@pytest.mark.parametrize("alias", ["start", "stop", "points", "settle", "ch1", "ch2"])
def test_sweepconfig_has_no_short_aliases(alias):
    with pytest.raises(TypeError):
        c.SweepConfig(**{alias: 1})


def test_sweepconfig_fields_are_the_desk_names_only():
    names = {f.name for f in dataclasses.fields(c.SweepConfig)}
    assert not names & {"start", "stop", "points", "settle", "ch1", "ch2"}


def test_instrument_limits_has_no_wavegen_amplitude_max_alias():
    assert not hasattr(c.InstrumentLimits(), "wavegenAmplitudeMax")
    assert hasattr(c.InstrumentLimits(), "waveGenAmplitudeMax")
