"""The one SCPI command table, shared by the simulator (fra.sim), the link and
the instrument parts (fra.link, fra.instrument) and the worker's identification
read on connect (fra.sweep). Consumers read it and do not change it.

Every entry is sim_defined=True with source None: the SCPI contracts are an
open owner decision (desk OpenDecision on WaveGenControl.scpiContract and
ScopeAcquisition.scpiContract). The templates are the simulator's
working spelling, not checked against the Keysight programmer's guide. When the
owner confirms a command from the guide, set sim_defined=False and source to
the guide reference in the same edit.

The FRA-CHK-11 scope setup commands (channel coupling and offset, trigger
mode and source, points mode) are spelled exactly as the bench through-check
tool (fra_bench) sends them, so the bench and the app share one spelling.

template is a str.format template; the named fields are listed in params.
"""
from __future__ import annotations

import enum
from dataclasses import dataclass
from typing import Mapping


class ReplyKind(enum.Enum):
    none = "none"  # no reply expected
    text = "text"  # one text line
    number = "number"  # one numeric line
    block = "block"  # IEEE 488.2 definite-length binary block


@dataclass(frozen=True, kw_only=True)
class ScpiEntry:
    id: str
    template: str
    reply_kind: ReplyKind
    sim_defined: bool
    params: tuple[str, ...] = ()
    source: str | None = None

    def render(self, **values: object) -> str:
        """Fill the template; refuses missing or extra parameters."""
        if set(values) != set(self.params):
            raise ValueError(f"{self.id}: expects {self.params}, got {tuple(values)}")
        return self.template.format(**values)

    def command(self, **values: object) -> str:
        """The command text with the parameters filled in (same checks as render)."""
        return self.render(**values)


def _e(id: str, template: str, reply: ReplyKind, *params: str) -> ScpiEntry:
    return ScpiEntry(id=id, template=template, reply_kind=reply, sim_defined=True, params=params)


_N, _T, _V, _B = ReplyKind.none, ReplyKind.text, ReplyKind.number, ReplyKind.block

_ENTRIES = (
    _e("identify", "*IDN?", _T),
    _e("reset", "*RST", _N),
    _e("clearStatus", "*CLS", _N),
    _e("operationComplete", "*OPC?", _V),
    _e("errorQuery", ":SYSTem:ERRor?", _T),
    _e("wgenFunctionSine", ":WGEN:FUNCtion SINusoid", _N),
    _e("wgenFrequencySet", ":WGEN:FREQuency {frequency}", _N, "frequency"),
    _e("wgenFrequencyQuery", ":WGEN:FREQuency?", _V),
    _e("wgenAmplitudeSet", ":WGEN:VOLTage {amplitude}", _N, "amplitude"),
    _e("wgenOffsetSet", ":WGEN:VOLTage:OFFSet {offset}", _N, "offset"),
    _e("wgenLoadSet", ":WGEN:OUTPut:LOAD {load}", _N, "load"),
    _e("wgenOutputSet", ":WGEN:OUTPut {state}", _N, "state"),
    _e("wgenOutputQuery", ":WGEN:OUTPut?", _V),
    _e("channelProbeSet", ":CHANnel{channel}:PROBe {ratio}", _N, "channel", "ratio"),
    _e("channelScaleSet", ":CHANnel{channel}:SCALe {scale}", _N, "channel", "scale"),
    _e("channelCouplingSet", ":CHANnel{channel}:COUPling {mode}", _N, "channel", "mode"),
    _e("channelOffsetSet", ":CHANnel{channel}:OFFSet {offset}", _N, "channel", "offset"),
    _e("timebaseScaleSet", ":TIMebase:SCALe {scale}", _N, "scale"),
    _e("autoscale", ":AUToscale", _N),
    _e("acquireRun", ":RUN", _N),
    _e("acquireSingle", ":SINGle", _N),
    _e("stop", ":STOP", _N),
    _e("sampleRateQuery", ":ACQuire:SRATe?", _V),
    _e("memoryDepthQuery", ":ACQuire:POINts?", _V),
    _e("triggerModeSet", ":TRIGger:MODE {mode}", _N, "mode"),
    _e("triggerEdgeSourceSet", ":TRIGger:EDGE:SOURce {source}", _N, "source"),
    _e("triggerEdgeLevelSet", ":TRIGger:EDGE:LEVel {level}", _N, "level"),
    _e("acquireTypeSet", ":ACQuire:TYPE NORMal", _N),
    _e("waveformUnsignedSet", ":WAVeform:UNSigned ON", _N),
    _e("digitize", ":DIGitize CHANnel{ch_a},CHANnel{ch_b}", _N, "ch_a", "ch_b"),
    _e("waveformSource", ":WAVeform:SOURce CHANnel{channel}", _N, "channel"),
    _e("waveformFormatByte", ":WAVeform:FORMat BYTE", _N),
    _e("waveformPointsMode", ":WAVeform:POINts:MODE {mode}", _N, "mode"),
    _e("waveformPoints", ":WAVeform:POINts {count}", _N, "count"),
    _e("waveformPreamble", ":WAVeform:PREamble?", _T),
    _e("waveformData", ":WAVeform:DATA?", _B),
)

SCPI_TABLE: Mapping[str, ScpiEntry] = {e.id: e for e in _ENTRIES}
if len(SCPI_TABLE) != len(_ENTRIES):
    raise RuntimeError("duplicate SCPI command id")

# Values of the {load} parameter of wgenLoadSet, keyed by the OutputLoad member name
# (desk DsoX2014AScope enum WgenLoad; programmer's guide p.786: ONEMeg | FIFTy).
WGEN_LOAD_TOKENS: Mapping[str, str] = {"highImpedance": "ONEMeg", "fiftyOhm": "FIFTy"}
