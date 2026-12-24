"""T3: the localhost TCP server and the shared running_sim fixture."""
from __future__ import annotations

import socket
import threading

import pytest

from tests.sim.helpers import RawClient, cmd, decode_block, error_queue, fit_sine, running, stimulate


def test_running_sim_exposes_host_port_and_serves_scpi() -> None:
    with running() as sim:
        assert sim.host == "127.0.0.1"
        assert isinstance(sim.port, int) and sim.port > 0
        c = RawClient(sim.host, sim.port)
        assert "DSO-X 2014A" in c.query("*IDN?")
        assert c.query("*OPC?") == "1"
        c.close()


def test_set_commands_send_no_reply_and_replies_keep_order() -> None:
    with running() as sim:
        c = RawClient(sim.host, sim.port)
        c.send(cmd("wgenFrequencySet", frequency=1500.0))
        c.send(cmd("wgenOutputSet", state="ON"))
        c.send(cmd("wgenFrequencyQuery"))
        c.send(cmd("operationComplete"))
        assert float(c.readline()) == 1500.0
        assert c.readline() == "1"
        assert sim.output_is_on()
        assert sim.command_ids == ["wgenFrequencySet", "wgenOutputSet",
                                                "wgenFrequencyQuery", "operationComplete"]
        c.close()


def test_crlf_terminated_commands_are_accepted() -> None:
    with running() as sim:
        c = RawClient(sim.host, sim.port)
        c.send("*OPC?", eol="\r\n")
        assert c.readline() == "1"
        c.close()


def test_block_reply_is_read_by_its_length_and_matches_the_in_process_samples() -> None:
    # A 4 Vpp, 1 kHz sine at 0.3 V/div swings the 8 bit record through every code, 0x0A
    # included, so the framing case is reached through the stimulus alone (seeded noise).
    with running(noise_vrms=0.05, seed=5) as sim:
        stimulate(sim, 1000.0, vpp=4.0, scale=0.3)
        c = RawClient(sim.host, sim.port)
        c.send(cmd("waveformSource", channel=1))
        c.send(cmd("waveformData"))
        raw = c.read_block()
        payload = decode_block(raw)
        assert len(payload) == 1000
        assert b"\n" in payload, "no 0x0A sample in the record; the framing case went untested"
        sim.write(cmd("waveformSource", channel=1))
        assert payload == decode_block(sim.query_block(cmd("waveformData")))
        assert c.query("*OPC?") == "1", "stream stays in step after a block containing 0x0A"
        c.close()


def test_tcp_and_in_process_paths_share_state() -> None:
    with running() as sim:
        sim.write(cmd("wgenOutputSet", state="ON"))
        c = RawClient(sim.host, sim.port)
        assert c.query(cmd("wgenOutputQuery")) == "1"
        c.send(cmd("wgenOutputSet", state="OFF"))
        assert c.query("*OPC?") == "1"
        assert not sim.output_is_on()
        c.close()


def test_a_whole_acquisition_over_tcp_gives_the_known_bode_point() -> None:
    with running() as sim:
        stimulate(sim, 1591.549)
        c = RawClient(sim.host, sim.port)
        out = []
        for ch in (1, 2):
            c.send(cmd("waveformSource", channel=ch))
            pre = c.query(cmd("waveformPreamble")).split(",")
            c.send(cmd("waveformData"))
            data = decode_block(c.read_block())
            yinc, yorigin, yref = float(pre[7]), float(pre[8]), float(pre[9])
            out.append(fit_sine([(b - yref) * yinc + yorigin for b in data], float(pre[4]), 1591.549))
        import math
        assert 20 * math.log10(out[1][0] / out[0][0]) == pytest.approx(-3.01, abs=0.15)
        c.close()


def test_scpi_error_is_observable_by_a_raw_client() -> None:
    with running() as sim:
        c = RawClient(sim.host, sim.port)
        c.send(":NOT:ACOMMAND")
        assert c.query(cmd("errorQuery")) == '-113,"Undefined header"'
        assert c.query(cmd("errorQuery")) == '+0,"No error"'
        c.close()


def test_a_second_client_can_connect_after_the_first_left() -> None:
    with running() as sim:
        RawClient(sim.host, sim.port).close()
        c = RawClient(sim.host, sim.port)
        assert c.query("*OPC?") == "1"
        c.close()


def test_stop_joins_the_thread_and_closes_the_port() -> None:
    before = {t.ident for t in threading.enumerate()}
    with running() as sim:
        host, port = sim.host, sim.port
        c = RawClient(host, port)
        assert c.query("*OPC?") == "1"
    leaked = [t for t in threading.enumerate() if t.ident not in before]
    assert leaked == []
    with pytest.raises(OSError):
        socket.create_connection((host, port), timeout=0.5)
    with pytest.raises((ConnectionError, OSError)):
        c.query("*OPC?")


def test_running_sim_twice_in_one_run_leaves_nothing_behind() -> None:
    before = {t.ident for t in threading.enumerate()}
    ports = []
    for _ in range(2):
        with running() as sim:
            ports.append(sim.port)
            c = RawClient(sim.host, sim.port)
            assert c.query("*OPC?") == "1"
            c.close()
    assert [t for t in threading.enumerate() if t.ident not in before] == []
    for p in ports:
        with pytest.raises(OSError):
            socket.create_connection(("127.0.0.1", p), timeout=0.5)


def test_stop_with_a_client_still_connected_does_not_hang() -> None:
    with running() as sim:
        c = RawClient(sim.host, sim.port)
        assert c.query("*OPC?") == "1"
    c.close()  # leaving the with block must not wait for the client


def test_sim_is_usable_without_the_tcp_server() -> None:
    from tests.sim.helpers import make_sim

    sim = make_sim()
    sim.write(cmd("wgenOutputSet", state="ON"))
    assert sim.output_is_on()
    assert error_queue(sim) == []
