"""FRA-LINK-05 LinkErrorReport, FRA-LINK-06 CommandTimeout, FRA-LINK-07 LinkEventReport.

Verify defs: each SCPI or link error reaches the caller (05); a stub that accepts a command and
never replies raises timedOut except for the safe-off command (06); open, refuse, error and drop
give exactly one event of the matching kind each (07). Instrument behaviour comes from fra.sim
fault injection; timeouts are short.
"""
from __future__ import annotations

import time

from fra.contracts import CloseRequest, LinkEventKind, OpenRequest, OpenResult, ScpiCommand
from fra.contracts.scpi_table import SCPI_TABLE
from fra.sim import running_sim
from tests.link.helpers import (
    COMMAND_TIMEOUT,
    REFUSED_CONNECT_TIMEOUT,
    RecordingSink,
    closed_port,
    make_link,
    open_to,
)

OPC = SCPI_TABLE["operationComplete"].command()
IDENTIFY = SCPI_TABLE["identify"].command()
FREQ_SET = SCPI_TABLE["wgenFrequencySet"].command(frequency=1000)
OUT_QUERY = SCPI_TABLE["wgenOutputQuery"].command()


def _q(text: str, **kw: bool) -> ScpiCommand:
    return ScpiCommand(text=text, expectsReply=True, **kw)


def test_fra_link_05_scpi_error_reaches_the_caller_as_an_error_event_with_detail() -> None:
    sink = RecordingSink()
    link = make_link(sink, check_errors=True)
    with running_sim() as sim:
        sim.inject_error("wgenFrequencySet", code=-222, message="Data out of range")
        open_to(link, sim.host, sim.port)
        sink.events.clear()
        reply = link.exchange(ScpiCommand(text=FREQ_SET, expectsReply=False))
        assert not reply.ok
        assert sink.kinds == [LinkEventKind.error]
        detail = sink.events[0].detail or ""
        assert "-222" in detail and "Data out of range" in detail
        assert link.is_open  # an SCPI error does not close the session
        assert link.exchange(_q(OPC)).ok  # and the queue is read empty: the next command is clean
        assert sink.kinds == [LinkEventKind.error]


def test_fra_link_05_error_on_a_query_keeps_the_reply_but_flags_it() -> None:
    sink = RecordingSink()
    link = make_link(sink, check_errors=True)
    with running_sim() as sim:
        sim.inject_error("wgenOutputQuery", code=-200, message="Execution error")
        open_to(link, sim.host, sim.port)
        sink.events.clear()
        reply = link.exchange(_q(OUT_QUERY))
        assert not reply.ok
        assert sink.kinds == [LinkEventKind.error]


def test_fra_link_05_clean_command_posts_no_event_and_reads_the_error_queue_from_the_table() -> None:
    sink = RecordingSink()
    link = make_link(sink, check_errors=True)
    with running_sim() as sim:
        open_to(link, sim.host, sim.port)
        sink.events.clear()
        reply = link.exchange(ScpiCommand(text=FREQ_SET, expectsReply=False))
        assert reply.ok and reply.text == ""
        assert sink.events == []
        ids = sim.command_ids  # every string is a table entry
        assert ids == ["clearStatus", "wgenFrequencySet", "errorQuery"]


def test_fra_link_05_error_queue_is_not_read_when_check_errors_is_off() -> None:
    sink = RecordingSink()
    link = make_link(sink, check_errors=False)
    with running_sim() as sim:
        sim.inject_error("wgenFrequencySet")
        open_to(link, sim.host, sim.port)
        sink.events.clear()
        assert link.exchange(ScpiCommand(text=FREQ_SET, expectsReply=False)).ok
        assert link.exchange(_q(OPC)).ok  # a round trip, so the sim has seen the set command
        assert sim.command_ids == ["clearStatus", "wgenFrequencySet", "operationComplete"]  # no errorQuery
        assert sink.events == []


def test_fra_link_05_the_error_queue_is_read_by_default() -> None:
    from fra.link import InstrumentLink

    sink = RecordingSink()
    link = InstrumentLink(sink, command_timeout=COMMAND_TIMEOUT)  # check_errors left at its default
    with running_sim() as sim:
        sim.inject_error("wgenFrequencySet")
        open_to(link, sim.host, sim.port)
        sink.events.clear()
        assert not link.exchange(ScpiCommand(text=FREQ_SET, expectsReply=False)).ok
        assert sink.kinds == [LinkEventKind.error]


def test_fra_link_05_exchange_with_no_open_link_is_reported() -> None:
    sink = RecordingSink()
    link = make_link(sink)
    reply = link.exchange(_q(IDENTIFY))
    assert not reply.ok
    assert sink.kinds == [LinkEventKind.error]
    assert sink.events[0].detail


