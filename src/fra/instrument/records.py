"""Waveform preamble, record decoding and record classification (FRA-ACQ-04, -05, -06)."""
from __future__ import annotations

import enum
from collections.abc import Sequence
from dataclasses import dataclass

from fra.contracts import WaveformRecord

_PREAMBLE_FIELDS = 10
_BYTE_HOLE = 0
_BYTE_CLIP = (0x01, 0xFF)
_WORD_HOLE = 0x0000
_WORD_CLIP = (0x0100, 0xFF00)


@dataclass(frozen=True, kw_only=True)
class Preamble:
    points: int
    xincrement: float
    xorigin: float
    xreference: float
    yincrement: float
    yorigin: float
    yreference: float


def parse_preamble(text: str) -> Preamble:
    """Read the ten-field reply of ``:WAVeform:PREamble?``; ValueError otherwise."""
    parts = [p.strip() for p in text.split(",")]
    if len(parts) != _PREAMBLE_FIELDS:
        raise ValueError(f"preamble needs {_PREAMBLE_FIELDS} fields, got {len(parts)}")
    try:
        v = [float(p) for p in parts]
    except ValueError as exc:
        raise ValueError(f"preamble has a non-numeric field: {text!r}") from exc
    return Preamble(
        points=int(v[2]), xincrement=v[4], xorigin=v[5], xreference=v[6],
        yincrement=v[7], yorigin=v[8], yreference=v[9],
    )


def decode_record(
    channel: int, preamble: Preamble, data: bytes | Sequence[int], *, actual_frequency: float | None = None
) -> WaveformRecord:
    """volts = (code - yreference) * yincrement + yorigin, every factor from the preamble."""
    samples = tuple((c - preamble.yreference) * preamble.yincrement + preamble.yorigin for c in data)
    return WaveformRecord(
        channel=channel,
        sampleInterval=preamble.xincrement,
        pointCount=len(samples),
        yIncrement=preamble.yincrement,
        yOrigin=preamble.yorigin,
        samples=samples,
        actualFrequency=actual_frequency,
    )


class RecordClass(enum.Enum):
    clean = "clean"
    clipped = "clipped"
    hole = "hole"


def classify_codes(codes: Sequence[int], *, word: bool = False) -> RecordClass:
    """Hole first (0, or 0x0000 in WORD), then clipped (exact codes, no margin)."""
    hole = _WORD_HOLE if word else _BYTE_HOLE
    clip = _WORD_CLIP if word else _BYTE_CLIP
    if any(c == hole for c in codes):
        return RecordClass.hole
    if any(c in clip for c in codes):
        return RecordClass.clipped
    return RecordClass.clean
