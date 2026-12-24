"""FRA-LINK-09 ScpiReplyTextOrBlock.

Verify def: simulated instrument answering one text query and one waveform block. Pass: the text
reply has text and no data; the block reply has the bytes in data, without the block header and
the terminator, and no text; a header-only, short or oversized block gives the typed error; a
block split over several TCP segments decodes the same. Which reading is used follows the SCPI
table entry of the command (waveformData is block), not the reply bytes.
"""
from __future__ import annotations

import socket
import time

import pytest

from fra.contracts import CloseRequest, LinkEventKind, ScpiCommand
from fra.contracts.scpi_table import SCPI_TABLE
from fra.sim import running_sim
from tests.link.helpers import (
    COMMAND_TIMEOUT,
    RecordingSink,
    link_errors,
    make_link,
    open_to,
    script_server,
    sleepy_send,
)
from tests.sim.helpers import decode_block

IDENTIFY = SCPI_TABLE["identify"].command()
DATA = SCPI_TABLE["waveformData"].command()
OPC = SCPI_TABLE["operationComplete"].command()


def _block_query(**kw: bool) -> ScpiCommand:
    return ScpiCommand(text=DATA, expectsReply=True, **kw)


def _fixed(raw: bytes):  # type: ignore[no-untyped-def]
    def handler(conn: socket.socket, line: bytes) -> None:
        if line.strip() == OPC.encode():
            conn.sendall(b"1\n")
        else:
            conn.sendall(raw)

    return handler


def test_fra_link_09_text_query_gives_text_and_no_data() -> None:
    link = make_link(RecordingSink())
    with running_sim() as sim:
        open_to(link, sim.host, sim.port)
        for cmd in (IDENTIFY, OPC):
            reply = link.exchange(ScpiCommand(text=cmd, expectsReply=True))
            assert reply.text and reply.data is None and reply.ok


def test_fra_link_09_waveform_query_gives_the_block_payload_as_data_and_no_text() -> None:
    sink = RecordingSink()
    link = make_link(sink)
    with running_sim() as sim:
        open_to(link, sim.host, sim.port)
        link.exchange(ScpiCommand(text=SCPI_TABLE["digitize"].command(ch_a=1, ch_b=2), expectsReply=False))
        link.exchange(ScpiCommand(text=SCPI_TABLE["waveformSource"].command(channel=2), expectsReply=False))
        reply = link.exchange(_block_query())
        sim.write(SCPI_TABLE["waveformSource"].command(channel=2))
        expected = decode_block(sim.query_block(DATA))  # the sim's own samples of channel 2
        assert reply.ok and reply.text is None
        assert reply.data == expected and len(expected) == 1000
        assert link.exchange(ScpiCommand(text=OPC, expectsReply=True)).text == "1"  # stream in step
        link.close(CloseRequest(orderly=True))


def test_fra_link_09_empty_block_is_data_not_text() -> None:
    link = make_link(RecordingSink())
    with script_server(_fixed(b"#10\n")) as srv:
        open_to(link, "127.0.0.1", srv.port)
        reply = link.exchange(_block_query())
        assert reply.data == b"" and reply.text is None


def test_fra_link_09_payload_may_contain_newlines_and_hash_bytes() -> None:
    payload = bytes([10, 35, 10, 0, 255, 13, 10]) * 5
    raw = b"#2" + str(len(payload)).encode() + payload + b"\n"
    link = make_link(RecordingSink())
    with script_server(_fixed(raw)) as srv:
        open_to(link, "127.0.0.1", srv.port)
        assert link.exchange(_block_query()).data == payload
        assert link.exchange(ScpiCommand(text=OPC, expectsReply=True)).text == "1"


def test_fra_link_09_block_split_over_several_tcp_segments_decodes_the_same() -> None:
    payload = bytes(range(256)) * 4
    raw = b"#4" + str(len(payload)).encode() + payload + b"\n"

    def handler(conn: socket.socket, line: bytes) -> None:
        sleepy_send(conn, [raw[:1], raw[1:3], raw[3:6], raw[6:300], raw[300:700], raw[700:]], gap=0.02)

    link = make_link(RecordingSink(), command_timeout=1.0)
    with script_server(handler) as srv:
        open_to(link, "127.0.0.1", srv.port)
        reply = link.exchange(_block_query())
        assert reply.data == payload and reply.text is None


