"""Desk d6f6a7f: route checks for the contract shapes, written red first."""
import ast
import dataclasses
import inspect
import pathlib
import re
import tomllib
import typing

import pytest

from fra import contracts as c
from fra.contracts import ports, worker
from tests.contracts.fake_worker import FakeWorker

ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC = ROOT / "src" / "fra"


def _fields(cls):
    return {f.name for f in dataclasses.fields(cls)}


# --- FRA-LINK-09: ScpiReply carries text or an IEEE 488.2 block -------------------------------

def test_scpi_reply_has_text_and_data_fields():
    assert {"text", "data", "ok"} <= _fields(c.ScpiReply)


def test_scpi_reply_text_kind():
    r = c.ScpiReply(text="MAKER,MODEL,SN,1.0", ok=True)
    assert r.text == "MAKER,MODEL,SN,1.0" and r.data is None


def test_scpi_reply_block_kind():
    payload = b"\x01\x02\x03\x04"  # block data only, no IEEE 488.2 header (FRA-LINK-09)
    r = c.ScpiReply(data=payload, ok=True)
    assert r.data == payload and r.text is None


def test_scpi_reply_refuses_neither_and_both():
    with pytest.raises(ValueError):
        c.ScpiReply(ok=True)
    with pytest.raises(ValueError):
        c.ScpiReply(text="x", data=b"\x01", ok=True)


# --- FRA-STIM-08: actualFrequency on the four items ---------------------------------------------

@pytest.mark.parametrize("name", ["MeasurementPoint", "WaveformRecord", "OutputReply", "AcquireRequest"])
def test_actual_frequency_on_item(name):
    assert "actualFrequency" in _fields(getattr(c, name))


def test_output_reply_actual_frequency_is_optional():
    r = c.OutputReply(result=c.SetOutputResult.applied)
    assert r.actualFrequency is None
    assert c.OutputReply(result=c.SetOutputResult.applied, actualFrequency=1000.5).actualFrequency == 1000.5


def test_acquire_request_carries_actual_frequency_forward():
    req = c.AcquireRequest(inputChannel=1, outputChannel=2, inputProbe=c.ProbeRatio.x1,
                           outputProbe=c.ProbeRatio.x10, frequency=1000.0, averages=2, autoScale=False,
                           actualFrequency=999.9)
    assert req.actualFrequency == 999.9
    assert dataclasses.fields(c.AcquireRequest)  # frequency stays the requested one
    assert req.frequency == 1000.0


# --- FRA-ACQ-11: probe ratio defaults ---------------------------------------------------------------

def test_sweep_config_probe_fields_default_x1():
    d = {f.name: f.default for f in dataclasses.fields(c.SweepConfig)}
    assert d["inputProbe"] is c.ProbeRatio.x1 and d["outputProbe"] is c.ProbeRatio.x1


# --- LinkEvent.identification (desk, connected event only) -------------------------------------------

def test_link_event_identification_is_optional_str():
    hints = typing.get_type_hints(c.LinkEvent)
    assert hints["identification"] == typing.Optional[str]


# --- facade: SweepCommand | SweepConfig, semantics written down, shutdown result ------------------------

def test_post_command_takes_command_or_config():
    hint = typing.get_type_hints(worker.WorkerFacade.post_command)["cmd"]
    assert set(typing.get_args(hint)) == {c.SweepCommand, c.SweepConfig}


def test_shutdown_returns_a_result_not_none():
    """FRA-SWP-19: a join timeout must be visible."""
    ret = typing.get_type_hints(worker.WorkerFacade.shutdown)["return"]
    assert ret is not type(None) and ret is not None


def _cfg(**kw):
    base = dict(startFrequency=10.0, stopFrequency=1000.0, pointsPerDecade=5, settleTime=0.0,
                inputChannel=1, outputChannel=2,
                hostAddress="host.example", tcpPort=5025)
    base.update(kw)
    return c.SweepConfig(**base)


def _errors(events):
    return [e for e in events if isinstance(e, c.LinkEvent) and e.kind is c.LinkEventKind.error]


def _cmd(code):
    return c.SweepCommand(code=code)


def test_fake_worker_is_a_worker_facade():
    assert isinstance(FakeWorker(), worker.WorkerFacade)


def test_swp_15_setup_while_running_refused_and_sweep_unchanged():
    w = FakeWorker()
    first, second = _cfg(pointsPerDecade=5), _cfg(pointsPerDecade=9)
    w.post_command(first)
    w.post_command(_cmd(c.SweepCommandCode.requestStart))
    w.drain_status()
    assert w.sweeping
    w.post_command(second)
    errs = _errors(w.drain_status())
    assert len(errs) == 1 and errs[0].detail
    assert w.running_config is first and w.accepted is first


def test_swp_16_start_uses_last_accepted_setup():
    w = FakeWorker()
    w.post_command(_cfg(pointsPerDecade=5))
    last = _cfg(pointsPerDecade=7)
    w.post_command(last)
    w.post_command(_cmd(c.SweepCommandCode.requestStart))
    assert w.running_config is last
    assert not _errors(w.drain_status())


def test_swp_16_start_refused_when_no_setup_ever_accepted():
    w = FakeWorker()
    w.post_command(_cmd(c.SweepCommandCode.requestStart))
    errs = _errors(w.drain_status())
    assert len(errs) == 1 and errs[0].detail
    assert not w.sweeping


