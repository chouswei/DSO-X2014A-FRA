"""An unexpected (non-LinkError) exception on the sweep worker thread must end in safe state.

FRA-SYS-04: a sweep that ends for any reason leaves the WaveGen output off. FRA-SAFE-01: the
output is switched off on any fault. The exceptions are injected through the public seams of the
rig: the acquirer script, the result store (PointPort) and the wavegen factory. After the fault the
worker must still answer (report a state, accept a command) and shut down honestly.
"""
from __future__ import annotations

from typing import Any

from fra.contracts import AcquireRequest, MeasurementPoint, SweepCommandCode, SweepStateName

from .helpers import cmd, rig, switch_output_on

ST = SweepStateName
WAIT = 10.0


def _assert_safe_and_alive(r: Any) -> None:
    assert r.wait_state(ST.failed, timeout=WAIT), f"not failed: {r.statuses[-3:]!r}"
    assert r.wait_for(lambda: not r.sim.output_is_on(), timeout=WAIT), "WaveGen output still on"
    assert r.last is not None and r.last.stateName is ST.failed  # not stuck on sweeping
    assert r.worker._thread.is_alive(), "the worker thread died"  # noqa: SLF001
    n = len(r.statuses)
    r.post(cmd(SweepCommandCode.requestDisconnect))  # the worker still takes commands
    assert r.wait_state(ST.idle, since=n, timeout=WAIT)
    assert r.stop_worker() is True


def test_fra_sys_04_an_unexpected_exception_inside_a_running_sweep_switches_the_output_off() -> None:
    def script(i: int, request: AcquireRequest) -> str | None:
        if i == 2:  # the output is on, mid sweep
            raise RuntimeError("injected acquirer bug")
        return None

    with rig(script=script) as r:
        r.connect()
        r.post(cmd(SweepCommandCode.requestStart))
        _assert_safe_and_alive(r)
        assert r.acquirer.calls[2].output_on  # the exception hit with the output on


def test_fra_sys_04_an_exception_in_the_result_store_mid_sweep_switches_the_output_off() -> None:
    with rig() as r:
        def hook(point: MeasurementPoint) -> None:
            if len(r.sink.points) == 2:
                raise RuntimeError("injected store bug")

        r.sink.hook = hook
        r.connect()
        r.post(cmd(SweepCommandCode.requestStart))
        _assert_safe_and_alive(r)


def test_fra_safe_01_an_unexpected_exception_in_a_command_handler_switches_the_output_off() -> None:
    def broken_wavegen(service: Any, limits: Any) -> Any:
        raise RuntimeError("injected wavegen factory bug")

    with rig(wavegen_factory=broken_wavegen) as r:
        r.connect()
        switch_output_on(r.sim)  # an earlier session left the output on; the command then raises
        r.post(cmd(SweepCommandCode.requestStart))
        _assert_safe_and_alive(r)
