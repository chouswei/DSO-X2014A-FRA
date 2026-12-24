"""T1b red-first checks: the SCPI table follow-up (B1r LATER items, bench strings).

New ids (the performer may not rename them): sampleRateQuery, memoryDepthQuery, acquireRun,
acquireSingle, triggerEdgeLevelSet, reset, plus the five FRA-CHK-11 commands the bench fake
lists today (channelCouplingSet, channelOffsetSet, triggerModeSet, triggerEdgeSourceSet,
waveformPointsMode). Every new entry is sim_defined with source None.
"""
from __future__ import annotations

import pytest

from fra.contracts.scpi_table import SCPI_TABLE, ReplyKind
from fra_bench import through_check as tc
from tests.bench import fake_scope

NEW = {
    "sampleRateQuery": (":ACQuire:SRATe?", ReplyKind.number, ()),
    "memoryDepthQuery": (":ACQuire:POINts?", ReplyKind.number, ()),
    "acquireRun": (":RUN", ReplyKind.none, ()),
    "acquireSingle": (":SINGle", ReplyKind.none, ()),
    "triggerEdgeLevelSet": (":TRIGger:EDGE:LEVel {level}", ReplyKind.none, ("level",)),
    "reset": ("*RST", ReplyKind.none, ()),
    "channelCouplingSet": (":CHANnel{channel}:COUPling {mode}", ReplyKind.none, ("channel", "mode")),
    "channelOffsetSet": (":CHANnel{channel}:OFFSet {offset}", ReplyKind.none, ("channel", "offset")),
    "triggerModeSet": (":TRIGger:MODE {mode}", ReplyKind.none, ("mode",)),
    "triggerEdgeSourceSet": (":TRIGger:EDGE:SOURce {source}", ReplyKind.none, ("source",)),
    "waveformPointsMode": (":WAVeform:POINts:MODE {mode}", ReplyKind.none, ("mode",)),
}


@pytest.mark.parametrize("cid", sorted(NEW))
def test_new_entry_is_in_the_table_with_template_reply_and_params(cid):
    assert cid in SCPI_TABLE
    e = SCPI_TABLE[cid]
    template, reply, params = NEW[cid]
    assert (e.template, e.reply_kind, e.params) == (template, reply, params)
    assert e.sim_defined is True and e.source is None


@pytest.mark.parametrize(
    ("cid", "values", "sent"),
    [
        ("triggerModeSet", dict(mode="EDGE"), tc.CMD_TRIGGER_MODE),
        ("triggerEdgeSourceSet", dict(source="CHANnel1"), tc.CMD_TRIGGER_SOURCE),
        ("waveformPointsMode", dict(mode="NORMal"), tc.CMD_POINTS_MODE),
        ("channelCouplingSet", dict(channel=1, mode="DC"), ":CHANnel1:COUPling DC"),
        ("channelOffsetSet", dict(channel=2, offset=0.0), ":CHANnel2:OFFSet 0.0"),
    ],
)
def test_chk11_entries_render_the_exact_string_the_bench_tool_sends(cid, values, sent):
    assert SCPI_TABLE[cid].render(**values) == sent


def test_the_bench_fake_table_and_the_project_table_agree():
    """The five commands the bench fake kept outside the table are now in the table, same text."""
    assert fake_scope._EXTRA
    for cid, template in fake_scope._EXTRA.items():
        assert SCPI_TABLE[cid].template == template


def test_scpi_entry_command_helper_fills_the_template():
    e = SCPI_TABLE["wgenFrequencySet"]
    assert e.command(frequency=1000.0) == e.render(frequency=1000.0) == ":WGEN:FREQuency 1000.0"
    assert SCPI_TABLE["reset"].command() == "*RST"
    with pytest.raises(ValueError):
        e.command()
    with pytest.raises(ValueError):
        SCPI_TABLE["reset"].command(extra=1)
