"""T1: every enum value and item attribute matches the desk name list.

Checked-in name list of FraModel::Items at desk dso-x2014a-fra@e23dc01.
CODE_EXTRAS are code-side additions not on the desk (owner follow-ups).
"""
import dataclasses

import pytest

from fra import contracts as c

DESK_ENUMS = {
    "SweepCommandCode": "requestConnect requestDisconnect requestStart requestStop requestReset requestConfigure requestAppExit",
    "SweepFault": "startRefused connectFailed linkError instrumentDisconnected acquisitionFailed clipping retryLimitReached commandTimeout pointTimeout samplingRefused",
    "SweepStateName": "idle connecting ready sweeping complete failed",
    "StartRefusal": "refusedBadSettings refusedInstrumentLimit refusedStimulusLimit refusedLimitsUnset refusedNotReady",
    "CommandResult": "applied refused linkDead timedOut",
    "AcquireResult": "acquired acquisitionFailed clipped linkDead timedOut samplingRefused",
    "ExportOutcome": "exported refusedNoPoints refusedPathInvalid refusedWriteFailed refusedFileExists",
    "SelfCheckResult": "pass fail notChecked",
    "SetOutputResult": "applied refused linkDead timedOut",
    "OutputLoad": "fiftyOhm highImpedance",
    "LinkEventKind": "connected failed error lost timedOut",
    "OpenResult": "opened refusedByHost timedOut invalidAddress",
    "AcquireFaultKind": "acquisitionFailed clipped samplingRefused",
    "ProbeRatio": "x1 x10",
    "CliCommand": "identify sweep selfCheck exportResults status",
    "CliExitCode": "success usageError connectionFailure sweepRefused aborted safeStopFailed",
    "GuiDisplayState": "disconnected connecting idle sweeping done",
}

DESK_ITEMS = {
    "ScpiCommand": "text expectsReply suppressTimeoutEvent",
    "ScpiReply": "text ok",
    "AnalogWave": "amplitude frequency",
    "InstrumentLimits": "waveGenAmplitudeMin waveGenAmplitudeMax waveGenSineMin waveGenSineMax analogChannels dutMaxInput sourceImpedance dutInputImpedance",
    "SweepConfig": "startFrequency stopFrequency pointsPerDecade amplitude offset outputLoad inputChannel outputChannel inputProbe outputProbe settleTime averages autoScale hostAddress tcpPort limits",
    "MeasurementPoint": "frequency gainDb phaseDeg vinAmpl voutAmpl clipped valid fitResidual",
    "StimulusSetting": "frequency amplitude offset outputLoad outputOn",
    "OutputReply": "result",
    "WaveformRecord": "channel sampleInterval pointCount yIncrement yOrigin samples",
    "CsvLayout": "headerRow headerNames delimiter decimalMark encoding lineEnding emptyForInvalid",
    "AcquireRequest": "inputChannel outputChannel inputProbe outputProbe frequency averages autoScale",
    "AcquireFault": "kind detail",
    "SkewCorrection": "frequency gainDb phaseDeg",
    "OpenRequest": "hostAddress tcpPort timeout",
    "OpenReply": "result",
    "CloseRequest": "orderly",
    "LinkEvent": "kind detail",
    "SweepCommand": "code",
    "SweepStatus": "stateName lastFault startRefusal lastWarning pointIndex pointCount outputStateUnknown",
    "CliResult": "command ok exitCode startRefusal lastFault outputStateUnknown selfCheckResult pointCount detail",
    "ExportRequest": "path overwriteConfirmed",
    "ExportReply": "result",
}

CODE_EXTRAS = {
    "LinkEvent": {"identification"},
    "WaveformRecord": {"actualFrequency"},
    "MeasurementPoint": {"actualFrequency"},
}


@pytest.mark.parametrize("name", sorted(DESK_ENUMS))
def test_enum_members_are_desk_names(name):
    assert [m.name for m in getattr(c, name)] == DESK_ENUMS[name].split()


@pytest.mark.parametrize("name", sorted(DESK_ITEMS))
def test_item_attributes_are_desk_names_plus_listed_extras(name):
    got = {f.name for f in dataclasses.fields(getattr(c, name))}
    assert got == set(DESK_ITEMS[name].split()) | CODE_EXTRAS.get(name, set())


def test_items_are_frozen():
    with pytest.raises(dataclasses.FrozenInstanceError):
        c.LinkEvent(kind=c.LinkEventKind.lost).detail = "x"  # type: ignore[misc]


def test_sweepconfig_desk_names_and_aliases():
    cfg = c.SweepConfig(startFrequency=10.0, stopFrequency=100.0, pointsPerDecade=3,
                        settleTime=0.0, inputChannel=1, outputChannel=2)
    assert cfg == c.SweepConfig(start=10.0, stop=100.0, points=3, settle=0.0, ch1=1, ch2=2)
    with pytest.raises(ValueError):
        c.SweepConfig(start=10.0, startFrequency=10.0)
    with pytest.raises(ValueError):
        c.SweepConfig(averages=0)
    assert c.SweepConfig().startFrequency is None  # unset values are unchecked


@pytest.mark.parametrize("bad", [dict(settle=float("nan")), dict(start=1.0, stop=float("inf")),
                                 dict(ch1=True, ch2=2), dict(points=2.5), dict(tcpPort=5025.0)])
def test_sweepconfig_refuses_non_finite_and_non_integer(bad):
    with pytest.raises(ValueError):
        c.SweepConfig(**bad)


def test_scpi_render_checks_params():
    from fra.contracts.scpi_table import SCPI_TABLE
    e = SCPI_TABLE["wgenFrequencySet"]
    assert e.render(frequency=1000.0) == ":WGEN:FREQuency 1000.0"
    with pytest.raises(ValueError):
        e.render()
    assert all(x.sim_defined or x.source for x in SCPI_TABLE.values())
