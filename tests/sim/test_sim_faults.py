"""T3: fault injection the link worker must handle: delay, no reply, dropped socket, error, clip."""
from __future__ import annotations

import time

import pytest

from tests.sim.helpers import RawClient, cmd, decode_block, error_queue, make_sim, running, stimulate


def test_reply_delay_over_tcp() -> None:
    with running() as sim:
        sim.inject_delay("operationComplete", 0.4)
        c = RawClient(sim.host, sim.port, timeout=3.0)
        t0 = time.monotonic()
        assert c.query("*OPC?") == "1"
        assert time.monotonic() - t0 >= 0.35
        t0 = time.monotonic()
        assert c.query("*OPC?") == "1"  # one shot: the next reply is prompt
        assert time.monotonic() - t0 < 0.3
        c.close()


def test_delay_in_process_blocks_the_caller() -> None:
    sim = make_sim()
    sim.inject_delay("identify", 0.3)
    t0 = time.monotonic()
    sim.query(cmd("identify"))
    assert time.monotonic() - t0 >= 0.25


def test_no_reply_leaves_a_raw_client_waiting_and_the_link_usable() -> None:
    with running() as sim:
        sim.inject_no_reply("identify")
        c = RawClient(sim.host, sim.port, timeout=0.5)
        c.send("*IDN?")
        with pytest.raises(TimeoutError):  # socket.timeout is TimeoutError
            c.readline()
        assert c.query("*OPC?") == "1"
        c.close()


def test_no_reply_in_process_raises_timeout() -> None:
    sim = make_sim()
    sim.inject_no_reply("identify")
    with pytest.raises(TimeoutError):
        sim.query(cmd("identify"))
    assert sim.query(cmd("identify")) != ""


def test_dropped_connection_closes_the_socket_and_the_server_keeps_serving() -> None:
    with running() as sim:
        sim.inject_drop_connection("waveformData")
        c = RawClient(sim.host, sim.port)
        c.send(cmd("digitize", ch_a=1, ch_b=2))
        c.send(cmd("waveformData"))
        with pytest.raises(ConnectionError):
            c.read_block()
        c.close()
        c2 = RawClient(sim.host, sim.port)
        assert c2.query("*OPC?") == "1"
        c2.close()


def test_dropped_connection_in_process_raises_connection_error() -> None:
    sim = make_sim()
    sim.inject_drop_connection("operationComplete")
    with pytest.raises(ConnectionError):
        sim.query(cmd("operationComplete"))


def test_faults_are_one_shot_by_default_and_repeatable_with_times() -> None:
    sim = make_sim()
    sim.inject_no_reply("operationComplete", times=2)
    for _ in range(2):
        with pytest.raises(TimeoutError):
            sim.query(cmd("operationComplete"))
    assert sim.query(cmd("operationComplete")) == "1"
    sim.inject_no_reply("operationComplete", times=None)
    for _ in range(3):
        with pytest.raises(TimeoutError):
            sim.query(cmd("operationComplete"))


def test_injected_scpi_error_does_not_apply_the_command_and_queues_the_error() -> None:
    sim = make_sim()
    sim.inject_error("wgenFrequencySet", code=-222, message="Data out of range")
    before = sim.wgen.frequency_hz
    sim.write(cmd("wgenFrequencySet", frequency=7777.0))
    assert sim.wgen.frequency_hz == before
    assert error_queue(sim) == ['-222,"Data out of range"']
    sim.write(cmd("wgenFrequencySet", frequency=7777.0))  # one shot: now it works
    assert sim.wgen.frequency_hz == 7777.0


def test_injected_error_default_code() -> None:
    sim = make_sim()
    sim.inject_error("wgenOutputSet")
    sim.write(cmd("wgenOutputSet", state="ON"))
    assert error_queue(sim) == ['-200,"Execution error"']
    assert not sim.output_is_on()


