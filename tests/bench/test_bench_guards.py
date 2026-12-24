"""Red-first tests for the bench guards FRA-CHK-10, FRA-CHK-11 and FRA-CHK-12.

Desk pin dso-x2014a-fra@656e544fbf84549a0aae184a60bebef59d905ad2 (saved fra-v08-bench-guards).
They extend the through-check tool (fra_bench.through_check, see test_through_check.py).

Interface fixed here for the implementer:
  FRA-CHK-10  each point in ``result.points`` has ``.error``: None for a normal point, else a text
              holding the reason, "clipped" (a sample at byte 0 or 255) or "too small" (fitted
              amplitude under 8 LSB). A run holding an error point has ``.passed`` False, and
              ``main`` returns 1 and prints the reason beside that frequency.
  FRA-CHK-11  before the first DIGitize the tool sends the scope setup; per frequency it sends
              :TIMebase:SCALe so that the screen (10 divisions) holds at least 2 cycles.
  FRA-CHK-12  after the output-off write the tool sends *OPC? or :SYSTem:ERRor? and reads the reply
              before it closes the transport; off stays the last state-changing write.
"""
from __future__ import annotations

import math

import pytest

from tests.bench.fake_scope import Event, FakeScope
from tests.bench.test_through_check import HOST, run_main, tc

FREQS = [100.0, 1000.0, 10000.0]


def error_of(point) -> str | None:
    return getattr(point, "error", "<no error attribute>")


# ---------------------------------------------------------------------------------------------
# FRA-CHK-10: clip and small-signal guard
# ---------------------------------------------------------------------------------------------
# SCOPEFIX-3 (red-first). Module src/fra_bench/through_check.py must implement, with these exact strings:
#   * constants HOLE_CODE = 0, CLIP_LOW_CODE = 1, CLIP_HIGH_CODE = 255 (replace ADC_RAIL_LOW/HIGH);
#   * reason order for an error point (FRA-CHK-10): "hole" (a byte-0 sample), then "clipped" (code 1 or
#     255), then "too small" (fitted amplitude under MIN_AMPLITUDE_LSB = 8, provisional);
#   * a zero CH1 amplitude is a "too small" error point, never a ProtocolError;
#   * _setup sends CMD_ACQUIRE_TYPE = ":ACQuire:TYPE NORMal" and CMD_WAVEFORM_UNSIGNED =
#     ":WAVeform:UNSigned ON" before the first digitize, and never AVERage or HRESolution (FRA-CHK-11).
# The fake (tests/bench/fake_scope.py) gained ``hole={freq: channel}`` and ``flat=(channels,)``.
@pytest.mark.parametrize("byte", [1, 255])
@pytest.mark.parametrize("channel", [1, 2])
def test_fra_chk_10_clip_codes_1_and_255_give_a_clipped_error_point(byte, channel):
    scope = FakeScope(rail={1000.0: (channel, byte)})
    res = tc().run_through_check(scope, FREQS)
    assert [error_of(p) is None for p in res.points] == [True, False, True]
    reason = error_of(res.points[1])
    assert reason == "clipped"
    assert res.passed is False


@pytest.mark.parametrize("channel", [1, 2])
def test_fra_chk_10_byte_zero_gives_a_hole_error_point(channel):
    scope = FakeScope(rail={1000.0: (channel, 0)})
    res = tc().run_through_check(scope, FREQS)
    assert [error_of(p) is None for p in res.points] == [True, False, True]
    assert error_of(res.points[1]) == "hole"
    assert res.passed is False


def test_fra_chk_10_reason_order_is_hole_then_clipped_then_too_small():
    # a hole and a clipped sample and a small fit together: hole wins
    both = FakeScope(rail={1000.0: (1, 255)}, hole={1000.0: 1}, lsb_v=0.125)
    assert error_of(tc().run_through_check(both, [1000.0]).points[0]) == "hole"
    # a hole on CH2 and a clipped sample on CH1: hole still wins
    split = FakeScope(rail={1000.0: (1, 255)}, hole={1000.0: 2})
    assert error_of(tc().run_through_check(split, [1000.0]).points[0]) == "hole"
    # clipped and small: clipped wins
    clipped_small = FakeScope(rail={1000.0: (1, 255)}, lsb_v=0.125)
    assert error_of(tc().run_through_check(clipped_small, [1000.0]).points[0]) == "clipped"


@pytest.mark.parametrize("byte", [2, 254])
def test_fra_chk_10_codes_next_to_the_rails_are_not_clipped(byte):
    scope = FakeScope(rail={1000.0: (1, byte)})
    res = tc().run_through_check(scope, [1000.0])
    assert error_of(res.points[0]) is None


