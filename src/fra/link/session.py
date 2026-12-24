"""InstrumentLink: the raw TCP socket SCPI session (FRA-LINK-02 to FRA-LINK-09).

Thread model (FRA-LINK-08): the thread that opens the link owns it until close or a lost
connection; any other thread gets ``LinkOwnerError`` before anything is sent or posted. Events
are posted synchronously on the owner thread. Every command string comes from the SCPI table.
"""
from __future__ import annotations

import re
import socket
import string
import threading
import time
from collections.abc import Mapping

from fra.contracts import (
    CloseRequest,
    LinkEvent,
    LinkEventKind,
    LinkEventPort,
    OpenReply,
    OpenRequest,
    OpenResult,
    ScpiCommand,
    ScpiReply,
)
from fra.contracts.scpi_table import SCPI_TABLE, ReplyKind, ScpiEntry

from .errors import BlockTimeoutError, LinkOwnerError, MalformedBlockError, ShortBlockError

_LF = b"\n"
_CR = b"\r"
_HASH = b"#"
_ENCODING = "ascii"
_RECV_SIZE = 65536
# Bound on error-queue reads per exchange, so a peer that never reports "no error" cannot hang.
_MAX_ERROR_READS = 32


class _Timeout(Exception):
    """No byte arrived before the deadline."""


class _Eof(Exception):
    """The peer closed the stream (or the socket failed)."""


def _template_pattern(template: str) -> tuple[re.Pattern[str], int]:
    """A full-match pattern for a table template, and its literal length (for specificity)."""
    parts: list[str] = []
    literal = 0
    for text, field, _spec, _conv in string.Formatter().parse(template):
        parts.append(re.escape(text))
        literal += len(text)
        if field is not None:
            parts.append(r"\S+?")
    return re.compile("".join(parts)), literal