def test_the_output_off_command_can_be_dropped_alone() -> None:
    sim = make_sim()
    sim.write(cmd("wgenOutputSet", state="ON"))
    sim.inject_ignore_output_off(times=None)
    sim.write(cmd("wgenOutputSet", state="OFF"))
    assert sim.output_is_on() is True, "output stays on: the safe-stop failure case"
    assert error_queue(sim) == [], "the drop is silent"
    off = cmd("wgenOutputSet", state="OFF")
    assert error_queue(sim) == []
    # the error-queue reads are logged too, so OFF is no longer last: it is the last
    # state-changing command, i.e. the last entry before the first :SYSTem:ERRor? read
    log = list(sim.command_log)
    assert off in log, "but the command is logged"
    first_read = log.index(cmd("errorQuery"))
    assert log[first_read - 1] == off
    assert sim.output_is_on() is True, "still on after the error-queue reads"
    sim.write(cmd("wgenOutputSet", state="ON"))  # only the off command is dropped
    assert sim.output_is_on() is True


def test_dropping_output_off_is_one_shot_by_default() -> None:
    sim = make_sim()
    sim.write(cmd("wgenOutputSet", state="ON"))
    sim.inject_ignore_output_off()
    sim.write(cmd("wgenOutputSet", state="OFF"))
    assert sim.output_is_on()
    sim.write(cmd("wgenOutputSet", state="OFF"))
    assert not sim.output_is_on()


def test_a_clipped_record_uses_codes_1_and_255() -> None:
    """FRA-ACQ-06 (rewrite of test_a_clipped_record_can_be_forced_on_one_channel): codes 1 and 255."""
    sim = make_sim()
    sim.inject_clip_record(2)
    stimulate(sim, 1000.0, vpp=1.0, scale=2.0)  # scale far too big for clipping on its own
    sim.write(cmd("waveformSource", channel=1))
    d1 = decode_block(sim.query_block(cmd("waveformData")))
    sim.write(cmd("waveformSource", channel=2))
    d2 = decode_block(sim.query_block(cmd("waveformData")))
    assert 1 < min(d1) and max(d1) < 255
    assert 0 not in d2 and 1 in d2 and 255 in d2
    assert sum(1 for b in d2 if b in (1, 255)) > 20
    sim.write(cmd("digitize", ch_a=1, ch_b=2))  # one shot: the next record is clean
    sim.write(cmd("waveformSource", channel=2))
    d2b = decode_block(sim.query_block(cmd("waveformData")))
    assert sum(1 for b in d2b if b in (0, 1, 255)) == 0


def _record(sim, channel: int) -> bytes:  # type: ignore[no-untyped-def]
    sim.write(cmd("waveformSource", channel=channel))
    return decode_block(sim.query_block(cmd("waveformData")))


def test_a_hole_record_can_be_forced_on_one_channel() -> None:
    """FRA-ACQ-05: new ``SimInstrument.inject_hole_record(channel, times=1)``; the record of that
    channel holds byte 0 samples (holes), the other channel none; one shot by default."""
    sim = make_sim()
    sim.inject_hole_record(2, times=2)
    for _ in range(2):
        stimulate(sim, 1000.0, vpp=1.0, scale=0.3)
        assert 0 not in _record(sim, 1)
        d2 = _record(sim, 2)
        assert 0 in d2 and sum(1 for b in d2 if b == 0) >= 1
    stimulate(sim, 1000.0, vpp=1.0, scale=0.3)  # consumed after two records: clean again
    assert 0 not in _record(sim, 2)
    assert error_queue(sim) == []


def test_inject_hole_record_refuses_an_unknown_channel() -> None:
    with pytest.raises(ValueError):
        make_sim().inject_hole_record(3)


def test_inject_unknown_command_id_is_refused() -> None:
    sim = make_sim()
    with pytest.raises(ValueError):
        sim.inject_delay("noSuchCommand", 0.1)
