"""Red-first tests for the bench through-check tool, module fra_bench.through_check.

Desk pin dso-x2014a-fra@de66237f4d172cbd7a9c12fef518b2876e03643c.
Requirements: FRA-CHK-06 (standalone CLI), FRA-CHK-07 (measure), FRA-CHK-08 (through verdict),
FRA-CHK-09 (safe off); also FRA-ANA-01 (sine fit at the stimulus frequency) and FRA-ANA-05
(gain 20*log10(Aout/Ain), phase wrapped to (-180, 180], an exact -180 reported as +180).

Interface fixed here for the implementer (src/fra_bench/through_check.py; no src/fra imports):
    wrap_phase_deg(x) -> float
    parse_args(argv) -> argparse.Namespace   host, source, port, amplitude, frequencies,
                                             gain_tol_db, phase_tol_deg
    run_through_check(transport, frequencies, *, amplitude=1.0, gain_tol_db=0.1,
                      phase_tol_deg=0.5) -> result with .passed, .points (frequency_hz, gain_db,
                      phase_deg, passed) and .instrument_errors (list of str)
    main(argv=None, *, connect=None) -> int   connect(host, port, source) -> transport
Transport: write(cmd), query(cmd) -> str, query_block(cmd) -> bytes, close().
Exit codes: 0 through check passed, 1 failed, 2 usage or connection error.
Every test imports the module inside the test so a missing module fails each test, not collection.
"""
from __future__ import annotations

import importlib
import math
import socket
import subprocess
import sys
import tomllib
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from tests.bench.fake_scope import FakeScope

ROOT = Path(__file__).resolve().parents[2]
HOST = "localhost"
FREQS = [100.0, 1000.0, 10000.0]


def tc() -> ModuleType:
    return importlib.import_module("fra_bench.through_check")


def run_main(argv: list[str], scope: FakeScope) -> int:
    seen: dict[str, Any] = {}

    def connect(host: str, port: int, source: str | None) -> FakeScope:
        seen.update(host=host, port=port, source=source)
        return scope

    rc = tc().main(argv, connect=connect)
    assert isinstance(rc, int)
    return rc


# ---------------------------------------------------------------------------------------------
# FRA-CHK-06: standalone tool
# ---------------------------------------------------------------------------------------------
def test_fra_chk_06_defaults():
    ns = tc().parse_args([HOST])
    assert ns.host == HOST
    assert ns.source is None
    assert ns.port == 5025
    assert ns.amplitude == 1.0
    assert ns.gain_tol_db == 0.1 and ns.phase_tol_deg == 0.5
    assert len(ns.frequencies) >= 1 and all(f > 0 for f in ns.frequencies)


def test_fra_chk_06_cli_arguments():
    ns = tc().parse_args([
        HOST, "--source", "127.0.0.1", "--port", "5030", "--amplitude", "0.5",
        "--frequencies", "100,1000,12500.5", "--gain-tol-db", "0.2", "--phase-tol-deg", "1",
    ])
    assert (ns.host, ns.source, ns.port, ns.amplitude) == (HOST, "127.0.0.1", 5030, 0.5)
    assert list(ns.frequencies) == [100.0, 1000.0, 12500.5]
    assert (ns.gain_tol_db, ns.phase_tol_deg) == (0.2, 1.0)


@pytest.mark.parametrize("argv", [[], [HOST, "--frequencies", "abc"], [HOST, "--frequencies", "-5"],
                                  [HOST, "--port", "x"], [HOST, "--amplitude", "0"]])
def test_fra_chk_06_usage_error_exit_2(argv):
    called = []
    rc = tc().main(argv, connect=lambda *a: called.append(a))
    assert rc == 2
    assert not called


def test_fra_chk_06_source_address_bound_on_connect(monkeypatch):
    calls: list[dict[str, Any]] = []

    def fake_create_connection(address, timeout=None, source_address=None):
        calls.append({"address": address, "source_address": source_address})
        raise ConnectionRefusedError("no instrument in the test")

    monkeypatch.setattr(socket, "create_connection", fake_create_connection)
    assert tc().main([HOST, "--source", "127.0.0.1", "--frequencies", "1000"]) == 2
    assert calls[0]["address"] == (HOST, 5025)
    assert calls[0]["source_address"] == ("127.0.0.1", 0)
    assert tc().main([HOST, "--port", "5030", "--frequencies", "1000"]) == 2
    assert calls[1]["address"] == (HOST, 5030)
    assert calls[1]["source_address"] is None


def test_fra_chk_06_connection_failure_exit_2():
    def connect(host, port, source):
        raise ConnectionRefusedError("refused")

    assert tc().main([HOST, "--frequencies", "1000"], connect=connect) == 2


