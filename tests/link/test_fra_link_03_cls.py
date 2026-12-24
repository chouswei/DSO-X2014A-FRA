"""SCOPEFIX-1 red-first: FRA-LINK-03, *CLS after a successful open (desk cadc342).

Requirement text (FraModel.sysml, FRA-LINK-03): "After a successful open, before the first
command, the link shall send *CLS to clear the status and the error queue. The read of the error
queue after the safe-off command is kept (FRA-CHK-09)."

Code the performer changes: ``InstrumentLink.open()`` in ``src/fra/link/session.py``. The text
comes from the table entry ``clearStatus`` (no string literal in link code). ``*IDN?`` stays the
caller's. No other module changes its public API.
"""
from __future__ import annotations

import socket

import pytest

from fra.contracts import CloseRequest, OpenRequest, ScpiCommand
from fra.contracts.scpi_table import SCPI_TABLE
from fra.sim import running_sim
from tests.link.helpers import RecordingSink, make_link, open_to

CLS = SCPI_TABLE["clearStatus"].command()
OPC = SCPI_TABLE["operationComplete"].command()
OFF = SCPI_TABLE["wgenOutputSet"].command(state="OFF")


def _opc(link: object) -> None:
    assert link.exchange(ScpiCommand(text=OPC, expectsReply=True)).text == "1"  # type: ignore[attr-defined]


def test_cls_is_the_first_command_after_open() -> None:
    link = make_link(RecordingSink())
    with running_sim() as sim:
        open_to(link, sim.host, sim.port)
        _opc(link)  # a round trip: the sim has now seen everything open sent
        assert sim.command_log == [CLS, OPC]
        assert sim.command_ids == ["clearStatus", "operationComplete"]
        link.close(CloseRequest(orderly=True))


def test_cls_is_sent_once_per_open_and_again_after_reopen() -> None:
    link = make_link(RecordingSink())
    with running_sim() as sim:
        open_to(link, sim.host, sim.port)
        _opc(link)
        link.close(CloseRequest(orderly=True))
        open_to(link, sim.host, sim.port)
        _opc(link)
        assert sim.command_log == [CLS, OPC, CLS, OPC]
        link.close(CloseRequest(orderly=True))


def test_failed_open_sends_no_cls(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*a: object, **k: object) -> socket.socket:
        raise ConnectionRefusedError("stub")

    link = make_link(RecordingSink())
    with running_sim() as sim:
        monkeypatch.setattr(socket, "create_connection", refuse)
        reply = link.open(OpenRequest(hostAddress=sim.host, tcpPort=sim.port, timeout=0.5))
        assert reply.result.name == "refusedByHost"
        monkeypatch.undo()
        link2 = make_link(RecordingSink())
        open_to(link2, sim.host, sim.port)  # a later good open is the first and only *CLS
        _opc(link2)
        assert sim.command_log == [CLS, OPC]
        link2.close(CloseRequest(orderly=True))


def test_error_queue_read_after_safe_off_is_kept() -> None:
    """Regression guard (FRA-CHK-09): the off-then-error-queue drain still runs after *CLS."""
    link = make_link(RecordingSink(), check_errors=True)
    with running_sim() as sim:
        open_to(link, sim.host, sim.port)
        assert link.exchange(ScpiCommand(text=OFF, expectsReply=False)).ok
        assert sim.command_ids[-2:] == ["wgenOutputSet", "errorQuery"]  # passes before and after the change
        link.close(CloseRequest(orderly=True))