def test_swp_17_connect_refused_without_accepted_setup_with_host_and_port():
    w = FakeWorker()
    w.post_command(_cmd(c.SweepCommandCode.requestConnect))
    assert len(_errors(w.drain_status())) == 1
    w.post_command(_cfg(hostAddress=None, tcpPort=None))
    w.post_command(_cmd(c.SweepCommandCode.requestConnect))
    assert len(_errors(w.drain_status())) == 1 and not w.connected
    w.post_command(_cfg())
    w.post_command(_cmd(c.SweepCommandCode.requestConnect))
    events = w.drain_status()
    assert not _errors(events) and w.connected
    assert events[0].kind is c.LinkEventKind.connected and events[0].identification


def test_swp_18_drains_return_queued_items_after_shutdown():
    w = FakeWorker()
    w.post_command(_cfg())
    w.post_command(_cmd(c.SweepCommandCode.requestStart))
    w.produce_point(c.MeasurementPoint(frequency=10.0, gainDb=0.0, phaseDeg=0.0, vinAmpl=1.0, voutAmpl=1.0))
    assert w.shutdown() is True
    assert len(w.drain_points()) == 1
    statuses = w.drain_status()
    assert any(isinstance(s, c.SweepStatus) for s in statuses)
    assert w.drain_status() == [] and w.drain_points() == []


def test_swp_19_shutdown_returns_bool_false_on_timeout_and_is_idempotent():
    hung = FakeWorker(hang_on_shutdown=True)
    assert hung.shutdown(timeout=0.1) is False
    assert hung.shutdown(timeout=0.1) is False
    assert hung.shutdown() is True  # an unbounded wait ends the worker
    ok = FakeWorker()
    assert ok.shutdown(timeout=1.0) is True
    assert ok.shutdown(timeout=1.0) is True
    assert ok.shutdown_calls == 2


def test_identification_not_described_as_code_side_extra():
    assert "code-side extra" not in inspect.getsource(worker)
    assert "code-side extra" not in inspect.getsource(c.items)


# --- nine ports: an isinstance fake of each, and a wrong object that fails -----------------------------

def _fake(port):
    methods = {n: (lambda self, *a, **k: None) for n, m in vars(port).items()
               if callable(m) and not n.startswith("_")}
    return type("Fake" + port.__name__, (), methods)()


@pytest.mark.parametrize("name", ["EthernetPort", "LinkService", "LinkControl", "LinkEventPort",
                                  "WaveGenPort", "AcquirePort", "ControlPort", "PointPort", "ExportPort"])
def test_port_fake_passes_isinstance_and_wrong_object_fails(name):
    port = getattr(ports, name)
    assert isinstance(_fake(port), port)
    assert not isinstance(object(), port)
    # a fake that lacks one method must fail
    partial = dict(vars(type(_fake(port))))
    names = [n for n in partial if not n.startswith("_")]
    assert names
    cls = type("Partial", (), {k: partial[k] for k in names[1:]})
    assert not isinstance(cls(), port)


def test_no_port_module_missing_from_contracts_namespace():
    for name in ("EthernetPort", "LinkService", "LinkControl", "LinkEventPort", "WaveGenPort",
                 "AcquirePort", "ControlPort", "PointPort", "ExportPort"):
        assert getattr(c, name) is getattr(ports, name)


def test_the_nine_ports_are_exactly_the_protocols_in_ports_module():
    protos = {n for n, o in vars(ports).items()
              if inspect.isclass(o) and getattr(o, "_is_protocol", False) and o.__module__ == ports.__name__
              and n != "Protocol"}
    assert protos == {"EthernetPort", "LinkService", "LinkControl", "LinkEventPort", "WaveGenPort",
                      "AcquirePort", "ControlPort", "PointPort", "ExportPort"}


# --- mypy strict covers fra.settings ---------------------------------------------------------------------

def test_mypy_strict_override_covers_settings():
    cfg = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    covered = set()
    for ov in cfg["tool"]["mypy"]["overrides"]:
        if ov.get("strict"):
            m = ov["module"]
            covered |= set([m] if isinstance(m, str) else m)
    assert "fra.settings" in covered
    assert "fra.contracts.*" in covered


# --- hygiene: no plan labels in public docstrings -----------------------------------------------------------

def test_no_plan_labels_in_src():
    pat = re.compile(r"\bT\d{1,2}\b|D-CLI|D-LIMITS")
    hits = [f"{p.relative_to(ROOT)}:{i}" for p in SRC.rglob("*.py")
            for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1) if pat.search(line)]
    assert not hits, hits


# --- facade module: import graph (no threads, sockets, files), replacing the 'open(' grep -----------------

BANNED_IMPORTS = {"threading", "socket", "queue", "subprocess", "asyncio", "multiprocessing",
                  "pathlib", "io", "os"}


def imported_roots(source: str) -> set[str]:
    roots = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            roots |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            roots.add(node.module.split(".")[0])
    return roots


def test_import_graph_check_bites():
    assert imported_roots("import threading\nfrom socket import socket") == {"threading", "socket"}


def test_worker_facade_import_graph_has_no_threads_or_io():
    assert not imported_roots(inspect.getsource(worker)) & BANNED_IMPORTS
