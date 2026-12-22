"""T1 route checks: the single SCPI command table."""
import dataclasses

from fra.contracts import scpi_table as t


def entries():
    tab = t.SCPI_TABLE
    return list(tab.values()) if isinstance(tab, dict) else list(tab)


def test_table_not_empty_and_unique_ids():
    es = entries()
    assert es
    ids = [e.id for e in es]
    assert len(ids) == len(set(ids))


def test_entry_shape():
    names = {f.name for f in dataclasses.fields(entries()[0])}
    assert {"id", "template", "reply_kind", "sim_defined"} <= names
    for e in entries():
        assert isinstance(e.template, str) and e.template
        assert isinstance(e.sim_defined, bool)


def test_has_identification_read():
    assert any(e.id == "identify" for e in entries())


def test_table_is_immutable():
    es = entries()
    try:
        es[0].template = "x"
    except (dataclasses.FrozenInstanceError, AttributeError):
        return
    raise AssertionError("entries must be frozen")
