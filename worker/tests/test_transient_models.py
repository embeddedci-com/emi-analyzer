"""The discharge source, the vendor-model gate, and line geometry -- the parts with no ngspice.

The source is held to the standard's own calibration table. The model gate is tested on what
it must refuse as much as on what it accepts, because a netlist is closer to a script than to
data and an upload is somebody else's file running on our worker.
"""

from __future__ import annotations

import math
import re

import pytest

from emi_worker import topology
from emi_worker.kicad.board import BoardModel, CopperLayer, Pad, Track, Via
from emi_worker.kicad.normalize import board_extent
from emi_worker.rules.model import RuleContext
from emi_worker.stackup import BoardElectrics, LayerElectrics
from emi_worker.transient import lines, spice_model, waveforms


# ---- the discharge source ------------------------------------------------------------------

@pytest.mark.parametrize("level", [1, 2, 3, 4])
def test_the_source_meets_table_3_at_every_level(level):
    assert waveforms.conformance(level) == []


def test_the_first_peak_is_the_first_peak_not_the_second_hump():
    m = waveforms.measure(waveforms.esd_samples(4.0))
    assert 13.0 < m.peak_a < 17.0
    assert 0.6 < m.rise_ns < 1.0


def test_negative_polarity_is_the_same_waveform_mirrored():
    pos = waveforms.esd_samples(8.0)
    neg = waveforms.esd_samples(8.0, polarity=-1)
    assert all(math.isclose(a[1], -b[1]) for a, b in zip(pos, neg))
    assert waveforms.conformance(4, neg) == []


def test_a_waveform_off_the_table_is_reported_in_words():
    halved = [(t, i / 2) for t, i in waveforms.esd_samples(8.0)]
    problems = waveforms.conformance(4, halved)
    assert any(p.startswith("first peak") for p in problems)


# ---- the vendor model gate -----------------------------------------------------------------

GOOD = b"""* ACME ESD array, rev B
.SUBCKT ACME_ESD IO1 GND IO2 VBUS
D1 IO1 VBUS DSTEER ; steering diode
D2 GND IO1 DSTEER
D3 IO2 VBUS DSTEER
D4 GND IO2 DSTEER
DZ GND VBUS DZEN
.MODEL DSTEER D(IS=1e-14 N=1.05 RS=0.4
+ CJO=0.6p)
.MODEL DZEN D(BV=6.1 IBV=1m RS=0.2 CJO=12p)
.ENDS ACME_ESD
.END
"""


def test_a_plain_subcircuit_model_is_accepted_with_its_pins():
    m = spice_model.validate(GOOD, "acme.lib")
    assert m.subckt("acme_esd") == ("ACME_ESD", ["IO1", "GND", "IO2", "VBUS"])
    assert ".END" not in m.text.splitlines()
    assert "CJO=0.6p" in m.text, "continuation lines are joined onto their statement"
    assert "steering diode" not in m.text, "comments are not carried into the netlist"


def test_pspice_parameters_on_a_subcircuit_are_not_pins():
    m = spice_model.validate(b".subckt TVS A K PARAMS: VBR=6.8\nD1 K A DT\n.model DT D(BV={VBR})\n.ends\n", "t.lib")
    assert m.subckts["TVS"] == ["A", "K"]


@pytest.mark.parametrize("snippet, reason", [
    (".control\nshell rm -rf /\n.endc", "runs ngspice commands"),
    (".include /etc/passwd", "reads another file"),
    (".lib models.lib TT", "reads another file"),
    (".options reltol=1", "changes simulator options"),
    (".tran 1n 10n", "analysis or output command"),
    ("R1 a b 1k", "outside any .subckt"),
])
def test_statements_a_model_has_no_business_with_are_refused(snippet, reason):
    data = GOOD.replace(b".END\n", snippet.encode() + b"\n")
    with pytest.raises(spice_model.ModelRejected) as exc:
        spice_model.validate(data, "bad.lib")
    assert any(reason in r for r in exc.value.reasons), exc.value.reasons