def test_fra_chk_06_no_worker_facade_or_sweep_engine():
    files = sorted((ROOT / "src" / "fra_bench").glob("*.py"))
    assert files, "src/fra_bench must exist"
    for f in files:
        text = f.read_text(encoding="utf-8")
        for banned in ("WorkerFacade", "SweepEngine", "fra.contracts", "from fra ", "import fra\n"):
            assert banned not in text, f"{f.name} mentions {banned!r}"
    code = (
        "import sys, fra_bench.through_check\n"
        "bad = [m for m in sys.modules if m == 'fra' or m.startswith('fra.')]\n"
        "sys.exit(1 if bad else 0)\n"
    )
    r = subprocess.run([sys.executable, "-I", "-c", code], cwd=ROOT, capture_output=True, text=True,
                       env={"PYTHONPATH": str(ROOT / "src")})
    assert r.returncode == 0, r.stderr


def test_fra_chk_06_console_entry_declared():
    cfg = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert cfg["project"]["scripts"]["fra-bench-through"] == "fra_bench.through_check:main"
    assert (ROOT / "src" / "fra_bench" / "__init__.py").is_file()


# ---------------------------------------------------------------------------------------------
# FRA-CHK-07: measure gain and phase
# ---------------------------------------------------------------------------------------------
def test_fra_chk_07_scpi_setup_sine_highz_channels():
    scope = FakeScope()
    tc().run_through_check(scope, [1000.0])
    cmds = scope.commands
    ids = scope.ids()
    assert ids.index("wgenFunctionSine") < ids.index("digitize")
    load = next(e for e in cmds if e.id == "wgenLoadSet")
    assert load.params["load"].upper() == "ONEM"  # High-Z
    assert scope.load == "ONEM" and scope.function == "SIN"
    amp = next(e for e in cmds if e.id == "wgenAmplitudeSet")
    assert float(amp.params["amplitude"]) == 1.0
    freq = next(e for e in cmds if e.id == "wgenFrequencySet")
    assert float(freq.params["frequency"]) == 1000.0
    on = [i for i, e in enumerate(cmds) if e.id == "wgenOutputSet" and e.params["state"] == "1"]
    assert on and on[0] < ids.index("digitize")
    assert ids.index("wgenLoadSet") < on[0] and ids.index("wgenAmplitudeSet") < on[0]
    # one acquisition of both channels, then CH1 (input) is read first and CH2 (output) second
    dig = next(e for e in cmds if e.id == "digitize")
    assert (dig.params["ch_a"], dig.params["ch_b"]) == ("1", "2")
    reads = [(e.id, e.params.get("channel")) for e in cmds if e.id in ("waveformSource", "waveformData")]
    assert reads == [("waveformSource", "1"), ("waveformData", None),
                     ("waveformSource", "2"), ("waveformData", None)]
    assert any(e.id == "waveformFormatByte" for e in cmds)
    assert any(e.id == "waveformPreamble" for e in cmds)
    assert ids.count("digitize") == 1


def test_fra_chk_07_scpi_spelling_is_the_table_vocabulary():
    # the fake accepts each table command in long or short spelling; anything else is queued as an error
    scope = FakeScope()
    tc().run_through_check(scope, [1000.0])
    assert not any(e.id is None for e in scope.events)
    assert not any(e.text.startswith("*") and e.id is None for e in scope.events)
    assert scope.error_queue == []
    assert set(scope.ids()) >= {
        "wgenFunctionSine", "wgenFrequencySet", "wgenAmplitudeSet", "wgenLoadSet", "wgenOutputSet",
        "digitize", "waveformSource", "waveformFormatByte", "waveformPreamble", "waveformData", "errorQuery",
    }


@pytest.mark.parametrize("gain_db,phase_deg", [
    (0.0, 0.0), (-3.0103, -45.0), (6.0206, 90.0), (-20.0, -135.0), (1.0, 179.0), (-0.5, -179.0),
    (0.25, 12.5), (-6.0, 150.0), (3.0, -170.0),
])
def test_fra_chk_07_gain_and_phase_of_synthetic_records(gain_db, phase_deg):
    scope = FakeScope(gain_db=gain_db, phase_deg=phase_deg)
    res = tc().run_through_check(scope, [1000.0])
    (p,) = res.points
    assert p.frequency_hz == 1000.0
    assert p.gain_db == pytest.approx(gain_db, abs=0.02)
    assert -180.0 < p.phase_deg <= 180.0
    err = (p.phase_deg - phase_deg + 180.0) % 360.0 - 180.0
    assert abs(err) < 0.2


