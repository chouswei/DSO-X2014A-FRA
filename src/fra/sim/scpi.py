"""Match one line of SCPI text against the shared command table.

The table is the only source of command spellings. Each template is turned into a regular
expression once: upper-case letters of a keyword are mandatory, lower-case tails are optional,
matching is case-insensitive, and a space in a template matches one or more spaces.
"""
from __future__ import annotations

import re
from collections.abc import Mapping

from fra.contracts.scpi_table import ScpiEntry

_TOKEN = re.compile(r"\{(\w+)\}|([A-Za-z]+)|( )|(.)", re.S)
_VALUE = {"channel": r"\d+", "ch_a": r"\d+", "ch_b": r"\d+"}
_ANY_VALUE = r"[^\s,:]+"


def _keyword(word: str) -> str:
    last_upper = max((i for i, ch in enumerate(word) if ch.isupper()), default=len(word) - 1)
    mandatory, tail = word[: last_upper + 1], word[last_upper + 1:]
    options = "|".join(re.escape(tail[:i]) for i in range(len(tail), -1, -1))
    return re.escape(mandatory) + "(?:" + options + ")"


def template_pattern(template: str) -> str:
    parts: list[str] = []
    for m in _TOKEN.finditer(template):
        name, word, space, other = m.groups()
        if name is not None:
            parts.append(f"(?P<{name}>{_VALUE.get(name, _ANY_VALUE)})")
        elif word is not None:
            parts.append(_keyword(word))
        elif space is not None:
            parts.append(r"\s+")
        else:
            parts.append(re.escape(other))
    return "^" + "".join(parts) + "$"


class CommandMatcher:
    def __init__(self, table: Mapping[str, ScpiEntry]) -> None:
        self._patterns = [
            (entry.id, re.compile(template_pattern(entry.template), re.IGNORECASE))
            for entry in table.values()
        ]

    def match(self, text: str) -> tuple[str, dict[str, str]] | None:
        for command_id, pattern in self._patterns:
            m = pattern.match(text)
            if m is not None:
                return command_id, {k: v for k, v in m.groupdict().items() if v is not None}
        return None
