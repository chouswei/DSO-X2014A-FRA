"""Toolkit-free settings of the FRA app: one JSON file in the user config dir.

Every value is unset (None, or an empty skew table) by default, except tcpPort,
whose default is 5025 (owner Decision on InstrumentLink.tcpPort: to be
confirmed on the bench unit). The host has no default. The code ships no
hard-coded instrument limits: the desk @Source WaveGen limits are still
settings, and an unset limit refuses the start (FRA-SWP-14). The limit values
the owner has left open stay unset here until the owner sets them.

The sweep setup is a setting too (FRA-SWP-20): the SweepConfig names
startFrequency ... autoScale, and the probe ratio of each channel
(inputProbe, outputProbe). All are unset until given; an unset probe ratio
reads as x1 (FRA-ACQ-11) in to_sweep_config(). The GUI saves these and the CLI
reads them through this module. In the JSON file an enum value is stored as
its member name (for example "highImpedance", "x10"); the file format itself
is an open owner decision (CliFrontEnd.settingsFileFormat).

Units: Hz, V (peak-to-peak for the WaveGen amplitudes, peak for dutMaxInput and
inputAmplitudeFloor), s, ohm, F, dB, degrees. The skew table holds one entry
per frequency: {"frequency": Hz, "gainDb": dB, "phaseDeg": deg} (FRA-ANA-08).

Front ends edit values through this module; they do not change it.
"""
from __future__ import annotations

import dataclasses
import json
import os
import sys
import typing
from dataclasses import dataclass, field
from pathlib import Path

from fra.contracts.enums import OutputLoad, ProbeRatio
from fra.contracts.items import InstrumentLimits, SkewCorrection, SweepConfig

DEFAULT_TCP_PORT = 5025
_SKEW_KEYS = ("frequency", "gainDb", "phaseDeg")
_ENUMS: dict[str, type[OutputLoad] | type[ProbeRatio]] = {
    "outputLoad": OutputLoad,
    "inputProbe": ProbeRatio,
    "outputProbe": ProbeRatio,
}
# Lowest allowed value of integer settings; tcpPort also has an upper bound.
_INT_MIN = {
    "tcpPort": 1,
    "retryLimit": 0,
    "analogChannels": 1,
    "memoryDepth": 1,
    "minCycles": 1,
    "minPointsPerCycle": 1,
    "pointsPerDecade": 1,
    "averages": 1,
    "inputChannel": 1,
    "outputChannel": 1,
}
_TCP_PORT_MAX = 65535


@dataclass
class Settings:
    # Link (InstrumentLink, FRA-LINK-*)
    host: str | None = None
    tcpPort: int | None = DEFAULT_TCP_PORT
    connectTimeout: float | None = None
    commandTimeout: float | None = None
    # Sweep engine timing and retries (FRA-SWP-*, FRA-SAFE-*)
    pointTimeout: float | None = None
    safeStopBound: float | None = None
    guiUnresponsiveBound: float | None = None
    retryLimit: int | None = None
    # WaveGen limits (desk WaveGen; amplitudes Vpp): 50 ohm pair and high-Z pair
    wavegenSineMin: float | None = None
    wavegenSineMax: float | None = None
    wavegenAmplitudeMin: float | None = None
    wavegenAmplitudeMax: float | None = None
    wavegenAmplitudeMinHighZ: float | None = None
    wavegenAmplitudeMaxHighZ: float | None = None
    sourceImpedance: float | None = None
    # Scope (desk DsoX2014A) and sampling rule N, P (FRA-ACQ-09)
    analogChannels: int | None = None
    sampleRateMax: float | None = None
    memoryDepth: int | None = None
    minCycles: int | None = None
    minPointsPerCycle: int | None = None
    # DUT (desk TwoPortDut)
    dutMaxInput: float | None = None
    dutInputImpedance: float | None = None
    # Analysis (FRA-ANA-06, -07, -08)
    inputAmplitudeFloor: float | None = None
    fitResidualLimit: float | None = None
    skewInterpolation: str | None = None
    skewTable: list[dict[str, float]] = field(default_factory=list)
    # Self-check (FRA-CHK-01, -02) and through reference (FRA-CHK-05)
    measuredR: float | None = None
    measuredC: float | None = None
    selfCheckToleranceDb: float | None = None
    selfCheckTolerancePhaseDeg: float | None = None
    throughToleranceDb: float | None = None
    throughTolerancePhaseDeg: float | None = None
    # Sweep setup and per-channel probe ratio (FRA-SWP-20; SweepConfig names)
    startFrequency: float | None = None
    stopFrequency: float | None = None
    pointsPerDecade: int | None = None
    amplitude: float | None = None
    offset: float | None = None
    outputLoad: OutputLoad | None = None
    inputChannel: int | None = None
    outputChannel: int | None = None
    inputProbe: ProbeRatio | None = ProbeRatio.x1
    outputProbe: ProbeRatio | None = ProbeRatio.x1
    settleTime: float | None = None
    averages: int | None = None
    autoScale: bool | None = None

    def to_limits(self, load: OutputLoad | None) -> InstrumentLimits:
        """InstrumentLimits for the start check (FRA-SWP-07, FRA-SWP-14).
        The amplitude pair follows load: wavegenAmplitudeMin/Max for 50 ohm,
        the HighZ pair for high impedance; with load None the pair stays
        unset, so the start is refused. load has no default: the caller names
        it. Unset values stay None. The sweep path
        takes the load from the setup through to_sweep_config()."""
        if load is None:
            amp_min: float | None = None
            amp_max: float | None = None
        elif load is OutputLoad.highImpedance:
            amp_min, amp_max = self.wavegenAmplitudeMinHighZ, self.wavegenAmplitudeMaxHighZ
        else:
            amp_min, amp_max = self.wavegenAmplitudeMin, self.wavegenAmplitudeMax
        return InstrumentLimits(
            waveGenAmplitudeMin=amp_min,
            waveGenAmplitudeMax=amp_max,
            waveGenSineMin=self.wavegenSineMin,
            waveGenSineMax=self.wavegenSineMax,
            analogChannels=self.analogChannels,
            dutMaxInput=self.dutMaxInput,
            sourceImpedance=self.sourceImpedance,
            dutInputImpedance=self.dutInputImpedance,
        )

    def to_sweep_config(self) -> SweepConfig:
        """The stored setup as a SweepConfig, the one fill point of its limits:
        to_limits(outputLoad). An unset probe ratio becomes x1 (FRA-ACQ-11);
        host and tcpPort go to hostAddress and tcpPort (FRA-SWP-17). Raises
        ValueError when a SweepConfig range rule fails (FRA-SWP-06)."""
        return SweepConfig(
            startFrequency=self.startFrequency,
            stopFrequency=self.stopFrequency,
            pointsPerDecade=self.pointsPerDecade,
            amplitude=self.amplitude,
            offset=self.offset,
            outputLoad=self.outputLoad,
            inputChannel=self.inputChannel,
            outputChannel=self.outputChannel,
            inputProbe=self.inputProbe or ProbeRatio.x1,
            outputProbe=self.outputProbe or ProbeRatio.x1,
            settleTime=self.settleTime,
            averages=self.averages,
            autoScale=self.autoScale,
            hostAddress=self.host,
            tcpPort=self.tcpPort,
            limits=self.to_limits(self.outputLoad),
        )

    def skew_corrections(self) -> list[SkewCorrection]:
        """The skew table as SkewCorrection items, in stored order."""
        return [SkewCorrection(**{k: float(e[k]) for k in _SKEW_KEYS}) for e in self.skewTable]


