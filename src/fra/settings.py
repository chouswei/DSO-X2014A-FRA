"""Toolkit-free settings of the FRA app: one JSON file in the user config dir.

Every value is unset (None, or an empty skew table) by default, except tcpPort,
whose default is 5025 (owner decision D-PORT, desk InstrumentLink.tcpPort: to
be confirmed on the bench unit). The host has no default. The code ships no
hard-coded instrument limits: the desk @Source WaveGen limits are still
settings, and an unset limit refuses the start (FRA-SWP-14). The values the
owner has left open (T11 D-LIMITS) stay unset here until the owner sets them.

Units: Hz, V (peak-to-peak for the WaveGen amplitudes, peak for dutMaxInput and
inputAmplitudeFloor), s, ohm, F, dB, degrees. The skew table holds one entry
per frequency: {"frequency": Hz, "gainDb": dB, "phaseDeg": deg} (FRA-ANA-08).

Only T1 changes this module; the GUI edits values through it.
"""
from __future__ import annotations

import dataclasses
import json
import os
import sys
import typing
from dataclasses import dataclass, field
from pathlib import Path

from fra.contracts.enums import OutputLoad
from fra.contracts.items import InstrumentLimits, SkewCorrection

DEFAULT_TCP_PORT = 5025
_SKEW_KEYS = ("frequency", "gainDb", "phaseDeg")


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

    def to_limits(self, load: OutputLoad = OutputLoad.fiftyOhm) -> InstrumentLimits:
        """InstrumentLimits for the start check (FRA-SWP-07, FRA-SWP-14).
        The amplitude pair follows load: wavegenAmplitudeMin/Max for 50 ohm,
        the HighZ pair for high impedance. Unset values stay None."""
        high_z = load is OutputLoad.highImpedance
        return InstrumentLimits(
            waveGenAmplitudeMin=self.wavegenAmplitudeMinHighZ if high_z else self.wavegenAmplitudeMin,
            waveGenAmplitudeMax=self.wavegenAmplitudeMaxHighZ if high_z else self.wavegenAmplitudeMax,
            waveGenSineMin=self.wavegenSineMin,
            waveGenSineMax=self.wavegenSineMax,
            analogChannels=self.analogChannels,
            dutMaxInput=self.dutMaxInput,
            sourceImpedance=self.sourceImpedance,
            dutInputImpedance=self.dutInputImpedance,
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
    an unknown key or a value of the wrong type."""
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
    for name, value in data.items():
        _check_type(name, value, hints[name])
    return Settings(**data)


def save(settings: Settings, path: Path | str | None = None) -> None:
    """Write settings as JSON (atomic replace; parent dirs created)."""
    p = Path(path) if path is not None else default_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(dataclasses.asdict(settings), indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, p)


def _is_num(v: object) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _check_type(name: str, value: object, hint: object) -> None:
    if name == "skewTable":
        ok = isinstance(value, list) and all(
            isinstance(e, dict) and set(e) == set(_SKEW_KEYS) and all(_is_num(e[k]) for k in _SKEW_KEYS)
            for e in value
        )
    elif value is None:
        ok = True
    else:
        args = typing.get_args(hint)
        if float in args:
            ok = _is_num(value)
        elif int in args:
            ok = isinstance(value, int) and not isinstance(value, bool)
        else:
            ok = isinstance(value, str)
    if not ok:
        raise ValueError(f"setting {name}: bad value {value!r}")
