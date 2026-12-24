"""WaveGenControl (desk Software::WaveGenControl): sine stimulus with limit checks (FRA-STIM-01, -02, -08).

Implements ``WaveGenPort``. Every SCPI string is rendered from ``SCPI_TABLE``; the two load tokens come
from ``WGEN_LOAD_TOKENS``. Calls run on the one worker thread; nothing here starts a thread.
"""
from __future__ import annotations

from fra.contracts import (
    InstrumentLimits,
    LinkService,
    OutputLoad,
    OutputReply,
    ScpiCommand,
    ScpiReply,
    SetOutputResult,
    StimulusSetting,
)
from fra.contracts.scpi_table import SCPI_TABLE, WGEN_LOAD_TOKENS, ReplyKind

# Values of the {state} parameter of wgenOutputSet: the numeric boolean form of the guide's {0|OFF|1|ON}.
_OUTPUT_ON = "1"
_OUTPUT_OFF = "0"
_FIFTY_OHM_FACTOR = 2.0  # a 50 ohm load setting halves the programmed level at a high-Z input


def _cmd(entry_id: str, **values: object) -> ScpiCommand:
    entry = SCPI_TABLE[entry_id]
    return ScpiCommand(text=entry.command(**values), expectsReply=entry.reply_kind is not ReplyKind.none)


def _number(value: float) -> str:
    return repr(float(value))


class WaveGenControl:
    """Applies a StimulusSetting to the WaveGen after checking it against the limits."""

    def __init__(self, link: LinkService, limits: InstrumentLimits) -> None:
        self._link = link
        self._limits = limits

    def apply(self, setting: StimulusSetting) -> OutputReply:
        if not self._allowed(setting):
            return OutputReply(result=SetOutputResult.refused)
        load = WGEN_LOAD_TOKENS[setting.outputLoad.name]
        steps = (
            _cmd("wgenFunctionSine"),
            _cmd("wgenAmplitudeSet", amplitude=_number(setting.amplitude)),
            _cmd("wgenOffsetSet", offset=_number(setting.offset)),
            _cmd("wgenLoadSet", load=load),
            _cmd("wgenFrequencySet", frequency=_number(setting.frequency)),
        )
        for cmd in steps:
            if not self._link.exchange(cmd).ok:
                return OutputReply(result=SetOutputResult.timedOut)
        readback = self._link.exchange(_cmd("wgenFrequencyQuery"))
        actual = self._parse(readback)
        if actual is None:
            # never the requested value in its place (FRA-STIM-08)
            return OutputReply(result=SetOutputResult.timedOut)
        state = _OUTPUT_ON if setting.outputOn else _OUTPUT_OFF
        if not self._link.exchange(_cmd("wgenOutputSet", state=state)).ok:
            return OutputReply(result=SetOutputResult.timedOut)
        return OutputReply(result=SetOutputResult.applied, actualFrequency=actual)

    @staticmethod
    def _parse(reply: ScpiReply) -> float | None:
        if not reply.ok or reply.text is None:
            return None
        try:
            return float(reply.text.strip())
        except ValueError:
            return None

    def _allowed(self, s: StimulusSetting) -> bool:
        lim = self._limits
        if lim.waveGenAmplitudeMax is None or lim.dutMaxInput is None:
            return False  # an unset limit refuses; there is no default
        if s.amplitude <= 0.0 or s.frequency <= 0.0:
            return False
        if s.amplitude > lim.waveGenAmplitudeMax:
            return False
        if lim.waveGenAmplitudeMin is not None and s.amplitude < lim.waveGenAmplitudeMin:
            return False
        if lim.waveGenSineMin is not None and s.frequency < lim.waveGenSineMin:
            return False
        if lim.waveGenSineMax is not None and s.frequency > lim.waveGenSineMax:
            return False
        return self._peak_at_dut(s) <= lim.dutMaxInput

    def _peak_at_dut(self, s: StimulusSetting) -> float:
        lim = self._limits
        half = s.amplitude / 2.0
        peak = max(abs(s.offset + half), abs(s.offset - half))
        if s.outputLoad is OutputLoad.fiftyOhm:
            peak *= _FIFTY_OHM_FACTOR
        zs, zin = lim.sourceImpedance, lim.dutInputImpedance
        if zs is not None and zin is not None and zs + zin > 0.0:
            peak *= zin / (zs + zin)
        return peak
