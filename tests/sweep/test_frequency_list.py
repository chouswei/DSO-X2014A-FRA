"""FRA-SWP-01, -02, -03, -12: the frequency list of a sweep (``fra.sweep.sweep_frequencies``).

Desk text (FraModel.sysml):
  FRA-SWP-01 "The sweep engine shall space the sweep frequencies logarithmically."
  FRA-SWP-02 "... shall sweep from the start frequency to the stop frequency given by the user."
  FRA-SWP-03 "... shall use the number of points per decade given by the user."
  FRA-SWP-12 N = floor(pointsPerDecade * log10(stop / start)) + 1; f_i = start * 10 ** (i / pointsPerDecade),
             i = 0 .. N-1; the stop frequency is appended when f_(N-1) is below stop.
Verify defs: LogSpacing (f(i+1)/f(i) constant), SweepRange (first = start, last = stop),
PointsPerDecade (points per decade equal the setting), FrequencyList (several start, stop and density
values, stop on and off the grid).
"""
from __future__ import annotations

import math

import pytest

from fra.contracts import SweepCommandCode

from .helpers import cmd, rig, sweep_api


def _freqs(start: float, stop: float, ppd: int) -> list[float]:
    return list(sweep_api().sweep_frequencies(start, stop, ppd))


def test_fra_swp_12_acceptance_example_10_to_95_at_5_per_decade() -> None:
    f = _freqs(10.0, 95.0, 5)
    assert len(f) == 6  # N = floor(5 * log10(9.5)) + 1 = 5, then the stop is appended
    for i in range(5):
        assert f[i] == pytest.approx(10.0 * 10 ** (i / 5), rel=1e-12)
    assert f[-1] == 95.0


@pytest.mark.parametrize(("start", "stop", "ppd"), [(10.0, 1000.0, 5), (1.0, 1e6, 10), (100.0, 100.0, 3)])
def test_fra_swp_12_stop_on_the_grid_is_not_appended_twice(start: float, stop: float, ppd: int) -> None:
    f = _freqs(start, stop, ppd)
    n = math.floor(ppd * math.log10(stop / start)) + 1
    assert len(f) == n
    assert f[-1] == pytest.approx(stop, rel=1e-9)
    assert len(set(round(x, 9) for x in f)) == len(f)


@pytest.mark.parametrize(("start", "stop", "ppd"), [(20.0, 5000.0, 4), (3.0, 47.0, 7), (50.0, 51.0, 20)])
def test_fra_swp_12_list_equals_the_formula_and_ends_at_stop(start: float, stop: float, ppd: int) -> None:
    f = _freqs(start, stop, ppd)
    n = math.floor(ppd * math.log10(stop / start)) + 1
    for i in range(n):
        assert f[i] == pytest.approx(start * 10 ** (i / ppd), rel=1e-12)
    expected_len = n if math.isclose(start * 10 ** ((n - 1) / ppd), stop, rel_tol=1e-9) else n + 1
    assert len(f) == expected_len
    assert f[-1] == pytest.approx(stop, rel=1e-12)


def test_fra_swp_01_log_spacing_ratio_is_constant_on_the_grid() -> None:
    f = _freqs(10.0, 100000.0, 8)
    ratios = [f[i + 1] / f[i] for i in range(len(f) - 1)]
    assert ratios == pytest.approx([10 ** (1 / 8)] * len(ratios), rel=1e-9)


def test_fra_swp_01_the_appended_stop_is_the_only_point_off_the_ratio() -> None:
    f = _freqs(10.0, 95.0, 5)
    ratios = [f[i + 1] / f[i] for i in range(len(f) - 2)]
    assert ratios == pytest.approx([10 ** (1 / 5)] * len(ratios), rel=1e-9)
    assert f[-1] / f[-2] < 10 ** (1 / 5)


def test_fra_swp_02_first_is_start_and_last_is_stop() -> None:
    for start, stop, ppd in [(10.0, 95.0, 5), (7.0, 7000.0, 3), (1000.0, 1234.5, 10)]:
        f = _freqs(start, stop, ppd)
        assert f[0] == start
        assert f[-1] == pytest.approx(stop, rel=1e-12)


@pytest.mark.parametrize("ppd", [1, 2, 5, 10, 25])
def test_fra_swp_03_points_per_decade_equal_the_setting(ppd: int) -> None:
    f = _freqs(10.0, 100000.0, ppd)
    for decade in range(4):
        lo, hi = 10.0 * 10**decade, 10.0 * 10 ** (decade + 1)
        inside = [x for x in f if lo * (1 - 1e-9) <= x < hi * (1 - 1e-9)]
        assert len(inside) == ppd


def test_fra_swp_12_start_equal_to_stop_gives_one_point() -> None:
    assert _freqs(500.0, 500.0, 5) == [500.0]


def test_fra_swp_02_the_published_points_run_from_start_to_stop_in_order() -> None:
    """End to end on the simulator: the points of a sweep carry the list of FRA-SWP-12 in order."""
    with rig() as r:
        r.connect()
        r.start_and_wait()
        r.pump()
        expected = _freqs(10.0, 95.0, 5)
        assert [p.frequency for p in r.sink.points] == pytest.approx(expected, rel=1e-12)
        assert [p.frequency for p in r.drained_points] == pytest.approx(expected, rel=1e-12)
        assert r.sink.points[0].frequency == 10.0
        assert r.sink.points[-1].frequency == 95.0
        r.post(cmd(SweepCommandCode.requestAppExit))
