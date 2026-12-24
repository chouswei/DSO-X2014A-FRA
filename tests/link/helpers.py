"""Shared helpers for the link tests (FRA-LINK-00 group, FRA-LINK-02 to FRA-LINK-09).

PUBLIC API THE LINK MUST IMPLEMENT (package ``fra.link``, source in ``src/fra/link/``)
=====================================================================================

``fra.link`` exports:

* ``InstrumentLink(events, *, command_timeout, check_errors=True, table=SCPI_TABLE)``
  The raw TCP socket SCPI session (desk ``Software::InstrumentLink``). It implements the
  ``LinkControl`` Protocol (``open``, ``close``) and the ``LinkService`` Protocol (``exchange``)
  of ``fra.contracts``; ``isinstance`` against both must hold.

  - ``events``           a ``LinkEventPort`` (an object with ``on_link_event(evt)``).
  - ``command_timeout``  seconds to wait for one reply (keyword only, no default: the value is an
                         open owner decision, FRA-LINK-06). No timeout literal in link code.
  - ``check_errors``     when true, after each exchange the link reads the instrument error queue
                         (the ``errorQuery`` entry of the SCPI table) until it reports no error; an
                         error found is posted as a ``LinkEvent`` of kind ``error`` and the reply
                         comes back with ``ok=False``. When false the error queue is never read.
  - ``is_open``          property, True while a socket is held.
  - ``open(OpenRequest) -> OpenReply``   connect to ``hostAddress`` / ``tcpPort`` within
                         ``timeout`` seconds, with ``socket.create_connection((host, port),
                         timeout)`` (tests patch that function). Results: ``opened``;
                         ``refusedByHost`` (connection refused); ``timedOut`` (no connection in
                         time); ``invalidAddress`` (empty or unresolvable host, or ``tcpPort`` None).
                         Success posts one ``connected`` event, any failure one ``failed`` event
                         with a non-empty ``detail``. After a successful open, before the first
                         caller command, ``open`` sends ``*CLS`` (table id ``clearStatus``, no
                         reply, FRA-LINK-03, SCOPEFIX-1); a failed open sends nothing. ``*IDN?``
                         stays the caller's. The calling thread becomes the owner.
  - ``close(CloseRequest) -> None``   close the socket, release the owner; idempotent; no event.
  - ``exchange(ScpiCommand) -> ScpiReply``  send ``text`` plus one ``"\\n"`` (nothing else on the
                         wire); the ``ScpiEntry`` of the command is found by matching its text
                         against the table templates, and its reply kind picks the reading:
                         ``text`` / ``number`` -> one line, terminator stripped, ``ScpiReply.text``;
                         ``block`` -> an IEEE 488.2 definite-length block, ``ScpiReply.data`` holds
                         the payload without the ``#<n><len>`` header and without the trailing
                         terminator. A command with ``expectsReply=False`` returns at once with
                         ``ScpiReply(text="", ok=True)`` and reads nothing. Text not in the table is
                         read as a text line. Failure paths return ``ok=False`` (not an exception) for:
                         command timeout (``timedOut`` event unless ``suppressTimeoutEvent``) and dropped
                         connection (``lost`` event, link closed), both with ``text=""``; a SCPI
                         error (``error`` event), which keeps the reply text; exchange with no open
                         link (``error`` event). Stray bytes left from an earlier failed exchange are
                         discarded before each new command is sent.
  Module ``fra.link.errors`` (re-exported by ``fra.link``), all subclasses of ``LinkError``:
  ``MalformedBlockError``  a block reply whose header is not ``#<n><len>`` (including the
                           indefinite ``#0`` form), or whose payload is followed by anything but
                           the one terminator (an oversized block); posts an ``error`` event.
  ``ShortBlockError``      the peer closed the connection before the declared length (header only,
                           or short payload); posts a ``lost`` event, closes the link.
  ``BlockTimeoutError``    the block stalled mid payload longer than the command timeout; posts a
                           ``timedOut`` event unless ``suppressTimeoutEvent``.
  ``LinkOwnerError``       a thread other than the owner called ``open``, ``close`` or
                           ``exchange``; nothing is sent, no event is posted.

Provisional values assumed (open owner decisions, desk OpenDecision on InstrumentLink):
  command timeout 0.3 s in these tests (a test value, not a default), connect timeout 0.5 s,
  SCPI terminator ``"\\n"`` on send and receive, one owner thread = the thread that called ``open``.

Thread model: the link starts no thread of its own. Events are posted synchronously on the
calling (owner) thread through ``on_link_event``, in order, like the points the worker hands to
``ResultStore.on_point``; the receiving side does its own queueing.
"""
from __future__ import annotations