def default_path() -> Path:
    """settings.json in the user config dir (%APPDATA%\\fra on Windows,
    $XDG_CONFIG_HOME/fra or ~/.config/fra elsewhere)."""
    if sys.platform == "win32" and os.environ.get("APPDATA"):
        base = Path(os.environ["APPDATA"])
    elif os.environ.get("XDG_CONFIG_HOME"):
        base = Path(os.environ["XDG_CONFIG_HOME"])
    else:
        base = Path(os.path.expanduser("~")) / ".config"
    return base / "fra" / "settings.json"


def load(path: Path | str | None = None) -> Settings:
    """Read settings; a missing file gives the defaults. Raises ValueError on
    an unknown key, a value of the wrong type, an unknown enum name or an
    integer out of range (tcpPort 1..65535, retryLimit at least 0, counts and
    channel numbers at least 1), and when the stored sweep setup breaks a
    SweepConfig rule (startBelowStop, countsAtLeastOne, settleNotNegative,
    channelsDiffer; FRA-SWP-06); the message names the rule. A partial setup
    is fine: the rules hold for the values that are set."""
    p = Path(path) if path is not None else default_path()
    if not p.exists():
        return Settings()
    data = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{p}: settings must be a JSON object")
    hints = typing.get_type_hints(Settings)
    known = {f.name for f in dataclasses.fields(Settings)}
    unknown = sorted(set(data) - known)
    if unknown:
        raise ValueError(f"{p}: unknown settings {unknown}")
    values: dict[str, typing.Any] = {name: _decode(name, value, hints[name]) for name, value in data.items()}
    settings = Settings(**values)
    try:
        settings.to_sweep_config()
    except ValueError as exc:
        raise ValueError(f"{p}: {exc}") from exc
    return settings


def save(settings: Settings, path: Path | str | None = None) -> None:
    """Write settings as JSON (atomic replace; parent dirs created)."""
    p = Path(path) if path is not None else default_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    data = {k: (v.name if isinstance(v, (OutputLoad, ProbeRatio)) else v)
            for k, v in dataclasses.asdict(settings).items()}
    tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, p)


def _is_num(v: object) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _decode(name: str, value: object, hint: object) -> object:
    """Check one JSON value against its setting and return the stored value."""
    if name == "skewTable":
        ok = isinstance(value, list) and all(
            isinstance(e, dict) and set(e) == set(_SKEW_KEYS) and all(_is_num(e[k]) for k in _SKEW_KEYS)
            for e in value
        )
    elif value is None:
        return None
    elif name in _ENUMS:
        enum_cls = _ENUMS[name]
        if not isinstance(value, str) or value not in enum_cls.__members__:
            raise ValueError(f"setting {name}: unknown value {value!r}")
        return enum_cls[value]
    else:
        args = typing.get_args(hint)
        if bool in args:
            ok = isinstance(value, bool)
        elif float in args:
            ok = _is_num(value)
        elif int in args:
            ok = isinstance(value, int) and not isinstance(value, bool)
            if ok and isinstance(value, int) and name in _INT_MIN:
                high = _TCP_PORT_MAX if name == "tcpPort" else None
                if value < _INT_MIN[name] or (high is not None and value > high):
                    raise ValueError(f"setting {name}: {value} out of range")
        else:
            ok = isinstance(value, str)
    if not ok:
        raise ValueError(f"setting {name}: bad value {value!r}")
    return value
