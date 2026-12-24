"""FRA-LINK-02 PcRawSocket, FRA-LINK-03 ConnectToHost, FRA-LINK-04 ConnectTimeout.

Verify defs: an identification query is answered over the raw TCP socket and the stub sees plain
SCPI text (02); the connection opens at the host address and TCP port given (03); the failed
event arrives within the connect timeout (04). Host side only, loopback only. The module and
class names the performer implements are in tests/link/helpers.py.
"""
from __future__ import annotations

import re
import socket
import time
from pathlib import Path

import pytest

from fra.contracts import (
    CloseRequest,
    LinkControl,
    LinkEventKind,
    LinkService,
    OpenRequest,
    OpenResult,
    ScpiCommand,
)
from fra.contracts.scpi_table import SCPI_TABLE
from fra.sim import running_sim
from tests.link.helpers import (
    CONNECT_TIMEOUT,
    REFUSED_CONNECT_TIMEOUT,
    RecordingSink,
    closed_port,
    make_link,
    open_to,
    script_server,
)

IDENTIFY = SCPI_TABLE["identify"].command()


def _echo_idn(conn: socket.socket, line: bytes) -> None:
    conn.sendall(b"MAKER,MODEL,0,1.0\r\n")


def test_fra_link_02_implements_the_link_protocols() -> None:
    link = make_link(RecordingSink())
    assert isinstance(link, LinkControl)
    assert isinstance(link, LinkService)


def test_fra_link_02_identification_query_over_a_raw_socket_sends_plain_scpi_text() -> None:
    sink = RecordingSink()
    link = make_link(sink, check_errors=False)
    with script_server(_echo_idn) as srv:
        assert open_to(link, "127.0.0.1", srv.port).result is OpenResult.opened
        reply = link.exchange(ScpiCommand(text=IDENTIFY, expectsReply=True))
        link.close(CloseRequest(orderly=True))
    clear = SCPI_TABLE["clearStatus"].command().encode("ascii") + b"\n"  # FRA-LINK-03: *CLS right after open
    assert srv.received == [clear, IDENTIFY.encode("ascii") + b"\n"]  # plain text, one LF, no framing
    assert reply.ok and reply.data is None
    assert reply.text == "MAKER,MODEL,0,1.0"  # CR LF terminator stripped


def test_fra_link_02_identification_answered_by_the_simulator() -> None:
    sink = RecordingSink()
    link = make_link(sink)
    with running_sim() as sim:
        assert open_to(link, sim.host, sim.port).result is OpenResult.opened
        reply = link.exchange(ScpiCommand(text=IDENTIFY, expectsReply=True))
        assert reply.ok and reply.text and "DSO-X" in reply.text
        link.close(CloseRequest(orderly=True))


def test_fra_link_02_link_code_has_no_port_or_command_literal() -> None:
    root = Path(__file__).resolve().parents[2] / "src" / "fra" / "link"
    files = sorted(root.rglob("*.py"))
    assert files, "src/fra/link/ has no module yet"
    text = "\n".join(f.read_text(encoding="utf-8") for f in files)
    assert not re.search(r"\b5025\b", text), "the port comes from the open request / settings"
    # a command string is SCPI text: a leading ':' or '*' keyword inside a string literal
    assert not re.search(r"""["'][:*][A-Za-z]""", text), "command text must come from SCPI_TABLE"


def test_fra_link_03_opens_at_the_host_and_port_given() -> None:
    sink = RecordingSink()
    link = make_link(sink)
    with running_sim() as sim:
        reply = open_to(link, sim.host, sim.port)
        assert reply.result is OpenResult.opened
        assert link.is_open
        assert sink.kinds == [LinkEventKind.connected]
        # FRA-LINK-03 (desk cadc342): open sends *CLS, and nothing else (the worker reads *IDN?)
        opc = SCPI_TABLE["operationComplete"].command()
        assert link.exchange(ScpiCommand(text=opc, expectsReply=True)).ok
        assert sim.command_log == [SCPI_TABLE["clearStatus"].command(), opc]
        link.close(CloseRequest(orderly=True))
        assert not link.is_open


def test_fra_link_03_open_connects_to_the_requested_address(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[tuple[object, object]] = []

    def fake(address: tuple[str, int], timeout: object = None, *a: object, **k: object) -> socket.socket:
        seen.append((address, timeout))
        raise ConnectionRefusedError("stub")

    monkeypatch.setattr(socket, "create_connection", fake)
    link = make_link(RecordingSink())
    link.open(OpenRequest(hostAddress="localhost", tcpPort=4242, timeout=1.5))
    assert seen == [(("localhost", 4242), 1.5)]


def test_fra_link_03_closed_port_is_refused_by_host() -> None:
    sink = RecordingSink()
    link = make_link(sink)
    reply = open_to(link, "127.0.0.1", closed_port(), REFUSED_CONNECT_TIMEOUT)
    assert reply.result is OpenResult.refusedByHost
    assert sink.kinds == [LinkEventKind.failed]
    assert sink.events[0].detail
    assert not link.is_open


@pytest.mark.parametrize("host,port", [("", 5000), ("not a host name", 5000), ("127.0.0.1", None)])
def test_fra_link_03_invalid_address(host: str, port: int | None) -> None:
    sink = RecordingSink()
    link = make_link(sink)
    reply = link.open(OpenRequest(hostAddress=host, tcpPort=port, timeout=CONNECT_TIMEOUT))
    assert reply.result is OpenResult.invalidAddress
    assert sink.kinds == [LinkEventKind.failed]


def test_fra_link_03_can_open_again_after_a_failed_open() -> None:
    sink = RecordingSink()
    link = make_link(sink)
    with running_sim() as sim:
        refused = open_to(link, "127.0.0.1", closed_port(), REFUSED_CONNECT_TIMEOUT)
        assert refused.result is OpenResult.refusedByHost
        assert open_to(link, sim.host, sim.port).result is OpenResult.opened
        assert sink.kinds == [LinkEventKind.failed, LinkEventKind.connected]


def test_fra_link_04_no_connection_in_time_reports_failed_within_the_connect_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A black hole is simulated at the connect call (loopback has no unreachable address): the
    stub honours the timeout it is given, as the OS does, then raises."""

    def blackhole(
        address: tuple[str, int], timeout: float | None = None, *a: object, **k: object
    ) -> socket.socket:
        assert timeout is not None and timeout > 0, "the connect timeout must reach the socket"
        time.sleep(min(timeout, 0.2))
        raise TimeoutError("timed out")

    monkeypatch.setattr(socket, "create_connection", blackhole)
    sink = RecordingSink()
    link = make_link(sink)
    t0 = time.monotonic()
    reply = link.open(OpenRequest(hostAddress="127.0.0.1", tcpPort=9, timeout=0.3))
    assert time.monotonic() - t0 < 0.3 + 0.5
    assert reply.result is OpenResult.timedOut
    assert sink.kinds == [LinkEventKind.failed]  # ConnectFailed; the timedOut link event is for commands
    assert sink.events[0].detail
    assert not link.is_open