import socket
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager

from fra.contracts import LinkEvent, LinkEventKind

CLEAR_STATUS = b"*CLS"  # sent once by open() (FRA-LINK-03); the table id is clearStatus
COMMAND_TIMEOUT = 0.3
CONNECT_TIMEOUT = 0.5
# Windows retries the SYN after a loopback RST (~1-2 s), so a closed-port open needs more than 0.5 s.
REFUSED_CONNECT_TIMEOUT = 3.0


class RecordingSink:
    """A LinkEventPort that records each event with the id of the thread that posted it."""

    def __init__(self) -> None:
        self.events: list[LinkEvent] = []
        self.threads: list[int] = []

    def on_link_event(self, evt: LinkEvent) -> None:
        self.events.append(evt)
        self.threads.append(threading.get_ident())

    @property
    def kinds(self) -> list[LinkEventKind]:
        return [e.kind for e in self.events]


def closed_port() -> int:
    """A loopback TCP port nothing listens on."""
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = int(s.getsockname()[1])
    s.close()
    return port


class ScriptServer:
    """A loopback TCP stub. For each received line it runs ``handler(conn, line)``;
    the handler writes whatever bytes it wants (or nothing, or closes).

    FRA-LINK-03 (desk cadc342): after a successful open the link sends ``*CLS`` before the first
    command. The line is recorded in ``received`` like every other line, but the handler is not
    called for it (``*CLS`` has no reply), so a handler written for one command still sees only
    the commands the test sends."""

    def __init__(self, handler: Callable[[socket.socket, bytes], None]) -> None:
        self.received: list[bytes] = []
        self._handler = handler
        self._srv = socket.socket()
        self._srv.bind(("127.0.0.1", 0))
        self._srv.listen(4)
        self._srv.settimeout(0.1)
        self.port = int(self._srv.getsockname()[1])
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self) -> None:
        conns: list[socket.socket] = []
        try:
            while not self._stop.is_set():
                try:
                    conn, _ = self._srv.accept()
                except TimeoutError:
                    continue
                except OSError:
                    return
                conns.append(conn)
                threading.Thread(target=self._serve, args=(conn,), daemon=True).start()
        finally:
            for c in conns:
                c.close()

    def _serve(self, conn: socket.socket) -> None:
        conn.settimeout(0.1)
        buf = b""
        while not self._stop.is_set():
            try:
                chunk = conn.recv(4096)
            except TimeoutError:
                continue
            except OSError:
                return
            if not chunk:
                return
            buf += chunk
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                self.received.append(line + b"\n")
                if line.strip() == CLEAR_STATUS:
                    continue
                try:
                    self._handler(conn, line)
                except OSError:
                    return

    def close(self) -> None:
        self._stop.set()
        self._thread.join(timeout=2.0)
        self._srv.close()


@contextmanager
def script_server(handler: Callable[[socket.socket, bytes], None]) -> Iterator[ScriptServer]:
    srv = ScriptServer(handler)
    try:
        yield srv
    finally:
        srv.close()


def sleepy_send(conn: socket.socket, pieces: list[bytes], gap: float = 0.03) -> None:
    """Send the pieces as separate TCP segments with a pause between them."""
    for piece in pieces:
        conn.sendall(piece)
        time.sleep(gap)


def make_link(sink: RecordingSink, **kw: object):  # type: ignore[no-untyped-def]
    """Build the InstrumentLink under test (imported lazily, so a missing module fails each test)."""
    from fra.link import InstrumentLink

    kw.setdefault("command_timeout", COMMAND_TIMEOUT)
    kw.setdefault("check_errors", False)  # tests that need the error queue ask for it
    return InstrumentLink(sink, **kw)


def link_errors():  # type: ignore[no-untyped-def]
    """The fra.link.errors module (lazy import)."""
    import fra.link.errors as errors

    return errors


def open_to(link, host: str, port: int, timeout: float = CONNECT_TIMEOUT):  # type: ignore[no-untyped-def]
    from fra.contracts import OpenRequest

    return link.open(OpenRequest(hostAddress=host, tcpPort=port, timeout=timeout))
