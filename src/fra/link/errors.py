"""Typed errors of the instrument link (FRA-LINK-08, FRA-LINK-09)."""
from __future__ import annotations


class LinkError(Exception):
    """Base of every error the link raises."""


class MalformedBlockError(LinkError):
    """A block reply whose header is not ``#<n><len>`` (``#0`` included), or whose payload is
    followed by anything but the one terminator."""


class ShortBlockError(LinkError):
    """The peer closed the connection before the declared block length arrived."""


class BlockTimeoutError(LinkError):
    """A block reply stalled mid way for longer than the command timeout."""


class LinkOwnerError(LinkError):
    """A thread other than the owner (the thread that opened the link) called the link."""
