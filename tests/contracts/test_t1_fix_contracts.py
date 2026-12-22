"""T1 fix round (desk d6f6a7f): route checks for the contract shapes, written red first."""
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
    payload = b"\x01\x02\x03\x04"  # block data only: the IEEE 488.2 header (#<n><length>) is not part of it (FRA-LINK-09)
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


def test_facade_docs_state_the_swp_15_to_19_semantics():
    text = inspect.getsource(worker).lower()
    assert "hostaddress" in text and "tcpport" in text  # SWP-17: host/port only inside a SweepConfig
    assert "after shutdown" in text or "after shut" in text  # SWP-18: drains valid after shutdown
    assert "refused" in text  # SWP-15: SweepConfig during a sweep refused
    assert "last accepted" in text  # SWP-16
    assert "outputstateunknown" in text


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