def test_code_model_devices_and_file_arguments_are_refused():
    data = b".subckt X a b\nA1 a b filesrc\nV1 a b PWL file=/etc/shadow\n.ends\n"
    with pytest.raises(spice_model.ModelRejected) as exc:
        spice_model.validate(data, "x.lib")
    text = " ".join(exc.value.reasons)
    assert "XSPICE code-model" in text and "file arguments" in text


def test_every_problem_is_reported_not_just_the_first():
    data = b".control\n.endc\n.include x\n.subckt Y a b\n"
    with pytest.raises(spice_model.ModelRejected) as exc:
        spice_model.validate(data, "y.lib")
    assert len(exc.value.reasons) >= 4


def test_references_must_resolve_inside_the_file():
    data = b".subckt TOP a b\nX1 a b MISSING\nD1 a b NOMODEL\n.ends\n"
    with pytest.raises(spice_model.ModelRejected) as exc:
        spice_model.validate(data, "r.lib")
    text = " ".join(exc.value.reasons)
    assert "MISSING, which the file does not define" in text
    assert "NOMODEL, which the file does not define" in text


def test_binary_and_empty_files_are_not_models():
    with pytest.raises(spice_model.ModelRejected, match="binary"):
        spice_model.validate(b"\x7fELF\x02\x01\x01\x00\x00", "a.lib")
    with pytest.raises(spice_model.ModelRejected, match="no .subckt"):
        spice_model.validate(b"* just a comment\n", "empty.lib")


def test_names_the_simulation_uses_itself_are_reserved():
    with pytest.raises(spice_model.ModelRejected, match="reserved"):
        spice_model.validate(b".subckt EMI_PIN a b\nR1 a b 1\n.ends\n", "clash.lib")


def test_an_oversized_file_is_refused_before_it_is_parsed():
    with pytest.raises(spice_model.ModelRejected, match="MB"):
        spice_model.validate(b"*" * (spice_model.MAX_MODEL_BYTES + 1), "huge.lib")


# ---- values and closed forms ---------------------------------------------------------------

@pytest.mark.parametrize("text, ohms", [
    ("100", 100.0), ("1k", 1000.0), ("4k7", 4700.0), ("22R", 22.0), ("0R", 0.0),
    ("10Ω", 10.0), ("1M", 1e6), ("2meg", 2e6), ("4.7k", 4700.0), ("", None), ("DNP", None),
])
def test_resistor_values_parse(text, ohms):
    assert lines.parse_ohms(text) == ohms


def test_via_inductance_is_about_a_nanohenry_for_a_board_via():
    nh = lines.via_inductance_nh(1.6, 0.3)
    assert 1.0 < nh < 1.5


# ---- line geometry -------------------------------------------------------------------------

