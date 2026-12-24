"""Shared helpers for the analysis tests (FRA-ANA-01, -02, -05, -06, -07, -08).

PUBLIC API THE ANALYSIS PACKAGE MUST IMPLEMENT (package ``src/fra/analysis/``)
============================================================================

Pure functions on ``fra.contracts.items.WaveformRecord`` and friends. Pure Python, no
instrument access, no new dependency (pyproject.toml has none, and is not edited).
Everything is re-exported from ``fra.analysis`` (``src/fra/analysis/__init__.py``).

Sine model, one convention everywhere: ``x(t) = offset + amplitude * cos(2*pi*f*t + phase)``
with ``t = k * record.sampleInterval`` for sample k = 0, 1, ...  ``amplitude`` is the PEAK
amplitude (not peak to peak), in the unit of the samples (volts, already scaled by the
channel's own probe ratio; the scaling is done outside this package).

``SineFit``  frozen dataclass, keyword-only:  ``amplitude`` (float >= 0), ``phaseDeg`` (float,
    in (-180, 180]), ``offset`` (float), ``residual`` (float: rms of the fit residual divided by
    the fitted amplitude; ``math.inf`` when the fitted amplitude is 0), and the read-only
    property ``phasor`` -> ``complex``: ``amplitude * exp(1j * radians(phaseDeg))``.

``fit_sine(record, frequency=None) -> SineFit``   (FRA-ANA-01)
    Least-squares 3-parameter fit (cos, sin, constant) at a KNOWN frequency. The frequency used
    is ``record.actualFrequency`` when it is set; otherwise ``frequency`` (the requested one).
    Raises ``ValueError`` when neither is set, when ``record.sampleInterval`` is None or <= 0,
    or when the record has fewer than 4 samples.

``gain_db(out_amplitude, in_amplitude) -> float``   (FRA-ANA-02)
    ``20 * log10(out / in)``. Returns ``math.nan`` (never raises) when either amplitude is <= 0.

``wrap_phase_deg(phase_deg) -> float``   (FRA-ANA-05)
    Wraps any real angle to (-180, 180]. -180 gives +180, 180 gives 180, 540 gives 180.

``average_phasors(phasors) -> complex``   (FRA-ANA-05)
    Arithmetic mean of complex phasors (never of gain or phase). Empty input: ``ValueError``.

``class ThresholdUnset(ValueError)``   (FRA-ANA-06, -07)
    Raised when a gate parameter is None (the settings leave it unset; no default exists).

``measure_point(input_records, output_records, *, frequency, input_amplitude_floor,
                fit_residual_limit, clipped=False) -> MeasurementPoint``   (FRA-ANA-05, -06, -07)
    The two sequences hold one ``WaveformRecord`` per averaged acquisition (same length >= 1,
    else ``ValueError``); element i of both comes from one acquisition. Each record is fitted
    (``fit_sine``, ``frequency`` is the requested one), the input phasors and the output phasors
    are averaged separately, then H = mean(out) / mean(in): ``gainDb = 20*log10(|H|)``,
    ``phaseDeg = wrap_phase_deg(degrees(atan2(Im H, Re H)))``, ``vinAmpl = |mean(in)|``,
    ``voutAmpl = |mean(out)|``. ``fitResidual`` is the largest ``SineFit.residual`` over all
    fits of both channels. ``actualFrequency`` is copied from the first input record;
    ``frequency`` from the argument; ``clipped`` from the argument. The point has ``valid=False``
    and ``gainDb`` and ``phaseDeg`` both ``math.nan`` when ``vinAmpl < input_amplitude_floor``,
    when ``vinAmpl <= 0`` (whatever the floor), or when ``fitResidual > fit_residual_limit``.
    ``ThresholdUnset`` is raised when ``input_amplitude_floor`` or ``fit_residual_limit`` is
    None (checked first, before any fit). Never raises ZeroDivisionError or a math domain error.
    The skew correction is NOT applied here.

``CorrectedResult``  frozen dataclass, keyword-only: ``gainDb``, ``phaseDeg``, ``corrected`` (bool).

``apply_channel_correction(gain_db, phase_deg, f, table) -> CorrectedResult``   (FRA-ANA-08)
    ``table`` is a sequence of ``fra.contracts.items.SkewCorrection``. Exact match only: an
    entry whose frequency satisfies ``math.isclose(entry.frequency, f, rel_tol=1e-9)``.
    Match: ``gainDb = gain_db - entry.gainDb``, ``phaseDeg = wrap_phase_deg(phase_deg -
    entry.phaseDeg)``, ``corrected=True``. No match (or empty table): the raw values are
    returned (the phase still wrapped to (-180, 180]), ``corrected=False``. Never raises, and
    no interpolation (the interpolation rule is an open owner decision).

PROVISIONAL VALUES ASSUMED (open owner decisions, taken as the plan's defaults)
- input amplitude floor and fit residual limit: no default; tests pass their own values.
- skewInterpolation: unset, so exact match only and the point is reported as uncorrected.
"""

from __future__ import annotations

import math
import random

from fra.contracts.items import WaveformRecord


def make_record(
    *,
    channel: int = 1,
    freq: float,
    amplitude: float = 1.0,
    phase_deg: float = 0.0,
    offset: float = 0.0,
    cycles: float = 10.0,
    points: int = 2000,
    noise: float = 0.0,
    seed: int = 1,
    delay_s: float = 0.0,
    actual_frequency: float | None = None,
) -> WaveformRecord:
    """A synthetic record of a sine at ``freq`` Hz, ``cycles`` cycles long.

    ``delay_s`` delays the signal (a channel that lags by that time). ``actual_frequency`` is
    both the frequency of the generated sine and the value stored in the record; when None the
    sine is at ``freq`` and the record carries no frequency.
    """
    f_true = freq if actual_frequency is None else actual_frequency
    dt = cycles / (f_true * points)
    rng = random.Random(seed)
    ph = math.radians(phase_deg)
    samples = tuple(
        offset
        + amplitude * math.cos(2 * math.pi * f_true * (k * dt - delay_s) + ph)
        + (rng.gauss(0.0, noise) if noise else 0.0)
        for k in range(points)
    )
    return WaveformRecord(
        channel=channel,
        sampleInterval=dt,
        pointCount=points,
        samples=samples,
        actualFrequency=actual_frequency,
    )


def angle_diff_deg(a: float, b: float) -> float:
    """Smallest absolute difference of two angles in degrees (circular)."""
    return abs((a - b + 180.0) % 360.0 - 180.0)
