"""Route checks: contract items/enums/ports and the WorkerFacade queue/event contract."""
import dataclasses
import enum
import inspect

import pytest

from fra import contracts as c
from fra.contracts import worker
from tests.contracts.fake_worker import FakeWorker

ITEMS = ["ScpiCommand", "ScpiReply", "AnalogWave", "InstrumentLimits", "SweepConfig",
         "MeasurementPoint", "StimulusSetting", "OutputReply", "WaveformRecord", "CsvLayout",
         "AcquireRequest", "AcquireFault", "OpenRequest", "OpenReply", "CloseRequest",
         "LinkEvent", "SweepCommand", "SweepStatus", "ExportRequest", "ExportReply", "CliResult"]
ENUMS = ["SweepCommandCode", "SweepFault", "SweepStateName", "StartRefusal", "CommandResult",
         "AcquireResult", "ExportOutcome", "SelfCheckResult", "SetOutputResult", "OutputLoad",
         "LinkEventKind", "OpenResult", "AcquireFaultKind", "ProbeRatio", "CliCommand",
         "CliExitCode", "GuiDisplayState"]
PORTS = ["EthernetPort", "LinkService", "LinkControl", "LinkEventPort", "WaveGenPort",
         "AcquirePort", "ControlPort", "PointPort", "ExportPort"]


@pytest.mark.parametrize("name", ITEMS)
def test_item_exists_and_is_dataclass(name):
    assert dataclasses.is_dataclass(getattr(c, name))


@pytest.mark.parametrize("name", ENUMS)
def test_enum_exists(name):
    assert issubclass(getattr(c, name), enum.Enum)


def test_enum_values_from_desk():
    assert {m.name for m in c.ProbeRatio} == {"x1", "x10"}
    assert "samplingRefused" in {m.name for m in c.SweepFault}
    assert "samplingRefused" in {m.name for m in c.AcquireResult}
    assert "samplingRefused" in {m.name for m in c.AcquireFaultKind}
    assert "refusedLimitsUnset" in {m.name for m in c.StartRefusal}


@pytest.mark.parametrize("name", PORTS)
def test_ports_are_runtime_checkable_protocols(name):
    p = getattr(c, name)
    assert getattr(p, "_is_protocol", False) and getattr(p, "_is_runtime_protocol", False)
    class Empty: ...
    assert not isinstance(Empty(), p)


def _cfg(**kw):
    base = dict(startFrequency=10.0, stopFrequency=1000.0, pointsPerDecade=5, settleTime=0.0,
                inputChannel=1, outputChannel=2)
    base.update(kw)
    return c.SweepConfig(**base)


def test_sweepconfig_valid_and_rejections():
    _cfg()
    for bad in (dict(startFrequency=1000.0), dict(startFrequency=2000.0), dict(pointsPerDecade=0),
                dict(settleTime=-0.1), dict(outputChannel=1)):
        with pytest.raises(ValueError):
            _cfg(**bad)


def test_sweepconfig_probes_default_x1():
    cfg = _cfg()
    assert cfg.inputProbe == c.ProbeRatio.x1 and cfg.outputProbe == c.ProbeRatio.x1


def test_measurement_point_fields():
    names = {f.name for f in dataclasses.fields(c.MeasurementPoint)}
    assert {"valid", "clipped", "fitResidual", "actualFrequency"} <= names
    assert "actualFrequency" in {f.name for f in dataclasses.fields(c.WaveformRecord)}
    assert {"inputProbe", "outputProbe"} <= {f.name for f in dataclasses.fields(c.AcquireRequest)}


def test_instrument_limits_fields_optional_default_none():
    lim = c.InstrumentLimits()
    assert all(getattr(lim, f.name) is None for f in dataclasses.fields(lim))


def test_connected_linkevent_carries_optional_identification():
    names = {f.name: f for f in dataclasses.fields(c.LinkEvent)}
    assert "identification" in names
    ev = c.LinkEvent(kind=c.LinkEventKind.connected, identification="MAKER,MODEL,SN,1.0")
    assert ev.identification == "MAKER,MODEL,SN,1.0"
    assert c.LinkEvent(kind=c.LinkEventKind.connected).identification is None


def test_worker_facade_protocol_shape():
    wf = worker.WorkerFacade
    assert getattr(wf, "_is_runtime_protocol", False)
    for m in ("post_command", "drain_status", "drain_points", "start", "shutdown"):
        assert callable(getattr(wf, m)), m
    assert isinstance(FakeWorker(), wf)
    assert not isinstance(object(), wf)
    assert "timeout" in inspect.signature(wf.shutdown).parameters
