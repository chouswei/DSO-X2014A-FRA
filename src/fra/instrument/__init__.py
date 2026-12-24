"""Instrument parts (desk Software::WaveGenControl and Software::ScopeAcquisition).

The API contract is in ``tests/instrument/helpers.py``. Every SCPI string comes from
``fra.contracts.scpi_table``; every call runs on the one worker thread; no thread is started here.
"""
from .acquisition import ScopeAcquisition
from .probe import probe_factor
from .records import Preamble, RecordClass, classify_codes, decode_record, parse_preamble
from .sampling import NORMAL_POINTS, SamplingPlan, plan_sampling
from .wavegen import WaveGenControl

__all__ = [
    "NORMAL_POINTS", "Preamble", "RecordClass", "SamplingPlan", "ScopeAcquisition", "WaveGenControl",
    "classify_codes", "decode_record", "parse_preamble", "plan_sampling", "probe_factor",
]
