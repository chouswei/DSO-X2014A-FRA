"""FRA-ACQ-12: acquire-mode setup before acquiring (red-first).

Before acquiring, the acquisition sets ``:ACQuire:TYPE NORMal`` (table id acquireTypeSet) and
``:WAVeform:UNSigned ON`` (waveformUnsignedSet) in BYTE format (waveformFormatByte), after any reset.
It never uses AVERage or HRESolution: averaging is done in software (od03 is not settled here).
Every string comes from SCPI_TABLE; nothing else may carry those words.
"""
from __future__ import annotations

from fra.contracts.scpi_table import SCPI_TABLE
from tests.instrument.helpers import ACQUIRE_IDS, bench, drive_stimulus, make_acquisition, request

SETUP = ["acquireTypeSet", "waveformUnsignedSet", "waveformFormatByte"]


def _first_acquire(ids: list[str | None]) -> int:
    return min(ids.index(i) for i in ACQUIRE_IDS if i in ids)


def test_fra_acq_12_setup_precedes_the_first_acquisition() -> None:
    with bench() as b:
        drive_stimulus(b.sim, 1000.0)
        point, fault = make_acquisition(b.link).acquire(request(1000.0))
        assert fault is None and point is not None
        ids = b.ids()
        first = _first_acquire(ids)
        for needed in SETUP:
            assert needed in ids and ids.index(needed) < first, needed
        assert ids.index("acquireTypeSet") < ids.index("waveformUnsignedSet")


def test_fra_acq_12_setup_strings_are_the_table_strings() -> None:
    with bench() as b:
        drive_stimulus(b.sim, 1000.0)
        make_acquisition(b.link).acquire(request(1000.0))
        log = b.log()
        assert SCPI_TABLE["acquireTypeSet"].command() in log
        assert SCPI_TABLE["waveformUnsignedSet"].command() in log
        assert SCPI_TABLE["waveformFormatByte"].command() in log
        assert all(i is not None for i in b.ids())


def test_fra_acq_12_never_averages_or_high_resolution_on_the_instrument() -> None:
    with bench() as b:
        drive_stimulus(b.sim, 1000.0)
        make_acquisition(b.link).acquire(request(1000.0, averages=4))
        text = " ".join(b.log()).upper()
        assert "AVER" not in text and "HRES" not in text


def test_fra_acq_12_the_acquisition_sends_no_clear_status() -> None:
    """The one *CLS belongs to the link open (FRA-LINK-03); the acquisition adds none."""
    with bench() as b:
        drive_stimulus(b.sim, 1000.0)
        make_acquisition(b.link).acquire(request(1000.0))
        assert "clearStatus" not in b.ids()
        assert b.sim.command_ids.count("clearStatus") == 1


def test_fra_acq_12_setup_is_sent_again_after_a_reset() -> None:
    with bench() as b:
        drive_stimulus(b.sim, 1000.0)
        acq = make_acquisition(b.link)
        acq.acquire(request(1000.0))
        mark = len(b.log())
        acq.mark_reset()  # invented name for "after any reset": flagged in the PR body
        drive_stimulus(b.sim, 1000.0)
        acq.acquire(request(1000.0))
        ids = b.ids()[mark:]
        first = _first_acquire(ids)
        for needed in SETUP:
            assert needed in ids and ids.index(needed) < first, needed
