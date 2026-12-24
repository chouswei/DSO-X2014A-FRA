"""SCOPEFIX-1 red-first: the two table entries for FRA-ACQ-12 (desk cadc342).

Requirement text (FraModel.sysml, FRA-ACQ-12): before acquiring, the acquisition sets the scope
acquire type to NORMal (:ACQuire:TYPE NORMal) and the waveform data to unsigned
(:WAVeform:UNSigned ON), and never uses the acquire types AVERage or HRESolution.

Module the performer edits: ``src/fra/contracts/scpi_table.py`` (additions only). New ids, fixed
here (they may not be renamed): ``acquireTypeSet`` and ``waveformUnsignedSet``. Both are
``ReplyKind.none``, take no parameters, and are ``sim_defined=True`` with ``source=None``
(provisional: D-SCPI is unanswered).
"""
from __future__ import annotations

import pytest

from fra.contracts.scpi_table import SCPI_TABLE, ReplyKind


def test_acquire_type_set_entry_renders_normal() -> None:
    e = SCPI_TABLE["acquireTypeSet"]
    assert e.render() == ":ACQuire:TYPE NORMal"
    assert e.reply_kind is ReplyKind.none
    assert e.params == ()
    assert e.sim_defined is True and e.source is None


def test_waveform_unsigned_on_entry_renders_on() -> None:
    e = SCPI_TABLE["waveformUnsignedSet"]
    assert e.render() == ":WAVeform:UNSigned ON"
    assert e.reply_kind is ReplyKind.none
    assert e.params == ()
    assert e.sim_defined is True and e.source is None


@pytest.mark.parametrize("cid", sorted(SCPI_TABLE))
def test_no_table_entry_names_average_or_hresolution(cid: str) -> None:
    text = f"{SCPI_TABLE[cid].template} {SCPI_TABLE[cid].id}".upper()
    assert "AVER" not in text and "HRES" not in text


def test_no_table_entry_names_average_or_hresolution_in_total() -> None:
    assert "acquireTypeSet" in SCPI_TABLE and "waveformUnsignedSet" in SCPI_TABLE
    blob = " ".join(e.template for e in SCPI_TABLE.values()).upper()
    assert "AVERAGE" not in blob and "HRESOLUTION" not in blob and "HRES" not in blob
