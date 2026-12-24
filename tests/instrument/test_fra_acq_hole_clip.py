"""FRA-ACQ-05, -06, -08: holes, clip codes and the clipped point (red-first).

FRA-ACQ-05 a hole (byte 0, WORD 0x0000) is acquisitionFailed, never clipped. The sweep engine (T6)
           retries up to maxRetries and then reports retryLimitReached; ScopeAcquisition itself makes
           NO retry: one acquire() call, one attempt per average (flagged in the PR body: the T5 plan
           row says "retried", the desk text gives the retry to the sweep engine).
FRA-ACQ-06 clipped = exactly 0x01 or 0xFF (BYTE), 0x0100 or 0xFF00 (WORD); no margin: 0x02 and 0xFE are clean.
FRA-ACQ-08 a clipped point is returned with clipped=True and kept (and the fault says clipped).
Hole is tested before clipped when a record shows both.
"""
from __future__ import annotations

import pytest

from fra.contracts import AcquireFaultKind
from tests.instrument.helpers import (
    ScriptedLink,
    acquire_ids,
    bench,
    drive_stimulus,
    make_acquisition,
    preamble_text,
    request,
    sine_codes,
)

PEAK_OK = 126  # peak code 254, trough 2: clean
PEAK_CLIP = 127  # peak code 255, trough 1: clipped


def _scripted(ch1: bytes, ch2: bytes) -> ScriptedLink:
    return ScriptedLink({1: ch1, 2: ch2}, preamble_text(points=1000, xinc=1e-5))


def _good(peak: float = 60.0) -> bytes:
    return sine_codes(1000, 10, peak)


# ----- classify_codes --------------------------------------------------------------------
@pytest.mark.parametrize(
    "codes, word, expected",
    [
        ([128, 130, 0, 120], False, "hole"),
        ([128, 1, 200], False, "clipped"),
        ([128, 255, 200], False, "clipped"),
        ([2, 128, 254], False, "clean"),
        ([0, 1, 255], False, "hole"),  # hole first
        ([0x8000, 0x0000, 0x7000], True, "hole"),
        ([0x8000, 0x0100], True, "clipped"),
        ([0x8000, 0xFF00], True, "clipped"),
        ([0x0101, 0x8000, 0xFEFF], True, "clean"),
        ([0x0001, 0x00FF, 0x8000], True, "clean"),  # byte-like values in a WORD record are not clips
        ([0x0000, 0xFF00], True, "hole"),
    ],
)
def test_fra_acq_06_classify_codes_uses_exact_codes(codes, word, expected) -> None:  # type: ignore[no-untyped-def]
    from fra.instrument.records import RecordClass, classify_codes

    assert classify_codes(codes, word=word) is RecordClass[expected]


def test_fra_acq_05_hole_is_not_clipped_in_a_byte_record() -> None:
    from fra.instrument.records import RecordClass, classify_codes

    assert classify_codes(bytes([128, 0, 128])) is RecordClass.hole
    assert classify_codes(bytes([128, 0, 255])) is not RecordClass.clipped


# ----- exact codes through the acquisition ------------------------------------------------
def test_fra_acq_06_peak_code_254_is_not_clipped() -> None:
    link = _scripted(sine_codes(1000, 10, PEAK_OK), sine_codes(1000, 10, PEAK_OK))
    point, fault = make_acquisition(link).acquire(request(1000.0, auto=False))
    assert fault is None and point is not None
    assert point.clipped is False


def test_fra_acq_06_peak_code_255_is_clipped_and_kept() -> None:
    link = _scripted(sine_codes(1000, 10, PEAK_CLIP), _good())
    point, fault = make_acquisition(link).acquire(request(1000.0, auto=False))
    assert point is not None and point.clipped is True
    assert fault is not None and fault.kind is AcquireFaultKind.clipped


def test_fra_acq_08_clip_on_the_output_channel_flags_the_point() -> None:
    link = _scripted(_good(), sine_codes(1000, 10, PEAK_CLIP))
    point, fault = make_acquisition(link).acquire(request(1000.0, auto=False))
    assert point is not None and point.clipped is True
    assert fault is not None and fault.kind is AcquireFaultKind.clipped


def test_fra_acq_08_clipped_point_keeps_its_measurement() -> None:
    link = _scripted(_good(60), _good(30))
    ok, _ = make_acquisition(link).acquire(request(1000.0, auto=False))
    assert ok is not None and ok.clipped is False
    assert ok.gainDb == pytest.approx(-6.02, abs=0.3)  # half the amplitude
    bad = _scripted(sine_codes(1000, 10, PEAK_CLIP), _good(60))
    point, _ = make_acquisition(bad).acquire(request(1000.0, auto=False))
    assert point is not None and point.clipped is True
    assert point.vinAmpl > 0.0 and point.voutAmpl > 0.0  # values are kept, not blanked


# ----- holes through the acquisition ------------------------------------------------------
def _with_hole(codes: bytes, k: int = 50) -> bytes:
    b = bytearray(codes)
    b[k] = 0
    return bytes(b)


@pytest.mark.parametrize("which", [1, 2])
def test_fra_acq_05_a_hole_is_acquisition_failed_not_clipped(which: int) -> None:
    ch = {1: _good(), 2: _good()}
    ch[which] = _with_hole(ch[which])
    point, fault = make_acquisition(_scripted(ch[1], ch[2])).acquire(request(1000.0, auto=False))
    assert point is None
    assert fault is not None and fault.kind is AcquireFaultKind.acquisitionFailed


def test_fra_acq_05_hole_wins_over_clip() -> None:
    clip_and_hole = _with_hole(sine_codes(1000, 10, PEAK_CLIP))
    point, fault = make_acquisition(_scripted(clip_and_hole, _good())).acquire(request(1000.0, auto=False))
    assert point is None
    assert fault is not None and fault.kind is AcquireFaultKind.acquisitionFailed


def test_fra_acq_05_a_hole_is_not_rescaled_as_if_it_were_a_clip() -> None:
    with bench() as b:
        drive_stimulus(b.sim, 1000.0, 2.0)
        b.sim.inject_hole_record(1, times=None)
        point, fault = make_acquisition(b.link).acquire(request(1000.0, auto=True))
        assert point is None
        assert fault is not None and fault.kind is AcquireFaultKind.acquisitionFailed
        assert len(acquire_ids(b.ids())) == 1  # no retry here, no rescale loop on a hole


def test_fra_acq_05_the_next_call_after_a_hole_gives_a_good_point() -> None:
    with bench() as b:
        drive_stimulus(b.sim, 1000.0, 2.0)
        b.sim.inject_hole_record(2, times=1)
        acq = make_acquisition(b.link)
        first, f1 = acq.acquire(request(1000.0))
        second, f2 = acq.acquire(request(1000.0))
        assert first is None and f1 is not None and f1.kind is AcquireFaultKind.acquisitionFailed
        assert f2 is None and second is not None and second.clipped is False


def test_fra_acq_05_failed_transfer_is_acquisition_failed_without_an_exception() -> None:
    for command_id, inject in (("waveformData", "drop"), ("waveformPreamble", "silent")):
        with bench() as b:
            drive_stimulus(b.sim, 1000.0)
            if inject == "drop":
                b.sim.inject_drop_connection(command_id)
            else:
                b.sim.inject_no_reply(command_id, times=None)
            point, fault = make_acquisition(b.link).acquire(request(1000.0))
            assert point is None
            assert fault is not None and fault.kind is AcquireFaultKind.acquisitionFailed