@pytest.mark.parametrize(
    "raw",
    [b"#14", b"#210" + b"abcde", b"#3100", b"#2"],
    ids=["header-only", "short-payload", "header-only-3-digits", "cut-in-header"],
)
def test_fra_link_09_header_only_or_short_block_is_a_typed_error(raw: bytes) -> None:
    errors = link_errors()
    sink = RecordingSink()
    link = make_link(sink)

    def handler(conn: socket.socket, line: bytes) -> None:
        conn.sendall(raw)
        conn.shutdown(socket.SHUT_WR)  # the peer ends the stream before the declared length

    with script_server(handler) as srv:
        open_to(link, "127.0.0.1", srv.port)
        sink.events.clear()
        with pytest.raises(errors.ShortBlockError):
            link.exchange(_block_query())
        assert isinstance(errors.ShortBlockError("x"), errors.LinkError)
        assert LinkEventKind.lost in sink.kinds
        assert not link.is_open


@pytest.mark.parametrize(
    "raw",
    [b"hello\n", b"#abc\n", b"#0abcd\n", b"#3a1b\n", b"#x5\n"],
    ids=["no-hash", "non-digit-count", "indefinite-length", "non-digit-length", "non-digit-n"],
)
def test_fra_link_09_malformed_header_is_a_typed_error_and_an_error_event(raw: bytes) -> None:
    errors = link_errors()
    sink = RecordingSink()
    link = make_link(sink)
    with script_server(_fixed(raw)) as srv:
        open_to(link, "127.0.0.1", srv.port)
        sink.events.clear()
        with pytest.raises(errors.MalformedBlockError):
            link.exchange(_block_query())
        assert sink.kinds == [LinkEventKind.error]
        assert sink.events[0].detail


def test_fra_link_09_oversized_block_is_a_typed_error_and_the_stray_bytes_are_dropped() -> None:
    """Declared 5 bytes, 8 arrive: the byte after the payload is not the terminator."""
    errors = link_errors()
    sink = RecordingSink()
    link = make_link(sink)

    def handler(conn: socket.socket, line: bytes) -> None:
        if line.strip() == OPC.encode():
            conn.sendall(b"1\n")
        else:
            conn.sendall(b"#15ABCDEFGH\n")

    with script_server(handler) as srv:
        open_to(link, "127.0.0.1", srv.port)
        with pytest.raises(errors.MalformedBlockError):
            link.exchange(_block_query())
        time.sleep(0.1)
        reply = link.exchange(ScpiCommand(text=OPC, expectsReply=True))
        assert reply.ok and reply.text == "1"  # not "GH" or "FGH"


def test_fra_link_09_block_that_stalls_mid_payload_times_out_with_a_typed_error() -> None:
    errors = link_errors()
    sink = RecordingSink()
    link = make_link(sink)

    def handler(conn: socket.socket, line: bytes) -> None:
        conn.sendall(b"#3100" + b"x" * 50)  # then silence

    with script_server(handler) as srv:
        open_to(link, "127.0.0.1", srv.port)
        sink.events.clear()
        t0 = time.monotonic()
        with pytest.raises(errors.BlockTimeoutError):
            link.exchange(_block_query())
        assert time.monotonic() - t0 < COMMAND_TIMEOUT + 1.5
        assert sink.kinds == [LinkEventKind.timedOut]


def test_fra_link_09_mid_payload_timeout_of_the_safe_off_command_raises_no_event() -> None:
    errors = link_errors()
    sink = RecordingSink()
    link = make_link(sink)

    def handler(conn: socket.socket, line: bytes) -> None:
        conn.sendall(b"#3100" + b"x" * 50)

    with script_server(handler) as srv:
        open_to(link, "127.0.0.1", srv.port)
        sink.events.clear()
        with pytest.raises(errors.BlockTimeoutError):
            link.exchange(_block_query(suppressTimeoutEvent=True))
        assert sink.events == []


def test_fra_link_09_the_reading_follows_the_table_entry_not_the_reply_bytes() -> None:
    """A text query whose reply happens to start with '#' stays text."""
    link = make_link(RecordingSink())
    with script_server(_fixed(b"#14abcd\n")) as srv:
        open_to(link, "127.0.0.1", srv.port)
        reply = link.exchange(ScpiCommand(text=IDENTIFY, expectsReply=True))
        assert reply.text == "#14abcd" and reply.data is None