def test_fra_chk_07_gain_is_output_over_input_not_inverted():
    res = tc().run_through_check(FakeScope(gain_db=6.0206), [1000.0])
    assert res.points[0].gain_db > 0  # CH2 / CH1: output larger than input is positive dB


@pytest.mark.parametrize("phase_deg", [180.0, -180.0])
def test_fra_chk_07_phase_at_the_wrap_point_stays_in_range(phase_deg):
    res = tc().run_through_check(FakeScope(phase_deg=phase_deg), [1000.0])
    p = res.points[0].phase_deg
    assert -180.0 < p <= 180.0
    assert abs((p - 180.0 + 180.0) % 360.0 - 180.0) < 0.2


def test_fra_chk_07_wrap_phase_deg():
    wrap = tc().wrap_phase_deg
    assert wrap(-180.0) == 180.0
    assert wrap(180.0) == 180.0
    assert wrap(540.0) == 180.0
    assert wrap(-540.0) == 180.0
    assert wrap(0.0) == 0.0
    assert wrap(190.0) == pytest.approx(-170.0)
    assert wrap(-190.0) == pytest.approx(170.0)
    assert wrap(359.5) == pytest.approx(-0.5)
    for x in (-1000.0, -181.0, -179.9, 0.1, 179.9, 181.0, 725.0):
        assert -180.0 < wrap(x) <= 180.0


def test_fra_chk_07_one_point_per_frequency_in_order():
    scope = FakeScope(
        gain_db=lambda f: -3.0 if f > 5000 else 0.0,
        phase_deg=lambda f: -20.0 if f > 5000 else 0.0,
    )
    res = tc().run_through_check(scope, FREQS)
    assert [p.frequency_hz for p in res.points] == FREQS
    assert [round(p.gain_db) for p in res.points] == [0, 0, -3]
    assert math.isclose(res.points[2].phase_deg, -20.0, abs_tol=0.2)
    freqs_set = [float(e.params["frequency"]) for e in scope.commands if e.id == "wgenFrequencySet"]
    assert freqs_set == FREQS
    assert scope.ids().count("digitize") == len(FREQS)


def test_fra_chk_07_amplitude_option_reaches_the_wavegen():
    scope = FakeScope()
    assert run_main([HOST, "--amplitude", "0.4", "--frequencies", "1000"], scope) == 0
    amp = next(e for e in scope.commands if e.id == "wgenAmplitudeSet")
    assert float(amp.params["amplitude"]) == 0.4


# ---------------------------------------------------------------------------------------------
# FRA-CHK-08: through verdict
# ---------------------------------------------------------------------------------------------
def test_fra_chk_08_pass_within_default_tolerances():
    scope = FakeScope(gain_db=0.05, phase_deg=0.3)
    res = tc().run_through_check(scope, FREQS)
    assert res.passed is True
    assert all(p.passed for p in res.points)
    assert run_main([HOST, "--frequencies", "100,1000,10000"], FakeScope(gain_db=0.05, phase_deg=0.3)) == 0


@pytest.mark.parametrize(
    "gain_db,phase_deg", [(0.15, 0.0), (-0.15, 0.0), (0.0, 0.8), (0.0, -0.8), (0.2, 1.0)]
)
def test_fra_chk_08_one_point_outside_gives_fail(gain_db, phase_deg):
    bad = 1000.0
    scope = FakeScope(
        gain_db=lambda f: gain_db if f == bad else 0.0,
        phase_deg=lambda f: phase_deg if f == bad else 0.0,
    )
    res = tc().run_through_check(scope, FREQS)
    assert res.passed is False
    assert [p.passed for p in res.points] == [True, False, True]
    rc = run_main([HOST, "--frequencies", "100,1000,10000"], FakeScope(
        gain_db=lambda f: gain_db if f == bad else 0.0,
        phase_deg=lambda f: phase_deg if f == bad else 0.0,
    ))
    assert rc == 1


def test_fra_chk_08_phase_error_is_judged_across_the_wrap():
    # +359.8 deg is -0.2 deg: inside 0.5 deg; 180 deg is far outside
    assert tc().run_through_check(FakeScope(phase_deg=359.8), [1000.0]).passed is True
    assert tc().run_through_check(FakeScope(phase_deg=180.0), [1000.0]).passed is False


def test_fra_chk_08_tolerances_overridable_by_flags():
    args = [HOST, "--frequencies", "1000"]
    assert run_main(args, FakeScope(gain_db=0.3)) == 1
    assert run_main(args + ["--gain-tol-db", "0.5"], FakeScope(gain_db=0.3)) == 0
    assert run_main(args, FakeScope(phase_deg=0.3)) == 0
    assert run_main(args + ["--phase-tol-deg", "0.1"], FakeScope(phase_deg=0.3)) == 1
    assert run_main(args + ["--gain-tol-db", "0.01"], FakeScope(gain_db=0.05)) == 1


