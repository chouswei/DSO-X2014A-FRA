"""FRA-LINK-08 LinkSingleOwner.

Verify def: a stub link that fails when called from a second thread; the stub never sees a call
from a second thread. Here the real link enforces it: the thread that opened the link is its one
owner; any other thread is rejected with LinkOwnerError before anything is sent. The link starts
no thread of its own and posts every event on the owner thread (the thread model the worker and
the ResultStore callbacks rely on: no lock, no reply matching on the single socket).
"""
from __future__ import annotations

import threading

import pytest

from fra.contracts import CloseRequest, LinkEventKind, OpenRequest, OpenResult, ScpiCommand
from fra.contracts.scpi_table import SCPI_TABLE
from fra.sim import running_sim
from tests.link.helpers import CONNECT_TIMEOUT, RecordingSink, link_errors, make_link, open_to

OPC = SCPI_TABLE["operationComplete"].command()


def _in_thread(fn):  # type: ignore[no-untyped-def]
    """Run fn in a new thread; return (result, exception)."""
    box: list[object] = [None, None]

    def run() -> None:
        try:
            box[0] = fn()
        except BaseException as exc:  # noqa: BLE001 - reported to the test
            box[1] = exc

    t = threading.Thread(target=run)
    t.start()
    t.join(5.0)
    assert not t.is_alive()
    return box[0], box[1]


def test_fra_link_08_a_second_thread_using_the_link_is_rejected() -> None:
    sink = RecordingSink()
    link = make_link(sink, check_errors=False)
    errors = link_errors()
    with running_sim() as sim:
        assert open_to(link, sim.host, sim.port).result is OpenResult.opened
        # a round trip first, so the *CLS of FRA-LINK-03 is already logged
        assert link.exchange(ScpiCommand(text=OPC, expectsReply=True)).text == "1"
        sink.events.clear()
        sent = len(sim.command_log)

        _, exc = _in_thread(lambda: link.exchange(ScpiCommand(text=OPC, expectsReply=True)))
        assert isinstance(exc, errors.LinkOwnerError)
        _, exc = _in_thread(lambda: link.close(CloseRequest(orderly=True)))
        assert isinstance(exc, errors.LinkOwnerError)
        _, exc = _in_thread(lambda: open_to(link, sim.host, sim.port))
        assert isinstance(exc, errors.LinkOwnerError)

        assert len(sim.command_log) == sent  # nothing reached the instrument
        assert sink.events == []  # and no event came from the foreign thread
        assert link.is_open
        assert link.exchange(ScpiCommand(text=OPC, expectsReply=True)).text == "1"  # owner unaffected


def test_fra_link_08_the_owner_is_the_thread_that_opened_the_link() -> None:
    sink = RecordingSink()
    link = make_link(sink, check_errors=False)
    errors = link_errors()
    with running_sim() as sim:
        worker_result: list[object] = []

        def worker() -> None:
            worker_result.append(open_to(link, sim.host, sim.port).result)
            worker_result.append(link.exchange(ScpiCommand(text=OPC, expectsReply=True)).text)

        t = threading.Thread(target=worker)
        t.start()
        t.join(5.0)
        assert worker_result == [OpenResult.opened, "1"]
        # the main thread is now the foreign one
        with pytest.raises(errors.LinkOwnerError):
            link.exchange(ScpiCommand(text=OPC, expectsReply=True))


def test_fra_link_08_close_releases_the_owner() -> None:
    sink = RecordingSink()
    link = make_link(sink, check_errors=False)
    with running_sim() as sim:
        open_to(link, sim.host, sim.port)
        link.close(CloseRequest(orderly=True))
        res, exc = _in_thread(lambda: open_to(link, sim.host, sim.port).result)
        assert exc is None and res is OpenResult.opened


def test_fra_link_08_events_are_posted_on_the_owner_thread_in_order() -> None:
    sink = RecordingSink()
    link = make_link(sink, check_errors=True)
    done = threading.Event()
    with running_sim() as sim:
        owner: list[int] = []

        def worker() -> None:
            owner.append(threading.get_ident())
            link.open(OpenRequest(hostAddress=sim.host, tcpPort=sim.port, timeout=CONNECT_TIMEOUT))
            sim.inject_error("wgenFrequencySet")
            set_freq = SCPI_TABLE["wgenFrequencySet"].command(frequency=10)
            link.exchange(ScpiCommand(text=set_freq, expectsReply=False))
            sim.inject_drop_connection("identify")
            link.exchange(ScpiCommand(text=SCPI_TABLE["identify"].command(), expectsReply=True))
            done.set()

        t = threading.Thread(target=worker)
        t.start()
        t.join(5.0)
        assert done.is_set()
        assert sink.kinds == [LinkEventKind.connected, LinkEventKind.error, LinkEventKind.lost]
        assert set(sink.threads) == {owner[0]}


def test_fra_link_08_the_link_starts_no_thread_of_its_own() -> None:
    before = threading.active_count()
    sink = RecordingSink()
    link = make_link(sink, check_errors=True)
    with running_sim() as sim:
        during_sim = threading.active_count()
        open_to(link, sim.host, sim.port)
        link.exchange(ScpiCommand(text=OPC, expectsReply=True))
        assert threading.active_count() <= during_sim + 1  # + at most the sim's one new client thread
        link.close(CloseRequest(orderly=True))
    assert threading.active_count() <= before + 1
    assert [t for t in threading.enumerate() if "link" in t.name.lower()] == []