def square(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def pad(ref, number, net, x, y, value=""):
    return Pad(ref=ref, number=number, net=net, layers=["F.Cu"], x=x, y=y,
               ring=square(x - 0.3, y - 0.3, x + 0.3, y + 0.3), value=value)


def _electrics():
    f = LayerElectrics(name="F.Cu", index=0, kind="microstrip", reference_plane="In1.Cu",
                       height_mm=0.2, epsilon_r=4.4, assumed=False)
    return BoardElectrics(layers={"F.Cu": f})


def _ctx(m, routed=True):
    return RuleContext(model=m, transform=board_extent(m), max_frequency_hz=1e9,
                       electrics=_electrics(), topology=topology.build(m) if routed else {})


def _t_board():
    """J1 at the edge, a T at x=10 with the clamp 4 mm up it, the IC 15 mm further on."""
    m = BoardModel()
    m.thickness_mm = 1.6
    m.copper_layers = [CopperLayer(ordinal=0, name="F.Cu", kind="signal")]
    m.outline = [square(0, 0, 40, 40) + [(0.0, 0.0)]]
    m.nets = ["/DATA", "GND"]
    m.pads = [
        pad("J1", "1", "/DATA", 1, 20), pad("J1", "2", "GND", 1, 22),
        pad("D1", "1", "/DATA", 10, 24, value="PESD5V0S1BA"), pad("D1", "2", "GND", 10, 25.5, value="PESD5V0S1BA"),
        pad("U1", "5", "/DATA", 25, 20),
    ]
    m.tracks = [Track(layer="F.Cu", net="/DATA", width_mm=0.3, pts=[(1, 20), (10, 20)]),
                Track(layer="F.Cu", net="/DATA", width_mm=0.3, pts=[(10, 20), (10, 24)]),
                Track(layer="F.Cu", net="/DATA", width_mm=0.3, pts=[(10, 20), (25, 20)])]
    m.vias = [Via(x=10, y=26.0, size_mm=0.6, drill_mm=0.3, layers=["F.Cu", "B.Cu"], net="GND")]
    return m


def test_the_branch_point_comes_from_the_routed_paths():
    found, notes = lines.exposed_lines(_ctx(_t_board()))
    assert [(l.net, l.connector, l.clamp_ref, l.ic_pad.ref) for l in found] == [("/DATA", "J1", "D1", "U1")]
    tree = found[0].tree
    assert tree.routed
    assert math.isclose(tree.trunk.length_mm, 9.0, abs_tol=0.05)
    assert math.isclose(tree.clamp_stub.length_mm, 4.0, abs_tol=0.05)
    assert math.isclose(tree.ic_stub.length_mm, 15.0, abs_tol=0.05)
    # Delay per mm is the stackup's, not a board constant; impedance is computed, not assumed.
    assert math.isclose(tree.trunk.td_ps / tree.trunk.length_mm, _electrics().ps_per_mm("F.Cu"), rel_tol=1e-6)
    assert 30 < tree.trunk.z0_ohm < 80 and not notes


def test_without_routing_the_tree_is_placed_from_straight_lines():
    tree = lines.exposed_lines(_ctx(_t_board(), routed=False))[0][0].tree
    assert not tree.routed
    # Straight lines: J1->D1 is sqrt(81+16), J1->U1 is 24, D1->U1 is sqrt(225+16).
    t = (math.hypot(9, 4) + 24 - math.hypot(15, 4)) / 2
    assert math.isclose(tree.trunk.length_mm, t, rel_tol=1e-6)


def test_the_clamp_ground_becomes_an_inductance():
    line = lines.exposed_lines(_ctx(_t_board()))[0][0]
    assert math.isclose(line.ground_gap_mm, 0.2, abs_tol=1e-6)  # via at 26.0, pad edge at 25.8
    assert line.ground_nh > line.via_nh > 0


def test_a_clamp_behind_a_series_resistor_keeps_the_resistor_in_the_circuit():
    m = BoardModel()
    m.thickness_mm = 1.6
    m.copper_layers = [CopperLayer(ordinal=0, name="F.Cu", kind="signal")]
    m.outline = [square(0, 0, 40, 40) + [(0.0, 0.0)]]
    m.pads = [
        pad("J1", "1", "/PIN", 1, 20),
        pad("R1", "1", "/PIN", 3, 20, value="1k"), pad("R1", "2", "/PIN_R", 4, 20, value="1k"),
        pad("D1", "1", "GND", 5, 19, value="BAT54S"), pad("D1", "3", "/PIN_R", 5, 20, value="BAT54S"),
        pad("U1", "3", "/PIN_R", 12, 20),
    ]
    line = lines.exposed_lines(_ctx(m, routed=False))[0][0]
    assert line.series_resistor[:2] == ("R1", 1000.0)
    assert math.isclose(line.lead.length_mm, 2.0)
    assert (line.clamp_net, line.clamp_ref) == ("/PIN_R", "D1")
    assert math.isclose(line.tree.ic_stub.length_mm, 7.0, abs_tol=1e-6)


def _after_clamp_board():
    """J1 -> D1 4 mm in -> R1 (10 ohm) 3 mm on -> U1 another 3 mm, on the far net."""
    m = BoardModel()
    m.thickness_mm = 1.6
    m.copper_layers = [CopperLayer(ordinal=0, name="F.Cu", kind="signal")]
    m.outline = [square(0, 0, 40, 40) + [(0.0, 0.0)]]
    m.nets = ["/DP", "/DP_IC", "GND"]
    m.pads = [
        pad("J1", "1", "/DP", 1, 20), pad("J1", "2", "GND", 1, 22),
        pad("D1", "1", "/DP", 5, 20, value="PESD5V0S1BA"), pad("D1", "2", "GND", 5, 21.5, value="PESD5V0S1BA"),
        pad("R1", "1", "/DP", 8, 20, value="10"), pad("R1", "2", "/DP_IC", 9, 20, value="10"),
        pad("U1", "4", "/DP_IC", 12, 20),
    ]
    m.tracks = [Track(layer="F.Cu", net="/DP", width_mm=0.3, pts=[(1, 20), (8, 20)]),
                Track(layer="F.Cu", net="/DP_IC", width_mm=0.3, pts=[(9, 20), (12, 20)])]
    return m


def test_a_series_resistor_after_the_clamp_leads_to_the_ic():
    found, _ = lines.exposed_lines(_ctx(_after_clamp_board()))
    assert len(found) == 1
    line = found[0]
    assert (line.clamp_ref, line.clamp_net) == ("D1", "/DP")
    assert (line.ic_pad.ref, line.ic_net) == ("U1", "/DP_IC")
    assert line.series_after[:2] == ("R1", 10.0) and line.series_resistor is None
    assert line.tree.routed
    # Connector to the clamp pad, then on to the resistor's pad; the tail is beyond the resistor.
    assert math.isclose(line.tree.trunk.length_mm, 4.0, abs_tol=0.05)
    assert math.isclose(line.tree.clamp_stub.length_mm, 0.0, abs_tol=0.05)
    assert math.isclose(line.tree.ic_stub.length_mm, 3.0, abs_tol=0.05)
    assert math.isclose(line.ic_tail.length_mm, 3.0, abs_tol=0.05)
    assert not any(n.startswith("no IC found") for n in line.notes)
    assert any("after the clamp" in n for n in line.notes)


def test_without_an_ic_beyond_it_a_resistor_after_the_clamp_changes_nothing():
    m = _after_clamp_board()
    m.pads = [p for p in m.pads if p.ref != "U1"]
    line = lines.exposed_lines(_ctx(m))[0][0]
    assert line.ic_pad is None and line.series_after is None and line.ic_tail is None
    assert any(n.startswith("no IC found") for n in line.notes)


def test_an_r_clamps_own_resistor_is_not_taken_for_one_after_the_clamp():
    m = BoardModel()
    m.thickness_mm = 1.6
    m.copper_layers = [CopperLayer(ordinal=0, name="F.Cu", kind="signal")]
    m.outline = [square(0, 0, 40, 40) + [(0.0, 0.0)]]
    m.pads = [
        pad("J1", "1", "/PIN", 1, 20), pad("U9", "1", "/PIN", 2, 22),
        pad("R1", "1", "/PIN", 3, 20, value="1k"), pad("R1", "2", "/PIN_R", 4, 20, value="1k"),
        pad("D1", "1", "GND", 5, 19, value="BAT54S"), pad("D1", "3", "/PIN_R", 5, 20, value="BAT54S"),
    ]
    line = lines.exposed_lines(_ctx(m, routed=False))[0][0]
    assert line.series_resistor[:2] == ("R1", 1000.0)
    assert line.series_after is None and line.ic_pad is None


def test_an_unprotected_line_is_still_simulated():
    m = _t_board()
    m.pads = [p for p in m.pads if p.ref != "D1"]
    m.tracks = m.tracks[:1] + m.tracks[2:]
    line = lines.exposed_lines(_ctx(m))[0][0]
    assert line.clamp_ref is None and line.tree.clamp_stub is None
    assert math.isclose(line.tree.trunk.length_mm, 24.0, abs_tol=0.05)


# ---- the datasheet table ---------------------------------------------------------------------

from emi_worker.transient import parts, parts_table  # noqa: E402


@pytest.mark.parametrize("value, part", [
    ("USBLC6-2SC6_C2687116", "USBLC6-2SC6"),
    ("USBLC6-4SC6", "USBLC6-4SC6"),
    ("PESD3V3L4UG,115", "PESD3V3L4UG"),
    ("SRV05-4.TCT", "SRV05-4"),
    ("SMAJ5.0A_C2925443", "SMAJ5.0A"),
    ("SMAJ36CA", "SMAJ36CA"),
    ("BAT54S", "BAT54S"),
])
def test_board_part_values_find_their_datasheet_entry(value, part):
    assert parts.lookup(value).part == part


@pytest.mark.parametrize("value", ["SMAJ5.0CA", "LBAT54SLT1G", "PESD5V0", "", "10k"])
def test_near_misses_do_not_borrow_another_parts_datasheet(value):
    assert parts.lookup(value) is None


@pytest.mark.parametrize("part", sorted(parts_table.TABLE))
def test_every_entry_says_where_its_numbers_came_from(part):
    entry = parts_table.TABLE[part]
    assert entry["topology"] in parts.TOPOLOGIES
    assert entry["datasheet"].startswith("https://") and entry["revision"]


def test_a_feed_through_array_knows_which_pins_are_one_line():
    spec = parts.lookup("USBLC6-2SC6")
    assert spec.feedthrough["1"] == "6" and spec.feedthrough["3"] == "4"


def test_the_clamp_slope_is_fitted_through_the_rated_point():
    spec = parts.lookup("USBLC6-2SC6")
    # 17 V at 5 A, less 6 V breakdown, the knee, and one forward junction.
    assert 1.8 < spec.r_dyn_ohm < 2.1
    assert any("fitted" in a for a in spec.assumptions)


def test_no_generic_clamp_names_a_node_gnd():
    # ngspice reads "gnd" as node 0 even inside a subcircuit, which would bypass the ground path.
    for topology in parts.TOPOLOGIES:
        spec = parts.ClampSpec(part=topology, topology=topology, v_br_v=6.0, r_dyn_ohm=0.5, c_j_pf=10)
        text, pins = parts.clamp_subckt(spec, parts.safe_name(topology))
        assert "gnd" in pins
        assert not re.search(r"\bgnd\b", text, re.I), topology


@pytest.mark.parametrize("value, part", [
    ("TPD4E05U06DQAR", "TPD4E05U06"),
    ("ESD2CAN36DBZRQ1", "ESD2CAN36"),
    ("SMAJ22CA", "SMAJ22CA"),
    ("SRV05-4A", "SRV05-4A"),
    ("H24VNT2B", "H24VNT2B"),
    ("TPD4E02B04DQAR", "TPD4E02B04"),
    ("ESD224DQAR", "ESD224"),
    ("ESD8004MUTAG", "ESD8004"),
])
def test_more_clamps_find_their_datasheet_entry(value, part):
    assert parts.lookup(value).part == part


# ---- IC pins ---------------------------------------------------------------------------------

from emi_worker.transient import pins_table  # noqa: E402


@pytest.mark.parametrize("part", sorted(pins_table.PINS))
def test_every_pin_entry_says_where_its_numbers_came_from(part):
    entry = pins_table.PINS[part]
    assert entry["datasheet"].startswith("https://") and entry["revision"] and entry["package"]
    for group in entry["groups"]:
        assert group["kind"] in parts.PIN_KINDS
        upper = group.get("abs_max_v", group.get("abs_max_above_supply_v"))
        assert group["abs_min_v"] < 0 < upper
        assert group["pins"] and group["notes"]


def test_a_current_sense_input_has_no_diode_to_its_supply():
    pin = parts.pin_model("U33", "INA226AIDGSR", "9", 3.3)
    assert (pin.kind, pin.pin, pin.known) == ("hv-input", "IN-", True)
    assert not pin.supply_diode and pin.gnd_diode
    assert (pin.abs_min_v, pin.abs_max_v, pin.hbm_v) == (-0.3, 40.0, 2500)
    assert "SBOS547C" in pin.source
    assert any("capacitance is not stated" in a for a in pin.assumptions)


def test_a_can_bus_pin_has_no_diode_to_either_rail():
    pin = parts.pin_model("U10", "TCAN1044VDRBRQ1", "7", 3.3)
    assert (pin.kind, pin.pin) == ("bus", "CANH")
    assert not pin.supply_diode and not pin.gnd_diode
    assert (pin.abs_min_v, pin.abs_max_v, pin.c_pf, pin.hbm_v) == (-58.0, 58.0, 20.0, 10000)
    assert math.isclose(pin.i_rating_a, 10000 / 1500)


def test_a_usb_switch_is_tolerant_above_its_supply():
    pin = parts.pin_model("U64", "TS3USB221ARSER", "2", 3.3)
    assert pin.kind == "switch" and not pin.supply_diode and pin.gnd_diode
    assert pin.abs_max_v == 7.0 and pin.c_pf == 6.0


@pytest.mark.parametrize("value", ["SY6280AAC", "SY6280AAAC"])
def test_a_load_switch_output_is_a_power_pin_rated_to_6v(value):
    out = parts.pin_model("U69", value, "1", 3.3)  # OUT on +3V3_DUT
    assert out.known and out.kind == "power" and out.pin == "OUT"
    assert not out.supply_diode and out.gnd_diode  # reverse blocking: no body diode to IN
    assert (out.abs_min_v, out.abs_max_v, out.hbm_v) == (-0.3, 6.0, 2000)
    assert parts.pin_model("U69", value, "5", 3.3).kind == "power"
    en = parts.pin_model("U69", value, "4", 3.3)
    assert en.kind == "hv-input" and en.abs_max_v == 6.0
    assert not parts.pin_model("U69", value, "3", 3.3).known  # ISET: not in the table


def test_an_opa2992_pin_is_clamped_to_its_rails_with_a_limit_that_follows_the_supply():
    inp = parts.pin_model("U45", "OPA2992IDR", "2", 5.5)  # IN1- on a 5.5 V supply
    assert inp.known and inp.kind == "cmos" and inp.supply_diode and inp.pin == "IN1-"
    assert (inp.abs_min_v, inp.abs_max_v, inp.c_pf, inp.hbm_v) == (-0.5, 6.0, 1.0, 2500)
    out = parts.pin_model("U51", "OPA2992IDR", "1", 14.0)  # OUT1 on the +-14 V stage
    assert out.pin == "OUT1" and out.abs_max_v == 14.5 and out.hbm_v == 2500
    assert not parts.pin_model("U51", "OPA2992IDR", "8", 14.0).known  # V+: not in the table


def test_an_lsf0108_io_pin_is_7v_tolerant_with_no_diode_to_its_reference():
    b1 = parts.pin_model("U65", "LSF0108BQ-Q100X", "18", 3.3)  # B1, the J1 side
    assert b1.known and b1.kind == "switch" and b1.pin == "B1"
    assert not b1.supply_diode and b1.gnd_diode
    assert (b1.abs_min_v, b1.abs_max_v, b1.c_pf, b1.hbm_v) == (-0.5, 7.0, 5.3, 2000)
    assert parts.pin_model("U66", "LSF0108BQ-Q100X", "3", 1.8).pin == "A1"
    assert not parts.pin_model("U65", "LSF0108BQ-Q100X", "2", 3.3).known  # refA: not in the table


def test_an_stm32h563_ft_pin_is_5v_tolerant_with_no_diode_to_vdd():
    ft = parts.pin_model("U5", "STM32H563ZGT6", "105", 3.3)  # PA13 (SWDIO)
    assert ft.known and ft.kind == "hv-input" and ft.pin == "PA13"
    assert not ft.supply_diode and ft.gnd_diode
    assert (ft.abs_min_v, ft.abs_max_v, ft.c_pf, ft.hbm_v) == (-0.3, 6.0, 5.0, 2000)
    nrst = parts.pin_model("U5", "STM32H563ZGT6", "25", 3.3)
    assert nrst.pin == "NRST" and nrst.abs_max_v == 4.0 and not nrst.supply_diode
    assert not parts.pin_model("U5", "STM32H563ZGT6", "1", 3.3).known  # not listed: generic


def test_an_ice40up5k_bank_pin_is_clamped_to_vccio_and_has_no_hbm_rating():
    pin = parts.pin_model("U1", "ICE40UP5K-SG48ITR", "13", 3.3)
    assert pin.known and pin.kind == "cmos" and pin.supply_diode and pin.gnd_diode
    assert (pin.abs_min_v, pin.abs_max_v, pin.c_pf, pin.hbm_v) == (-0.5, 3.6, 6.0, None)


def test_a_part_rated_far_below_ground_gets_no_ground_diode():
    assert not parts.pin_model("U27", "TPS259470ARPWR", "5", 5.0).gnd_diode  # IN: -15 V
    assert parts.pin_model("U27", "TPS259470ARPWR", "6", 5.0).gnd_diode  # OUT: -0.3 V


def test_an_unknown_part_falls_back_to_the_generic_pin_and_says_so():
    pin = parts.pin_model("U5", "GD32F303CCT6", "25", 3.3)
    assert pin.kind == "cmos" and pin.supply_diode and pin.gnd_diode and not pin.known
    assert pin.abs_max_v == 3.6
    assert any("not in the IC pin table" in a for a in pin.assumptions)
    other = parts.pin_model("U33", "INA226AIDGSR", "4", 3.3)  # SDA: in the part, not in the table
    assert other.kind == "cmos" and any("pin 4 of INA226" in a for a in other.assumptions)


def test_a_run_setting_says_high_voltage_input_for_a_part_the_table_lacks():
    overrides = {"LM5050": {"kind": "hv-input", "abs_max_v": 75, "abs_min_v": -0.3, "pins": ["3"]},
                 "U9": {"kind": "bus", "abs_max_v": 40, "abs_min_v": -40}}
    pin = parts.pin_model("U2", "LM5050MK-1", "3", 3.3, overrides)
    assert pin.kind == "hv-input" and pin.abs_max_v == 75 and pin.known and "run setting" in pin.source
    assert parts.pin_model("U2", "LM5050MK-1", "4", 3.3, overrides).kind == "cmos"  # not in pins
    # A reference wins over the table.
    assert parts.pin_model("U9", "INA226", "9", 3.3, overrides).kind == "bus"
    with pytest.raises(ValueError):
        parts.pin_model("U2", "X", "1", 3.3, {"U2": {"kind": "magic"}})


def test_the_chip_side_of_integrated_magnetics_is_not_cable_reachable():
    assert "chip side" in parts.isolated_pad("HR911105A_C12074", "1")
    assert "LED" in parts.isolated_pad("HR911105A", "10")
    assert parts.isolated_pad("HR911105A", "8") is None  # chassis
    assert parts.isolated_pad("USB-A", "1") is None


def _supply_clamp_board():
    """J1 carries +3V3_DUT and /NRST; one TPD4E05U06 channel clamps each, U5 is the IC."""
    m = BoardModel()
    m.thickness_mm = 1.6
    m.copper_layers = [CopperLayer(ordinal=0, name="F.Cu", kind="signal")]
    m.outline = [square(0, 0, 40, 40) + [(0.0, 0.0)]]
    tpd = "TPD4E05U06DQAR"
    m.pads = [
        pad("J1", "1", "+3V3_DUT", 1, 20), pad("J1", "2", "/NRST", 1, 22), pad("J1", "3", "GND", 1, 24),
        pad("U28", "1", "+3V3_DUT", 5, 20, tpd), pad("U28", "10", "+3V3_DUT", 5, 21, tpd),
        pad("U28", "2", "/NRST", 6, 22, tpd), pad("U28", "9", "/NRST", 6, 23, tpd),
        pad("U28", "3", "GND", 7, 20, tpd), pad("U28", "8", "GND", 7, 21, tpd),
        pad("U5", "6", "+3V3_DUT", 25, 20, "STM32"), pad("U5", "25", "/NRST", 25, 22, "STM32"),
        pad("U5", "16", "GND", 25, 24, "STM32"),
    ]
    return m


def test_a_tpd4e05u06_channel_on_a_supply_clamps_it_and_is_not_its_ic():
    found = {l.net: l for l in lines.exposed_lines(_ctx(_supply_clamp_board(), routed=False))[0]}
    assert found["+3V3_DUT"].clamp_ref == "U28"
    assert found["+3V3_DUT"].ic_pad.ref == "U5"
    assert found["/NRST"].clamp_ref == "U28" and found["/NRST"].ic_pad.ref == "U5"


def test_magjack_pads_are_listed_not_simulated():
    m = _supply_clamp_board()
    m.pads += [pad("J7", "1", "/TXP", 1, 30, "HR911105A_C12074"), pad("J7", "8", "GND", 1, 32, "HR911105A_C12074"),
               pad("U6", "21", "/TXP", 20, 30, "LAN8742A")]
    skipped: list[dict] = []
    found = lines.exposed_lines(_ctx(m, routed=False), skipped=skipped)[0]
    assert "/TXP" not in {l.net for l in found}
    assert skipped == [{"net": "/TXP", "connector": {"ref": "J7", "pad": "1"}, "reason": skipped[0]["reason"]}]
    assert "chip side" in skipped[0]["reason"]


# ---- what-if variants ------------------------------------------------------------------------

from emi_worker.transient import simulate  # noqa: E402


def test_what_if_entries_parse_with_labels_and_line_globs():
    out = simulate.what_ifs_from([{"clamp": "esd8004", "series_ohm": "2.2", "lines": ["/USB/*"]},
                                  {"series_ohm": 0, "label": "no resistor"}])
    assert [w.id for w in out] == ["what_if_1", "what_if_2"]
    assert out[0].clamp.part == "ESD8004" and out[0].series_ohm == 2.2
    assert out[0].label == "What if: ESD8004 + 2.2 ohm before the IC"
    assert out[0].applies("/USB/USB_D+") and not out[0].applies("/CAN_H")
    assert out[1].label == "no resistor" and out[1].applies("/anything")
    assert simulate.what_ifs_from(None) == []


@pytest.mark.parametrize("raw, message", [
    ({"clamp": "ESD8004"}, "must be a list"),
    ([{}], "give a clamp, a series_ohm or both"),
    ([{"clamp": "NOT-A-PART"}], "not in the clamp datasheet table"),
    ([{"series_ohm": -1}], "0 to"),
    ([{"series_ohm": "ten"}], "must be a number"),
    ([{"series_ohm": 1, "lines": "/USB"}], "lines must be a list"),
    ([{"series_ohm": 1}] * 7, "at most 6"),
])
def test_bad_what_if_entries_are_refused_in_words(raw, message):
    with pytest.raises(ValueError, match=message):
        simulate.what_ifs_from(raw)