def test_fra_chk_10_zero_ch1_amplitude_is_a_too_small_error_point():
    scope = FakeScope(flat=(1,))
    res = tc().run_through_check(scope, [1000.0])  # must not raise ProtocolError
    assert error_of(res.points[0]) == "too small"
    assert res.passed is False


def test_fra_chk_10_tiny_amplitude_gives_a_too_small_error_point():
    # 0.5 V peak at 0.125 V per count is 4 LSB, under the 8 LSB minimum
    scope = FakeScope(lsb_v=0.125)
    res = tc().run_through_check(scope, [1000.0])
    reason = error_of(res.points[0])
    assert isinstance(reason, str) and "small" in reason.lower()
    assert res.passed is False


def test_fra_chk_10_a_clean_record_gives_a_normal_point():
    # 40 LSB peak: well above the minimum, no rail sample
    scope = FakeScope(lsb_v=0.0125)
    res = tc().run_through_check(scope, FREQS)
    assert all(error_of(p) is None for p in res.points)
    assert res.passed is True
    assert all(math.isclose(p.gain_db, 0.0, abs_tol=0.05) for p in res.points)


def test_fra_chk_10_main_never_reports_pass_with_an_error_point(capsys):
    scope = FakeScope(rail={1000.0: (2, 255)})
    rc = run_main([HOST, "--frequencies", "100,1000,10000"], scope)
    assert rc == 1
    out = capsys.readouterr().out
    assert "THROUGH CHECK PASS" not in out
    assert "clip" in out.lower() and "ERROR" in out.upper()


def test_fra_chk_10_an_error_point_does_not_hide_a_good_verdict_elsewhere():
    # the other points are judged normally: the good ones still pass on their own
    scope = FakeScope(rail={100.0: (1, 0)})
    res = tc().run_through_check(scope, FREQS)
    assert res.points[0].passed is False
    assert res.points[1].passed and res.points[2].passed


# ---------------------------------------------------------------------------------------------
# FRA-CHK-11: scope setup before the first point
# ---------------------------------------------------------------------------------------------
def before_first_point(scope: FakeScope) -> list[Event]:
    out: list[Event] = []
    for e in scope.events:
        if e.id == "digitize":
            return out
        out.append(e)
    raise AssertionError("no digitize sent")


def sent(scope: FakeScope, cid: str) -> list[Event]:
    return [e for e in before_first_point(scope) if e.id == cid]


def sent_all(scope: FakeScope, cid: str) -> list[Event]:
    return [e for e in scope.events if e.id == cid]


def run_setup(amplitude: float = 1.0) -> FakeScope:
    scope = FakeScope()
    tc().run_through_check(scope, FREQS, amplitude=amplitude)
    return scope


def test_fra_chk_11_sets_acquire_type_normal_and_unsigned_on_before_the_first_digitize():
    scope = run_setup()
    wanted = (("acquireTypeSet", ":ACQuire:TYPE NORMal"), ("waveformUnsignedSet", ":WAVeform:UNSigned ON"))
    for cid, text in wanted:
        got = sent(scope, cid)
        assert len(got) == 1 and got[0].text == text, cid
        assert got[0].kind == "write"


def test_fra_chk_11_never_sends_average_or_hresolution():
    scope = run_setup()
    for e in scope.events:
        assert "AVER" not in e.text.upper() and "HRES" not in e.text.upper(), e.text


@pytest.mark.parametrize("channel", ["1", "2"])
def test_fra_chk_11_probe_coupling_offset_on_both_channels(channel):
    scope = run_setup()
    probe = [e for e in sent(scope, "channelProbeSet") if e.params["channel"] == channel]
    assert probe and all(float(e.params["ratio"]) == 1.0 for e in probe)
    coupling = [e for e in sent(scope, "channelCouplingSet") if e.params["channel"] == channel]
    assert coupling and coupling[-1].params["mode"].upper() == "DC"
    offset = [e for e in sent(scope, "channelOffsetSet") if e.params["channel"] == channel]
    assert offset and float(offset[-1].params["offset"]) == 0.0


@pytest.mark.parametrize("amplitude", [1.0, 0.5, 2.0])
@pytest.mark.parametrize("channel", ["1", "2"])
def test_fra_chk_11_vertical_scale_is_the_amplitude_over_five(amplitude, channel):
    scope = run_setup(amplitude)
    scale = [e for e in sent(scope, "channelScaleSet") if e.params["channel"] == channel]
    assert scale and math.isclose(float(scale[-1].params["scale"]), amplitude / 5.0, rel_tol=1e-9)