def test_fra_link_06_no_reply_raises_timed_out_within_the_command_timeout() -> None:
    sink = RecordingSink()
    link = make_link(sink, check_errors=False)
    with running_sim() as sim:
        open_to(link, sim.host, sim.port)
        sink.events.clear()
        sim.inject_no_reply("identify")
        t0 = time.monotonic()
        reply = link.exchange(_q(IDENTIFY))
        elapsed = time.monotonic() - t0
        assert COMMAND_TIMEOUT * 0.9 <= elapsed < COMMAND_TIMEOUT + 1.0
        assert not reply.ok and reply.text == ""
        assert sink.kinds == [LinkEventKind.timedOut]
        assert link.is_open
        assert link.exchange(_q(OPC)).text == "1"  # the session stays usable
        assert sink.kinds == [LinkEventKind.timedOut]


def test_fra_link_06_suppress_timeout_event_for_the_safe_off_command() -> None:
    sink = RecordingSink()
    link = make_link(sink, check_errors=False)
    with running_sim() as sim:
        open_to(link, sim.host, sim.port)
        sink.events.clear()
        sim.inject_no_reply("wgenOutputQuery")
        reply = link.exchange(_q(OUT_QUERY, suppressTimeoutEvent=True))
        assert not reply.ok
        assert sink.events == []  # FRA-SAFE-07 reports it, not the link


def test_fra_link_06_a_slow_reply_inside_the_timeout_is_no_timeout() -> None:
    sink = RecordingSink()
    link = make_link(sink, check_errors=False)
    with running_sim() as sim:
        open_to(link, sim.host, sim.port)
        sink.events.clear()
        sim.inject_delay("operationComplete", 0.1)
        reply = link.exchange(_q(OPC))
        assert reply.ok and reply.text == "1"
        assert sink.events == []


def test_fra_link_06_a_late_reply_after_a_timeout_does_not_answer_the_next_command() -> None:
    sink = RecordingSink()
    link = make_link(sink, check_errors=False)
    with running_sim() as sim:
        open_to(link, sim.host, sim.port)
        sim.inject_delay("identify", COMMAND_TIMEOUT * 2)
        assert not link.exchange(_q(IDENTIFY)).ok
        time.sleep(COMMAND_TIMEOUT * 2)  # the stale identification line is now in the socket
        reply = link.exchange(_q(OPC))
        assert reply.ok and reply.text == "1"  # stray bytes were discarded, not read as this reply


def test_fra_link_07_open_refuse_error_drop_one_event_each() -> None:
    sink = RecordingSink()
    link = make_link(sink, check_errors=True)
    # refuse
    refused = open_to(link, "127.0.0.1", closed_port(), REFUSED_CONNECT_TIMEOUT)
    assert refused.result is OpenResult.refusedByHost
    assert sink.kinds == [LinkEventKind.failed]
    with running_sim() as sim:
        # open
        sink.events.clear()
        assert open_to(link, sim.host, sim.port).result is OpenResult.opened
        assert sink.kinds == [LinkEventKind.connected]
        # error
        sink.events.clear()
        sim.inject_error("wgenFrequencySet")
        link.exchange(ScpiCommand(text=FREQ_SET, expectsReply=False))
        assert sink.kinds == [LinkEventKind.error]
        # timedOut
        sink.events.clear()
        sim.inject_no_reply("identify")
        link.exchange(_q(IDENTIFY))
        assert sink.kinds == [LinkEventKind.timedOut]
        # drop
        sink.events.clear()
        sim.inject_drop_connection("identify")
        reply = link.exchange(_q(IDENTIFY))
        assert not reply.ok
        assert sink.kinds == [LinkEventKind.lost]
        assert not link.is_open


def test_fra_link_07_after_a_lost_link_a_new_open_works() -> None:
    sink = RecordingSink()
    link = make_link(sink, check_errors=False)
    with running_sim() as sim:
        open_to(link, sim.host, sim.port)
        sim.inject_drop_connection("identify")
        link.exchange(_q(IDENTIFY))
        assert not link.is_open
        sink.events.clear()
        assert open_to(link, sim.host, sim.port).result is OpenResult.opened
        assert link.exchange(_q(IDENTIFY)).ok
        assert sink.kinds == [LinkEventKind.connected]


def test_fra_link_07_close_is_quiet_and_idempotent() -> None:
    sink = RecordingSink()
    link = make_link(sink)
    link.close(CloseRequest(orderly=True))  # never opened
    with running_sim() as sim:
        open_to(link, sim.host, sim.port)
        sink.events.clear()
        link.close(CloseRequest(orderly=True))
        link.close(CloseRequest(orderly=False))
        assert sink.events == []
        assert not link.is_open


def test_fra_link_07_open_request_without_timeout_is_not_a_hang() -> None:
    """A refused connect with no timeout in the request still answers (the closed port is refused
    at once); the link must not wait forever on a missing value."""
    sink = RecordingSink()
    link = make_link(sink)
    t0 = time.monotonic()
    reply = link.open(OpenRequest(hostAddress="127.0.0.1", tcpPort=closed_port(), timeout=None))
    assert time.monotonic() - t0 < 5.0
    assert reply.result in (OpenResult.refusedByHost, OpenResult.invalidAddress)