def test_fra_chk_08_core_keyword_tolerances():
    s = FakeScope(gain_db=0.3, phase_deg=0.0)
    assert tc().run_through_check(s, [1000.0]).passed is False
    s = FakeScope(gain_db=0.3, phase_deg=0.0)
    assert tc().run_through_check(s, [1000.0], gain_tol_db=0.5).passed is True


def test_fra_chk_08_report_lists_every_point_and_verdict(capsys):
    scope = FakeScope(gain_db=lambda f: 1.0 if f == 1000.0 else 0.0)
    assert run_main([HOST, "--frequencies", "100,1000,10000"], scope) == 1
    out = capsys.readouterr().out
    assert out.upper().count("PASS") + out.upper().count("FAIL") >= 3
    assert "FAIL" in out.upper()
    for f in ("100", "1000", "10000"):
        assert f in out


# ---------------------------------------------------------------------------------------------
# FRA-CHK-09: safe off, error queue
# ---------------------------------------------------------------------------------------------
def assert_last_is_output_off(scope: FakeScope) -> None:
    # FRA-CHK-12: the output-off confirmation is a query, so judge the last write (state change)
    last = [e for e in scope.events if e.kind == "write"][-1]
    assert last.id == "wgenOutputSet" and last.params["state"] == "0", last
    assert scope.output_state == "0"


def test_fra_chk_09_output_off_is_last_in_the_normal_case():
    scope = FakeScope()
    assert run_main([HOST, "--frequencies", "100,1000"], scope) == 0
    assert_last_is_output_off(scope)
    assert scope.closed


def test_fra_chk_09_output_off_is_last_after_a_failed_check():
    scope = FakeScope(gain_db=2.0)
    assert run_main([HOST, "--frequencies", "1000"], scope) == 1
    assert_last_is_output_off(scope)


def test_fra_chk_09_output_off_is_last_after_an_error():
    scope = FakeScope(fail_on="waveformData", fail_with=ConnectionError("link lost"))
    rc = run_main([HOST, "--frequencies", "100,1000"], scope)
    assert rc == 2
    assert_last_is_output_off(scope)
    assert scope.closed


def test_fra_chk_09_output_off_is_last_after_an_interrupt():
    scope = FakeScope(fail_on="digitize", fail_with=KeyboardInterrupt())
    try:
        rc = run_main([HOST, "--frequencies", "100,1000"], scope)
        assert rc in (1, 2)  # a clean return is allowed; so is re-raising below
    except KeyboardInterrupt:
        pass
    assert_last_is_output_off(scope)


def test_fra_chk_09_core_turns_output_off_even_when_called_directly():
    scope = FakeScope(fail_on="digitize", fail_with=RuntimeError("boom"))
    with pytest.raises(RuntimeError):
        tc().run_through_check(scope, [1000.0])
    assert_last_is_output_off(scope)


def test_fra_chk_09_early_failure_still_ends_with_off():
    # failure before the output was ever enabled: off is still sent last, harmlessly
    scope = FakeScope(fail_on="wgenLoadSet", fail_with=ConnectionError("early"))
    assert run_main([HOST, "--frequencies", "1000"], scope) == 2
    assert_last_is_output_off(scope)


def test_fra_chk_09_error_queue_is_read_and_reported(capsys):
    scope = FakeScope(error_queue=['-221,"Settings conflict"', '+100,"Test error"'])
    rc = run_main([HOST, "--frequencies", "1000"], scope)
    assert rc in (0, 1)
    assert "errorQuery" in scope.ids()
    assert scope.error_queue == []  # drained until the "No error" reply
    out = capsys.readouterr().out
    assert "-221" in out and "Settings conflict" in out and "Test error" in out
    assert_last_is_output_off(scope)


def test_fra_chk_09_core_returns_the_instrument_errors():
    scope = FakeScope(error_queue=['-221,"Settings conflict"'])
    res = tc().run_through_check(scope, [1000.0])
    assert len(res.instrument_errors) == 1 and "-221" in res.instrument_errors[0]
    clean = tc().run_through_check(FakeScope(), [1000.0])
    assert list(clean.instrument_errors) == []


def test_fra_chk_09_clean_run_still_reads_the_error_queue():
    scope = FakeScope()
    tc().run_through_check(scope, [1000.0])
    assert "errorQuery" in scope.ids()
    ids = scope.ids()
    assert ids.index("errorQuery") < len(ids) - 1  # read before the final output off