def test_fra_chk_11_wavegen_sine_high_z_offset_zero():
    scope = run_setup()
    assert sent(scope, "wgenFunctionSine")
    load = sent(scope, "wgenLoadSet")
    assert load and load[-1].params["load"].upper().startswith("ONEM")
    off = sent(scope, "wgenOffsetSet")
    assert off and float(off[-1].params["offset"]) == 0.0


def test_fra_chk_11_trigger_edge_mode_on_channel_1():
    scope = run_setup()
    mode = sent(scope, "triggerModeSet")
    assert mode and mode[-1].params["mode"].upper() == "EDGE"
    src = sent(scope, "triggerEdgeSourceSet")
    assert src and src[-1].params["source"].upper() in ("CHANNEL1", "CHAN1")


def test_fra_chk_11_waveform_transfer_byte_normal_1000_points():
    scope = run_setup()
    assert sent(scope, "waveformFormatByte")
    mode = sent(scope, "waveformPointsMode")
    assert mode and mode[-1].params["mode"].upper() in ("NORMAL", "NORM")
    points = sent(scope, "waveformPoints")
    assert points and int(float(points[-1].params["count"])) == 1000


def test_fra_chk_11_time_scale_gives_at_least_two_cycles_for_each_frequency():
    scope = run_setup()
    scale = freq = None
    seen = 0
    for e in scope.events:
        if e.id == "wgenFrequencySet":
            freq = float(e.params["frequency"])
        elif e.id == "timebaseScaleSet":
            scale = float(e.params["scale"])
        elif e.id == "digitize":
            assert scale is not None and freq is not None, "digitize without a time scale"
            assert 10 * scale * freq >= 2.0 - 1e-9, (freq, scale)
            seen += 1
    assert seen == len(FREQS)


def test_fra_chk_11_time_scale_is_set_again_for_each_frequency():
    scope = run_setup()
    scales = {float(e.params["scale"]) for e in scope.events if e.id == "timebaseScaleSet"}
    assert len(scales) >= len(FREQS)


def test_fra_chk_11_provisional_five_cycles():
    scope = run_setup()
    assert sent_all(scope, "timebaseScaleSet"), "no time scale sent"
    freq = None
    for e in scope.events:
        if e.id == "wgenFrequencySet":
            freq = float(e.params["frequency"])
        elif e.id == "timebaseScaleSet":
            assert freq is not None
            assert math.isclose(float(e.params["scale"]), (5.0 / freq) / 10.0, rel_tol=1e-6)


# ---------------------------------------------------------------------------------------------
# FRA-CHK-12: output off confirmed before the socket closes
# ---------------------------------------------------------------------------------------------
def assert_off_confirmed_then_closed(scope: FakeScope) -> None:
    assert scope.timeline == ["off", "confirm", "close"], scope.timeline
    # no state-changing command after output off; only the confirming read(s) follow it
    off_at = max(i for i, e in enumerate(scope.events)
                 if e.id == "wgenOutputSet" and e.params["state"] == "0")
    tail = scope.events[off_at + 1:]
    assert tail, "no confirmation after output off"
    assert all(e.kind == "query" and e.id in ("operationComplete", "errorQuery") for e in tail)


def test_fra_chk_12_normal_path_waits_for_the_reply_before_close():
    scope = FakeScope(reply_delay_s=0.05)
    assert run_main([HOST, "--frequencies", "100,1000"], scope) == 0
    assert_off_confirmed_then_closed(scope)


def test_fra_chk_12_failed_check_path():
    scope = FakeScope(gain_db=2.0, reply_delay_s=0.05)
    assert run_main([HOST, "--frequencies", "1000"], scope) == 1
    assert_off_confirmed_then_closed(scope)


def test_fra_chk_12_error_path():
    scope = FakeScope(fail_on="waveformData", fail_with=ConnectionError("link lost"),
                      reply_delay_s=0.05)
    assert run_main([HOST, "--frequencies", "100,1000"], scope) == 2
    assert_off_confirmed_then_closed(scope)


def test_fra_chk_12_interrupt_path():
    scope = FakeScope(fail_on="digitize", fail_with=KeyboardInterrupt(), reply_delay_s=0.05)
    try:
        run_main([HOST, "--frequencies", "100,1000"], scope)
    except KeyboardInterrupt:
        pass
    assert_off_confirmed_then_closed(scope)


def test_fra_chk_12_early_failure_path():
    scope = FakeScope(fail_on="wgenLoadSet", fail_with=ConnectionError("early"),
                      reply_delay_s=0.05)
    assert run_main([HOST, "--frequencies", "1000"], scope) == 2
    assert_off_confirmed_then_closed(scope)


def test_fra_chk_12_core_confirms_off_even_when_called_directly():
    scope = FakeScope(reply_delay_s=0.05)
    tc().run_through_check(scope, [1000.0])
    assert scope.timeline == ["off", "confirm"]
