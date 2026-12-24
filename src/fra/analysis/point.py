"""One measurement point from averaged acquisitions (FRA-ANA-05, -06, -07)."""

from __future__ import annotations

import math
from collections.abc import Sequence

from fra.analysis.sine import average_phasors, fit_sine, gain_db, wrap_phase_deg
from fra.contracts.items import MeasurementPoint, WaveformRecord


class ThresholdUnset(ValueError):
    """A gate parameter is unset; there is no default (FRA-ANA-06, -07)."""


def measure_point(
    input_records: Sequence[WaveformRecord],
    output_records: Sequence[WaveformRecord],
    *,
    frequency: float,
    input_amplitude_floor: float | None,
    fit_residual_limit: float | None,
    clipped: bool = False,
) -> MeasurementPoint:
    """Fit every acquisition, average the input and output phasors separately, take the ratio.

    The skew correction is not applied here.
    """
    if input_amplitude_floor is None or fit_residual_limit is None:
        raise ThresholdUnset("input_amplitude_floor and fit_residual_limit must be set; no default exists")
    ins = list(input_records)
    outs = list(output_records)
    if not ins or len(ins) != len(outs):
        raise ValueError("need one or more input records and the same number of output records")

    in_fits = [fit_sine(r, frequency=frequency) for r in ins]
    out_fits = [fit_sine(r, frequency=frequency) for r in outs]

    v_in = average_phasors(f.phasor for f in in_fits)
    v_out = average_phasors(f.phasor for f in out_fits)
    vin_ampl = abs(v_in)
    vout_ampl = abs(v_out)
    fit_residual = max(f.residual for f in in_fits + out_fits)

    gain = math.nan
    phase = math.nan
    valid = vin_ampl > 0.0 and vin_ampl >= input_amplitude_floor and fit_residual <= fit_residual_limit
    if valid:
        gain = gain_db(vout_ampl, vin_ampl)
        ratio = v_out / v_in
        phase = wrap_phase_deg(math.degrees(math.atan2(ratio.imag, ratio.real)))
        valid = not math.isnan(gain)
    if not valid:
        gain = math.nan
        phase = math.nan

    return MeasurementPoint(
        frequency=frequency,
        gainDb=gain,
        phaseDeg=phase,
        vinAmpl=vin_ampl,
        voutAmpl=vout_ampl,
        clipped=clipped,
        valid=valid,
        fitResidual=fit_residual,
        actualFrequency=ins[0].actualFrequency,
    )
