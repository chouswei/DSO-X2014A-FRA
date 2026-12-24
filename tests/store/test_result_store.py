"""Red-first checks for the result store (FRA-EXP-06).

PUBLIC API THE PERFORMER MUST IMPLEMENT
=======================================
module ``fra.store`` (package ``src/fra/store/``) exports ``ResultStore``:

* ``ResultStore()``                         empty, thread-safe (one lock).
* ``on_point(point: MeasurementPoint)``     PointPort (StorePoint); appends, in arrival order.
* ``clear() -> None``                       ClearResults; the sweep engine calls it at the start of every
                                            new sweep.
* ``snapshot() -> list[MeasurementPoint]``  SnapshotResults; a NEW list holding the stored points, in
                                            arrival order, in any state; later ingest or clear does not
                                            change a snapshot already returned, and changing the returned
                                            list does not change the store.
* ``__len__()``                             number of stored points.

Nothing in fra.store imports fra.analysis or any I/O module.
"""
from __future__ import annotations

import threading

from fra.contracts import MeasurementPoint, PointPort


def _store():
    from fra.store import ResultStore

    return ResultStore()


def _pt(i: int) -> MeasurementPoint:
    return MeasurementPoint(frequency=10.0 * (i + 1), gainDb=-float(i), phaseDeg=-float(i),
                            vinAmpl=0.5, voutAmpl=0.4)


def test_fra_exp_06_store_is_a_point_port():
    assert isinstance(_store(), PointPort)


def test_fra_exp_06_snapshot_returns_points_in_arrival_order():
    store = _store()
    pts = [_pt(i) for i in range(5)]
    for p in pts:
        store.on_point(p)
    assert store.snapshot() == pts
    assert len(store) == 5


def test_fra_exp_06_snapshot_is_a_copy_in_any_state():
    store = _store()
    assert store.snapshot() == []  # idle, nothing yet
    store.on_point(_pt(0))
    snap = store.snapshot()  # mid sweep
    snap.append(_pt(9))
    snap.clear()
    assert store.snapshot() == [_pt(0)]
    store.on_point(_pt(1))
    assert len(store.snapshot()) == 2  # still readable after more ingest (and after a link error)


def test_fra_exp_06_clear_at_sweep_start_leaves_no_points_of_the_first_sweep():
    store = _store()
    for i in range(4):
        store.on_point(_pt(i))
    first = store.snapshot()
    store.clear()  # start of the second sweep
    assert store.snapshot() == []
    store.on_point(_pt(7))
    assert store.snapshot() == [_pt(7)]
    assert len(first) == 4  # the earlier snapshot is untouched by the clear


def test_fra_exp_06_snapshot_not_mutated_by_threaded_ingest():
    store = _store()
    for i in range(10):
        store.on_point(_pt(i))
    snap = store.snapshot()
    before = list(snap)
    stop = threading.Event()

    def writer() -> None:
        i = 100
        while not stop.is_set():
            store.on_point(_pt(i))
            i += 1

    t = threading.Thread(target=writer)
    t.start()
    try:
        for _ in range(200):
            assert snap == before
            s2 = store.snapshot()
            assert s2[:10] == before  # prefix is stable, arrival order kept
    finally:
        stop.set()
        t.join()
    assert snap == before


def test_fra_exp_06_concurrent_ingest_loses_no_point():
    store = _store()

    def feed(base: int) -> None:
        for i in range(250):
            store.on_point(_pt(base + i))

    threads = [threading.Thread(target=feed, args=(k * 1000,)) for k in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(store) == 1000
    assert len(store.snapshot()) == 1000
