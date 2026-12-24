"""T3: the simulator reads the one SCPI table, keeps state, has an error queue and a command log."""
from __future__ import annotations

import dataclasses
import re

import pytest

from fra.contracts.scpi_table import SCPI_TABLE, ReplyKind
from tests.sim.helpers import cmd, decode_block, error_queue, make_sim, sample_values, sim_api

IDS = sorted(SCPI_TABLE)


def _prepared() -> object:
    sim = make_sim()
    sim.write(cmd("waveformSource", channel=1))
    sim.write(cmd("digitize", ch_a=1, ch_b=2))  # so the block query has a record
    return sim


@pytest.mark.parametrize("command_id", IDS)
def test_every_table_entry_is_handled_by_its_reply_kind(command_id: str) -> None:
    sim = _prepared()
    entry = SCPI_TABLE[command_id]
    text = entry.command(**sample_values(command_id))
    before = len(sim.command_ids)
    if entry.reply_kind is ReplyKind.none:
        sim.write(text)
        assert error_queue(sim) == [], "a table command must not queue an error"
    elif entry.reply_kind is ReplyKind.block:
        decode_block(sim.query_block(text))
    elif entry.reply_kind is ReplyKind.number:
        float(sim.query(text))
    else:
        reply = sim.query(text)
        assert reply != ""
        if command_id == "errorQuery":
            assert re.fullmatch(r'[+-]?\d+,".*"', reply)
    assert sim.command_ids[before] == command_id


def test_identify_has_four_fields_and_no_serial_number_pattern() -> None:
    reply = make_sim().query(cmd("identify"))
    parts = reply.split(",")
    assert len(parts) == 4
    assert "DSO-X 2014A" in parts[1]


def test_operation_complete_replies_one() -> None:
    assert make_sim().query(cmd("operationComplete")) == "1"


def test_long_short_and_any_case_spellings_are_accepted() -> None:
    sim = make_sim()
    for text in (":WGEN:FREQ 1234", ":wgen:frequency 1234", ":WGEN:FREQuency 1234"):
        sim.write(text)
        assert sim.wgen.frequency_hz == 1234.0
        sim.write(cmd("wgenFrequencySet", frequency=1))
    assert error_queue(sim) == []


def test_state_is_kept_between_commands() -> None:
    sim = make_sim()
    sim.write(cmd("wgenFunctionSine"))
    sim.write(cmd("wgenFrequencySet", frequency=2500.0))
    sim.write(cmd("wgenAmplitudeSet", amplitude=1.5))
    sim.write(cmd("wgenOffsetSet", offset=0.25))
    sim.write(cmd("wgenLoadSet", load="FIFTy"))
    st = sim.wgen
    assert (st.function, st.frequency_hz, st.amplitude_vpp, st.offset_v) == ("SIN", 2500.0, 1.5, 0.25)
    assert st.load.upper().startswith("FIFT")
    sim.write(cmd("timebaseScaleSet", scale=1e-3))
    sim.write(cmd("waveformPoints", count=400))
    sim.write(cmd("digitize", ch_a=1, ch_b=2))
    assert float(sim.query(cmd("sampleRateQuery"))) == pytest.approx(400 / 1e-2)


def test_reset_restores_defaults_but_keeps_the_command_log() -> None:
    sim = make_sim()
    sim.write(cmd("wgenFrequencySet", frequency=5000.0))
    sim.write(cmd("wgenOutputSet", state="ON"))
    assert sim.output_is_on()
    n = len(sim.command_log)
    sim.write(cmd("reset"))
    assert not sim.output_is_on()
    assert sim.wgen.frequency_hz != 5000.0
    assert len(sim.command_log) == n + 1


def test_error_queue_is_fifo_and_empty_reply_is_no_error() -> None:
    sim = make_sim()
    assert sim.query(cmd("errorQuery")) == '+0,"No error"'
    sim.write(":NOT:ACOMMAND")
    sim.write(cmd("wgenAmplitudeSet", amplitude="abc"))
    assert sim.query(cmd("errorQuery")) == '-113,"Undefined header"'
    assert sim.query(cmd("errorQuery")) == '-224,"Illegal parameter value"'
    assert sim.query(cmd("errorQuery")) == '+0,"No error"'


def test_unknown_query_has_no_reply_in_process() -> None:
    sim = make_sim()
    assert sim.query(":NOT:AQUERY?") == ""
    assert error_queue(sim) == ['-113,"Undefined header"']


def test_clear_status_empties_the_error_queue() -> None:
    sim = make_sim()
    sim.write(":NOT:ACOMMAND")
    sim.write(cmd("clearStatus"))
    assert error_queue(sim) == []


def test_block_before_any_record_is_empty_and_queues_an_error() -> None:
    sim = make_sim()
    assert decode_block(sim.query_block(cmd("waveformData"))) == b""
    assert error_queue(sim) == ['-230,"Data corrupt or stale"']


def test_command_log_keeps_every_command_in_order_stripped() -> None:
    sim = make_sim()
    sim.write("  " + cmd("wgenOutputSet", state="ON") + "  ")
    sim.query(cmd("operationComplete"))
    sim.write(":NOT:ACOMMAND")
    assert sim.command_log == [cmd("wgenOutputSet", state="ON"), "*OPC?", ":NOT:ACOMMAND"]
    assert sim.command_ids == ["wgenOutputSet", "operationComplete", None]


def test_the_sim_reads_the_table_not_a_copy_of_the_strings() -> None:
    entry = SCPI_TABLE["wgenFrequencySet"]
    table = dict(SCPI_TABLE)
    table["wgenFrequencySet"] = dataclasses.replace(entry, template=":SOURce:FREQuency {frequency}")
    sim = make_sim(table=table)
    sim.write(":SOURce:FREQuency 3210")
    assert sim.wgen.frequency_hz == 3210.0
    sim.write(entry.command(frequency=999))  # the old spelling is no longer a command
    assert sim.wgen.frequency_hz == 3210.0
    assert error_queue(sim) == ['-113,"Undefined header"']


def test_public_names_exist() -> None:
    api = sim_api()
    for name in ("SimInstrument", "running_sim", "RcDut", "ThroughDut", "LinearDut"):
        assert hasattr(api, name), name