class InstrumentLink:
    """One SCPI session over a raw TCP socket. Implements LinkControl and LinkService."""

    def __init__(
        self,
        events: LinkEventPort,
        *,
        command_timeout: float,
        check_errors: bool = True,
        table: Mapping[str, ScpiEntry] = SCPI_TABLE,
    ) -> None:
        self._events = events
        self._command_timeout = command_timeout
        self._check_errors = check_errors
        self._table = table
        self._patterns = [(*_template_pattern(e.template), e) for e in table.values()]
        self._error_query = table["errorQuery"].command()
        self._clear_status = table["clearStatus"].command()
        self._sock: socket.socket | None = None
        self._owner: int | None = None
        self._buf = bytearray()

    # ----- LinkControl -----------------------------------------------------------------

    @property
    def is_open(self) -> bool:
        return self._sock is not None

    def open(self, request: OpenRequest) -> OpenReply:
        self._check_owner()
        if self._sock is not None:
            self._drop()
        host, port = request.hostAddress, request.tcpPort
        if not host or not host.strip() or port is None or not 0 < port < 65536:
            return self._open_failed(OpenResult.invalidAddress, "no host address or TCP port given")
        try:
            sock = socket.create_connection((host, port), request.timeout)
        except socket.gaierror as exc:
            return self._open_failed(OpenResult.invalidAddress, f"cannot resolve host: {exc}")
        except ConnectionRefusedError as exc:
            return self._open_failed(OpenResult.refusedByHost, f"connection refused: {exc}")
        except TimeoutError as exc:
            return self._open_failed(OpenResult.timedOut, f"no connection in time: {exc}")
        except (OSError, ValueError) as exc:
            return self._open_failed(OpenResult.refusedByHost, f"connect failed: {exc}")
        try:
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError:
            pass  # a latency hint only; the session works without it
        self._sock = sock
        self._owner = threading.get_ident()
        self._buf.clear()
        if not self._send(self._clear_status):  # FRA-LINK-03: *CLS before the first command
            self._drop()
            return self._open_failed(OpenResult.refusedByHost, "connection lost while sending the status clear")
        self._post(LinkEventKind.connected, f"connected to {host} port {port}")
        return OpenReply(result=OpenResult.opened)

    def close(self, request: CloseRequest) -> None:
        self._check_owner()
        self._drop()

    # ----- LinkService -----------------------------------------------------------------

    def exchange(self, cmd: ScpiCommand) -> ScpiReply:
        self._check_owner()
        if self._sock is None:
            self._post(LinkEventKind.error, "exchange with no open link")
            return ScpiReply(text="", ok=False)
        kind = self._reply_kind(cmd.text)
        if not self._flush() or not self._send(cmd.text):
            return self._lost("connection lost while sending")
        if not cmd.expectsReply:
            reply = ScpiReply(text="", ok=True)
        elif kind is ReplyKind.block:
            data = self._read_block(cmd)
            if data is None:
                return ScpiReply(text="", ok=False)
            reply = ScpiReply(data=data, ok=True)
        else:
            line = self._read_reply_line(cmd)
            if line is None:
                return ScpiReply(text="", ok=False)
            reply = ScpiReply(text=line, ok=True)
        if not self._check_errors or self._sock is None:
            return reply
        errors = self._drain_error_queue(cmd)
        if errors is None:
            return ScpiReply(text="", ok=False)
        if errors:
            self._post(LinkEventKind.error, "; ".join(errors))
            return ScpiReply(text=reply.text, data=reply.data, ok=False)
        return reply

    # ----- internals -------------------------------------------------------------------

    def _check_owner(self) -> None:
        if self._owner is not None and self._owner != threading.get_ident():
            raise LinkOwnerError("the link is owned by the thread that opened it")

    def _post(self, kind: LinkEventKind, detail: str) -> None:
        self._events.on_link_event(LinkEvent(kind=kind, detail=detail))

    def _open_failed(self, result: OpenResult, detail: str) -> OpenReply:
        self._post(LinkEventKind.failed, detail)
        return OpenReply(result=result)

    def _drop(self) -> None:
        sock, self._sock, self._owner = self._sock, None, None
        self._buf.clear()
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass

    def _lost(self, detail: str) -> ScpiReply:
        self._drop()
        self._post(LinkEventKind.lost, detail)
        return ScpiReply(text="", ok=False)

    def _timed_out(self, cmd: ScpiCommand) -> ScpiReply:
        if not cmd.suppressTimeoutEvent:
            self._post(LinkEventKind.timedOut, f"no reply within {self._command_timeout} s")
        return ScpiReply(text="", ok=False)

    def _reply_kind(self, text: str) -> ReplyKind:
        best: tuple[int, ReplyKind] | None = None
        for pattern, literal, entry in self._patterns:
            if pattern.fullmatch(text) and (best is None or literal > best[0]):
                best = (literal, entry.reply_kind)
        return ReplyKind.text if best is None else best[1]

    def _flush(self) -> bool:
        """Discard stray bytes of an earlier exchange. False when the peer has closed."""
        self._buf.clear()
        sock = self._sock
        assert sock is not None
        try:
            sock.settimeout(0.0)
            while True:
                try:
                    chunk = sock.recv(_RECV_SIZE)
                except (BlockingIOError, InterruptedError):
                    return True
                if not chunk:
                    return False
        except OSError:
            return False

    def _send(self, text: str) -> bool:
        sock = self._sock
        assert sock is not None
        try:
            sock.settimeout(self._command_timeout)
            sock.sendall(text.encode(_ENCODING) + _LF)
        except (OSError, UnicodeEncodeError):
            return False
        return True

    def _fill(self, deadline: float) -> None:
        """Receive more bytes into the buffer; raises _Timeout or _Eof."""
        sock = self._sock
        assert sock is not None
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise _Timeout
        try:
            sock.settimeout(remaining)
            chunk = sock.recv(_RECV_SIZE)
        except TimeoutError:
            raise _Timeout from None
        except OSError:
            raise _Eof from None
        if not chunk:
            raise _Eof
        self._buf += chunk

    def _take(self, count: int, deadline: float) -> bytes:
        while len(self._buf) < count:
            self._fill(deadline)
        out = bytes(self._buf[:count])
        del self._buf[:count]
        return out

    def _take_stalling(self, count: int) -> bytes:
        """Like _take, but the command timeout bounds each stall, not the whole transfer: the
        deadline restarts whenever bytes arrive (a long block that keeps flowing is no timeout)."""
        while len(self._buf) < count:
            self._fill(time.monotonic() + self._command_timeout)
        out = bytes(self._buf[:count])
        del self._buf[:count]
        return out

    def _read_line(self, deadline: float) -> str:
        while True:
            end = self._buf.find(_LF)
            if end >= 0:
                raw = bytes(self._buf[:end])
                del self._buf[: end + 1]
                if raw.endswith(_CR):
                    raw = raw[:-1]
                return raw.decode(_ENCODING, errors="replace")
            self._fill(deadline)

    def _read_reply_line(self, cmd: ScpiCommand) -> str | None:
        try:
            return self._read_line(time.monotonic() + self._command_timeout)
        except _Timeout:
            self._timed_out(cmd)
        except _Eof:
            self._lost("connection lost while waiting for a reply")
        return None

    def _read_block(self, cmd: ScpiCommand) -> bytes | None:
        """Read one IEEE 488.2 definite-length block; return its payload. None when no byte came
        within the command timeout (the plain command timeout path, as for a text reply)."""
        deadline = time.monotonic() + self._command_timeout
        started = False
        try:
            first = self._take(1, deadline)
            started = True
            if first != _HASH:
                self._malformed(f"block reply does not start with a hash: {first!r}")
            n = self._take_stalling(1)
            if not n.isdigit() or n == b"0":
                self._malformed(f"block header has no definite length digit count: {n!r}")
            digits = self._take_stalling(int(n))
            if not digits.isdigit():
                self._malformed(f"block length is not decimal digits: {digits!r}")
            payload = self._take_stalling(int(digits))
            end = self._take_stalling(1)
            if end == _CR:
                end = self._take_stalling(1)
            if end != _LF:
                self._malformed(f"block of {len(payload)} bytes is followed by {end!r}, not the terminator")
            return payload
        except _Eof:
            self._drop()
            self._post(LinkEventKind.lost, "connection closed before the block was complete")
            raise ShortBlockError("connection closed before the declared block length") from None
        except _Timeout:
            if not started:
                self._timed_out(cmd)
                return None
            if not cmd.suppressTimeoutEvent:
                self._post(LinkEventKind.timedOut, f"block reply stalled for {self._command_timeout} s")
            raise BlockTimeoutError("block reply stalled before its declared length") from None

    def _malformed(self, detail: str) -> None:
        self._buf.clear()
        self._post(LinkEventKind.error, detail)
        raise MalformedBlockError(detail)

    def _drain_error_queue(self, cmd: ScpiCommand) -> list[str] | None:
        """Read the error queue until it reports no error. None when that read failed."""
        found: list[str] = []
        for _ in range(_MAX_ERROR_READS):
            if not self._send(self._error_query):
                self._lost("connection lost while reading the error queue")
                return None
            try:
                line = self._read_line(time.monotonic() + self._command_timeout)
            except _Timeout:
                if not cmd.suppressTimeoutEvent:
                    self._post(LinkEventKind.timedOut, "no reply to the error queue read")
                return None
            except _Eof:
                self._lost("connection lost while reading the error queue")
                return None
            code = line.split(",", 1)[0].strip()
            try:
                if int(code) == 0:
                    return found
            except ValueError:
                pass
            found.append(line)
        return found
