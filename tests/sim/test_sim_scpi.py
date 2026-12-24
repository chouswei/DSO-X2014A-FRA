"""SCOPEFIX-2 red-first: the simulator follows the real scope (desk cadc342).

Module: src/fra/sim/instrument.py, class ``SimInstrument``. Public API the performer adds:
  * constructor keyword ``idn_vendor`` (default ``"AGILENT TECHNOLOGIES"``), first field of ``*IDN?``;
  * handlers for the table ids ``acquireTypeSet`` and ``waveformUnsignedSet`` (SCOPEFIX-1 adds the
    entries): accepted with no error and logged under their table ids;
  * ``:WAVeform:POINts`` is validated in the normal points mode (the default): 100, 250, 500, 1000
    only (constraint normalPoints, DsoX2014AScope.sysml); anything else queues an error and leaves
    the setting unchanged;
  * ``:ACQuire:SRATe?`` is the ADC rate (sampleRatePerChannel 1e9 Sa/s with both channels
    digitized, capped by ``sample_rate_max``), not the record rate; the record spacing (preamble
    xincrement) still follows points and timebase.
Provisional (open decision od08, od10): the vendor string; whether the app takes fs from
xincrement or SRATe? (the sim models both truthfully).
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tests.sim.helpers import cmd, decode_block, error_queue, make_sim, stimulate


def _preamble_points(sim) -> int:  # type: ignore[no-untyped-def]
    sim.write(cmd("waveformSource", channel=1))
    return int(sim.query(cmd("waveformPreamble")).split(",")[2])


@pytest.mark.parametrize("n", [100, 250, 500, 1000])
def test_normal_points_mode_accepts_only_100_250_500_1000(n: int) -> None:
    sim = make_sim()
    sim.write(cmd("waveformPoints", count=n))
    sim.write(cmd("digitize", ch_a=1, ch_b=2))
    assert error_queue(sim) == []
    assert _preamble_points(sim) == n


@pytest.mark.parametrize("bad", [600, 2000, 800, 1])
def test_normal_points_mode_refuses_other_counts_and_keeps_the_setting(bad: int) -> None:
    sim = make_sim()
    sim.write(cmd("waveformPoints", count=500))
    sim.write(cmd("waveformPoints", count=bad))
    assert len(error_queue(sim)) == 1  # an error is queued
    sim.write(cmd("digitize", ch_a=1, ch_b=2))
    assert _preamble_points(sim) == 500  # unchanged


@pytest.mark.parametrize(
    ("points", "timebase"), [(1000, 1e-3), (500, 1e-6), (100, 1e-2), (250, 5e-5)]
)
def test_sample_rate_query_is_the_adc_rate_not_the_record_rate(points: int, timebase: float) -> None:
    sim = make_sim()
    sim.write(cmd("timebaseScaleSet", scale=timebase))
    sim.write(cmd("waveformPoints", count=points))
    sim.write(cmd("digitize", ch_a=1, ch_b=2))
    assert float(sim.query(cmd("sampleRateQuery"))) == pytest.approx(1e9)
    sim.write(cmd("waveformSource", channel=1))
    xinc = float(sim.query(cmd("waveformPreamble")).split(",")[4])
    assert xinc == pytest.approx(10.0 * timebase / points)  # the record spacing still follows them


def test_sample_rate_query_is_capped_by_the_sim_maximum() -> None:
    sim = make_sim(sample_rate_max=1e5)
    sim.write(cmd("digitize", ch_a=1, ch_b=2))
    assert float(sim.query(cmd("sampleRateQuery"))) == pytest.approx(1e5)


def test_idn_reply_has_four_fields_and_a_settable_vendor() -> None:
    fields = make_sim().query(cmd("identify")).split(",")
    assert len(fields) == 4
    assert fields[0] == "AGILENT TECHNOLOGIES"
    assert "DSO-X 2014A" in fields[1]
    other = make_sim(idn_vendor="KEYSIGHT TECHNOLOGIES").query(cmd("identify")).split(",")
    assert other[0] == "KEYSIGHT TECHNOLOGIES" and len(other) == 4


def test_idn_vendor_is_matched_by_no_code_outside_the_sim() -> None:
    """od08: code elsewhere never matches the vendor string."""
    root = Path(__file__).resolve().parents[2] / "src"
    for f in root.rglob("*.py"):
        if "sim" in f.relative_to(root).parts:
            continue
        assert "AGILENT" not in f.read_text(encoding="utf-8").upper(), f


def test_acquire_type_and_unsigned_commands_are_accepted_and_logged() -> None:
    """FRA-ACQ-12 (the table entries come from SCOPEFIX-1: acquireTypeSet, waveformUnsignedSet)."""
    sim = make_sim()
    sim.write(cmd("acquireTypeSet"))
    sim.write(cmd("waveformUnsignedSet"))
    assert error_queue(sim) == []
    assert sim.command_ids == ["acquireTypeSet", "waveformUnsignedSet", "errorQuery"]
    assert sim.command_log[:2] == [":ACQuire:TYPE NORMal", ":WAVeform:UNSigned ON"]
    stimulate(sim, 1000.0, vpp=1.0, scale=0.3)
    sim.write(cmd("waveformSource", channel=1))
    data = decode_block(sim.query_block(cmd("waveformData")))
    assert 0 not in data  # the default setup is unsigned: no hole, codes 1..255
