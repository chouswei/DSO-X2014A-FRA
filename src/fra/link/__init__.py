"""The instrument link (desk Software::InstrumentLink): one raw TCP socket SCPI session.

``InstrumentLink`` implements ``LinkControl`` and ``LinkService`` of ``fra.contracts``. The
API contract is in ``tests/link/helpers.py``; the link starts no thread of its own.
"""
from .errors import BlockTimeoutError, LinkError, LinkOwnerError, MalformedBlockError, ShortBlockError
from .session import InstrumentLink

__all__ = [
    "BlockTimeoutError", "InstrumentLink", "LinkError", "LinkOwnerError", "MalformedBlockError",
    "ShortBlockError",
]
