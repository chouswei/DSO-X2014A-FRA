"""SCOPEFIX-3 red-first: the bench strings equal the project table entries (FRA-ACQ-12, FRA-CHK-11).

Needs SCOPEFIX-1 (table ids ``acquireTypeSet`` and ``waveformUnsignedSet``). Public names the bench
performer adds to src/fra_bench/through_check.py (the bench never imports ``fra``; this test may):
  CMD_ACQUIRE_TYPE = ":ACQuire:TYPE NORMal"      CMD_WAVEFORM_UNSIGNED = ":WAVeform:UNSigned ON"
"""
from __future__ import annotations

import pytest

from fra.contracts.scpi_table import SCPI_TABLE
from fra_bench import through_check as tc
from tests.bench import fake_scope


@pytest.mark.parametrize(
    ("cid", "name"),
    [("acquireTypeSet", "CMD_ACQUIRE_TYPE"), ("waveformUnsignedSet", "CMD_WAVEFORM_UNSIGNED")],
)
def test_bench_strings_for_acquire_type_and_unsigned_equal_the_table_entries(cid, name):
    assert getattr(tc, name) == SCPI_TABLE[cid].render()


@pytest.mark.parametrize("cid", ["acquireTypeSet", "waveformUnsignedSet"])
def test_the_bench_fake_and_the_project_table_agree_on_the_acquire_commands(cid):
    assert fake_scope._ACQUIRE[cid] == SCPI_TABLE[cid].template
