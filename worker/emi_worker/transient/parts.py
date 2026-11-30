"""Electrical models of the parts on a protected line: the clamp and the IC pin.

Clamps get a generic model built from numbers every protection datasheet states -- breakdown
voltage, clamping voltage at a rated current, capacitance -- in one of four shapes. That is
deliberately less than a vendor model and deliberately enough: at the currents of a discharge a
clamp is a breakdown knee and a slope, and the slope is what the datasheet's clamping voltage
measures. A vendor model, when one is uploaded and passes validation, replaces it.

The IC pin is the largest unknown. A pin in ``pins_table`` gets the structure its datasheet
describes -- a 40 V current-sense input has no diode to its supply, a CAN bus pin has none to
either rail -- and its absolute maximum ratings, so a result can say how close the pin came to
its limit. Any other pin is a generic CMOS input: capacitance, a series resistance, and a diode
to each rail, with the supply as a capacitor behind some inductance, and the result says so.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

from . import parts_table, pins_table

#: Thermal voltage at room temperature.
VT = 0.02585
#: A silicon junction conducting amps in the forward direction, for fitting clamp slopes.
FORWARD_DROP_V = 0.85

#: Generic CMOS input.
PIN_C_PF = 5.0
PIN_R_OHM = 1.0
PIN_DIODE_MODEL = "EMI_DPIN"
#: A supply as the pin sees it through a nanosecond: its decoupling capacitor, that capacitor's
#: mounting inductance, and the inductance of the rail back to the regulator.
SUPPLY_L_NH = 5.0
DECOUPLING_NF = 100.0
DECOUPLING_ESL_NH = 1.0

#: The generator's charging resistance in the HBM test (JS-001): an HBM rating of V volts is a
#: peak of about V / 1500 amps that the pin is known to survive.
HBM_OHM = 1500.0
#: ...and a charge of 100 pF x V (the HBM capacitor).
HBM_CHARGE_PF = 100.0
#: A pin rated this close to ground or above (-0.5 V) conducts through a junction below it.
GND_DIODE_ABS_MIN_V = -0.5

#: Pin structures. (diode to the supply, diode from ground) by default; a table entry can
#: override the ground diode when its datasheet says.
PIN_KINDS: dict[str, tuple[bool, bool, str]] = {
    "cmos": (True, True, "CMOS input: a diode to its supply and one from ground"),
    "hv-input": (False, True, "high-voltage input: no diode to its supply"),
    "bus": (False, False, "bus pin with a wide common mode: no diode to either rail"),
    "switch": (False, True, "analog switch I/O, tolerant above its supply: no diode to it"),
    "power": (False, True, "power pin: no diode to another rail"),
}

#: The clamp subcircuits' ground port. Never "gnd": ngspice reads that as node 0.
GROUND_PORT = "ref"

TOPOLOGIES = ("tvs-uni", "tvs-bi", "steering-array", "rail-clamp")


@dataclass
class ClampSpec:
    part: str
    topology: str
    v_br_v: float | None = None
    i_t_a: float | None = None
    r_dyn_ohm: float | None = None
    c_j_pf: float | None = None
    v_f_points: list[tuple[float, float]] = field(default_factory=list)
    v_c_points: list[tuple[float, float, str]] = field(default_factory=list)
    pins: dict[str, str] = field(default_factory=dict)
    feedthrough: dict[str, str] = field(default_factory=dict)
    source: str = ""
    assumptions: list[str] = field(default_factory=list)
    #: Not a datasheet part: an illustrative clamp for "what if there were one".
    illustrative: bool = False


def _norm(value: str) -> str:
    return re.sub(r"[^A-Z0-9.]", "", (value or "").upper())


def _from_entry(part: str, e: dict) -> ClampSpec:
    spec = ClampSpec(
        part=part,
        topology=e["topology"],
        v_br_v=e.get("v_br_v"),
        i_t_a=(e["i_t_ma"] / 1000.0) if e.get("i_t_ma") else None,
        r_dyn_ohm=e.get("r_dyn_ohm"),
        c_j_pf=e.get("c_j_pf"),
        v_f_points=[(float(a), float(v)) for a, v, *_ in e.get("v_f_points", [])],
        v_c_points=[(float(a), float(v), str(c[0]) if c else "") for a, v, *c in e.get("v_c_points", [])],
        pins=dict(e.get("pins", {})),
        feedthrough=dict(e.get("feedthrough", {})),
        source=" ".join(x for x in (e.get("manufacturer", ""), part, "datasheet",
                                    e.get("revision", ""), e.get("datasheet", "")) if x),
    )
    if spec.r_dyn_ohm is None and spec.v_br_v and spec.v_c_points:
        # Fit the slope so the model passes through the datasheet's highest rated point. The
        # breakdown knee and, for parts that conduct through a second junction in the forward
        # direction (a steering diode, the other half of a bidirectional TVS), that junction's
        # drop are subtracted first; without them the model sits about 20 % low at rated current.
        amps, volts, conditions = max(spec.v_c_points)
        ibv = spec.i_t_a or 1e-3
        knee = VT * math.log(max(amps / ibv, 1.0))
        forward = FORWARD_DROP_V if spec.topology in ("steering-array", "tvs-bi") else 0.0
        r = (volts - spec.v_br_v - knee - forward) / amps if amps > 0 else 0.0
        if r > 0:
            spec.r_dyn_ohm = r
            spec.assumptions.append(
                f"dynamic resistance {r:.2f} Ω fitted to the datasheet's {volts:g} V at {amps:g} A"
                + (f" ({conditions})" if conditions else "")
            )
    return spec


def lookup(value: str) -> ClampSpec | None:
    """The table entry for a part value such as "USBLC6-2SC6_C2687116" or "PESD3V3L4UG,115"."""
    key = _norm(value)
    best: tuple[str, dict] | None = None
    for part, entry in parts_table.TABLE.items():
        k = _norm(part)
        if key.startswith(k) and (best is None or len(k) > len(_norm(best[0]))):
            best = (part, entry)
    return _from_entry(*best) if best else None


#: Used for a recognized clamp with no table entry, and as "a clamp at the connector" on an
#: unprotected line. Stated as illustrative everywhere it appears.
def illustrative_clamp(part: str = "") -> ClampSpec:
    reference = parts_table.TABLE.get("PESD5V0S1BA")
    if reference:
        spec = _from_entry("PESD5V0S1BA", reference)
        spec.assumptions.append("modeled as a PESD5V0S1BA-class clamp from its datasheet")
    else:
        spec = ClampSpec(part=part or "generic 5 V TVS", topology="tvs-uni", v_br_v=6.0,
                         i_t_a=1e-3, r_dyn_ohm=0.5, c_j_pf=20.0)
        spec.assumptions.append("an illustrative 5 V TVS (6 V breakdown, 0.5 Ω, 20 pF), not a real part")
    spec.illustrative = True
    return spec


def _num(x: float) -> str:
    return f"{x:.6g}"


def _schottky(points: list[tuple[float, float]]) -> tuple[float, float, list[str]]:
    """IS and RS for N=1 from forward-voltage points: the lowest current fixes IS, the highest RS."""
    notes: list[str] = []
    if not points:
        notes.append("no forward-voltage data; a small-signal Schottky is assumed")
        return 2e-7, 1.0, notes
    pts = sorted(points)
    i1, v1 = pts[0]
    is_ = i1 / math.exp(v1 / VT)
    rs = 1.0
    if len(pts) > 1:
        i2, v2 = pts[-1]
        rs = max((v2 - VT * math.log(i2 / is_)) / i2, 0.01)
    return is_, rs, notes


def clamp_subckt(spec: ClampSpec, name: str) -> tuple[str, list[str]]:
    """A generic subcircuit for a clamp. Returns (text, pin names)."""
    if spec.topology not in TOPOLOGIES:
        raise ValueError(f"unknown clamp topology {spec.topology!r}")
    bv = spec.v_br_v or 6.0
    ibv = spec.i_t_a or 1e-3
    rs = max(spec.r_dyn_ohm or 0.5, 1e-3)
    cj = (spec.c_j_pf or 10.0) * 1e-12
    z = f"{name}_Z"

    if spec.topology == "tvs-uni":
        pins = ["io", "gnd"]
        body = [f".model {z} D(IS=1e-14 N=1 RS={_num(rs)} BV={_num(bv)} IBV={_num(ibv)} CJO={_num(cj)})",
                f"D1 gnd io {z}"]
    elif spec.topology == "tvs-bi":
        # Two junctions in series halve the capacitance, so each carries twice the line value.
        pins = ["io", "gnd"]
        body = [f".model {z} D(IS=1e-14 N=1 RS={_num(rs / 2)} BV={_num(bv)} IBV={_num(ibv)} CJO={_num(2 * cj)})",
                f"D1 m io {z}", f"D2 m gnd {z}", "Rm m gnd 1e9"]
    elif spec.topology == "steering-array":
        pins = ["io", "gnd", "rail"]
        f = f"{name}_F"
        body = [f".model {f} D(IS=1e-12 N=1.1 RS={_num(rs / 2)} CJO={_num(cj / 2)})",
                f".model {z} D(IS=1e-14 N=1 RS={_num(rs / 2)} BV={_num(bv)} IBV={_num(ibv)} CJO=10p)",
                f"Dh io rail {f}", f"Dl gnd io {f}", f"Dz gnd rail {z}", "Rr rail gnd 1e9"]
    else:  # rail-clamp
        pins = ["io", "gnd", "rail"]
        s = f"{name}_S"
        is_, srs, notes = _schottky(spec.v_f_points)
        for n in notes:
            if n not in spec.assumptions:
                spec.assumptions.append(n)
        body = [f".model {s} D(IS={_num(is_)} N=1 RS={_num(srs)} BV={_num(spec.v_br_v or 30.0)} "
                f"IBV={_num(ibv)} CJO={_num(cj)})",
                f"Dh io rail {s}", f"Dl gnd io {s}", "Rr rail gnd 1e9"]

    # ngspice treats a node named "gnd" as the global ground even inside a subcircuit, so a port
    # called gnd would bypass the clamp's ground inductance (and short any clamp that is not
    # wired to ground). The port is "ref" in the text; the role list keeps calling it "gnd".
    body = [re.sub(r"\bgnd\b", GROUND_PORT, line) for line in body]
    ports = [GROUND_PORT if pin == "gnd" else pin for pin in pins]
    text = "\n".join([f".subckt {name} {' '.join(ports)}", *body, f".ends {name}"])
    return text, pins


def pin_model_lines() -> list[str]:
    return [f".model {PIN_DIODE_MODEL} D(IS=1e-14 N=1.05 RS=0.5 CJO=1p)"]


def safe_name(text: str) -> str:
    return "EMI_" + re.sub(r"[^A-Za-z0-9]", "_", text or "part").upper()[:40]


@dataclass
class PinModel:
    """The IC pin at the end of a line: its structure and what it is rated to."""

    kind: str = "cmos"
    part: str = ""
    pin: str = ""
    c_pf: float = PIN_C_PF
    r_ohm: float = PIN_R_OHM
    supply_diode: bool = True
    gnd_diode: bool = True
    abs_min_v: float | None = None
    abs_max_v: float | None = None
    hbm_v: float | None = None
    #: A system-level (IEC 61000-4-2 or equivalent) contact rating for the pin itself, in kV.
    iec_contact_kv: float | None = None
    source: str = ""
    #: False to leave a pin with no supply diode without its modeled ESD structure: what the
    #: board's protection alone holds it to.
    esd_structure: bool = True
    #: True when the structure and limits come from a datasheet (table or a user's override).
    known: bool = False
    assumptions: list[str] = field(default_factory=list)

    @property
    def i_rating_a(self) -> float | None:
        return self.hbm_v / HBM_OHM if self.hbm_v else None

    def as_dict(self) -> dict:
        return {
            "kind": self.kind, "description": PIN_KINDS[self.kind][2], "part": self.part, "pin": self.pin,
            "known": self.known, "c_pf": self.c_pf, "supply_diode": self.supply_diode,
            "gnd_diode": self.gnd_diode, "abs_min_v": self.abs_min_v, "abs_max_v": self.abs_max_v,
            "hbm_v": self.hbm_v, "iec_contact_kv": self.iec_contact_kv,
            "i_rating_a": None if self.i_rating_a is None else round(self.i_rating_a, 3),
            "source": self.source, "assumptions": list(self.assumptions),
        }


def _table_entry(table: dict[str, dict], value: str) -> tuple[str, dict] | None:
    key = _norm(value)
    best: tuple[str, dict] | None = None
    for part, entry in table.items():
        k = _norm(part)
        if k and key.startswith(k) and (best is None or len(k) > len(_norm(best[0]))):
            best = (part, entry)
    return best


def _shaped(kind: str, fields: dict, base: PinModel) -> PinModel:
    """A pin model of one kind, with a table entry's or override's numbers applied."""
    if kind not in PIN_KINDS:
        raise ValueError(f"unknown pin kind {kind!r}; one of {', '.join(PIN_KINDS)}")
    supply_diode, gnd_diode, _ = PIN_KINDS[kind]
    m = PinModel(kind=kind, part=base.part, pin=base.pin, source=base.source, known=True,
                 supply_diode=supply_diode, gnd_diode=gnd_diode, hbm_v=base.hbm_v)
    for name in ("abs_min_v", "abs_max_v", "hbm_v", "iec_contact_kv"):
        if fields.get(name) is not None:
            setattr(m, name, float(fields[name]))
    if fields.get("c_pf") is not None:
        m.c_pf = float(fields["c_pf"])
    else:
        m.assumptions.append(f"pin capacitance is not stated; the generic {PIN_C_PF:g} pF is used")
    if "gnd_diode" in fields:
        m.gnd_diode = bool(fields["gnd_diode"])
    elif gnd_diode and kind != "cmos":
        if m.abs_min_v is not None and m.abs_min_v < GND_DIODE_ABS_MIN_V:
            m.gnd_diode = False
        else:
            m.assumptions.append("rated to about -0.3 V, so a junction from ground is assumed to conduct below it")
    if not m.supply_diode:
        m.assumptions.append("the on-die ESD structure is not published; it is modeled as a clamp to ground "
                             "at the absolute maximum, the earliest it could conduct, so its current is an "
                             "upper bound")
    return m


def _generic(part: str, pin: str, supply_v: float, why: str) -> PinModel:
    m = PinModel(kind="cmos", part=part, pin=pin, abs_min_v=-0.3, abs_max_v=round(supply_v + 0.3, 2))
    m.assumptions += [why, f"modeled as a generic CMOS input ({PIN_C_PF:g} pF, {PIN_R_OHM:g} ohm, diodes "
                      f"to {supply_v:g} V and from ground), rated to an assumed -0.3 V to supply + 0.3 V; "
                      f"a real pin may differ either way"]
    return m


def pin_model(ref: str, value: str, number: str, supply_v: float,
              overrides: dict[str, dict] | None = None) -> PinModel:
    """The model of pad ``number`` of the IC ``ref`` (part value ``value``).

    Overrides, from the run's settings, take precedence: keyed by a reference ("U3") or a part
    value ("INA226"), each a dict with ``kind`` and any of pins (a list of pad numbers it
    applies to), abs_min_v, abs_max_v, c_pf, hbm_v, gnd_diode. This is how a user says
    "high-voltage input, no rail diode" for a part the table lacks.
    """
    overrides = overrides or {}

    def from_override(key: str, o: dict) -> PinModel:
        base = PinModel(part=value or ref, pin=str(o.get("pin", number)), source=f"run setting {key}")
        return _shaped(str(o.get("kind", "hv-input")), o, base)

    # A reference designator (exact) wins over a part value (by prefix, as the tables match),
    # and an entry that lists this pin over one that applies to every pin.
    norm_value, norm_ref = _norm(value), _norm(ref)
    candidates = []
    for key, o in overrides.items():
        if not isinstance(o, dict):
            continue
        pins = [str(p) for p in o.get("pins") or []]
        if pins and number not in pins:
            continue
        k = _norm(key)
        if k and k == norm_ref:
            candidates.append((2, bool(pins), len(k), key, o))
        elif k and norm_value.startswith(k):
            candidates.append((1, bool(pins), len(k), key, o))
    if candidates:
        *_, key, o = max(candidates, key=lambda t: t[:3])
        return from_override(key, o)

    found = _table_entry(pins_table.PINS, value)
    if found is None:
        return _generic(value, number, supply_v, f"{value or ref} is not in the IC pin table")
    part, entry = found
    source = " ".join(x for x in (entry.get("manufacturer", ""), part, "datasheet",
                                  entry.get("revision", ""), entry.get("datasheet", "")) if x)
    for group in entry["groups"]:
        if number in group["pins"]:
            base = PinModel(part=part, pin=group["pins"][number], source=source, hbm_v=entry.get("hbm_v"))
            m = _shaped(group["kind"], group, base)
            if group.get("abs_max_above_supply_v") is not None and m.abs_max_v is None:
                # Limits that follow the rail ("(V+) + 0.5 V"): taken at the supply the pin sits on.
                m.abs_max_v = round(supply_v + float(group["abs_max_above_supply_v"]), 2)
                m.assumptions.append(f"absolute maximum is supply + {group['abs_max_above_supply_v']:g} V, "
                                     f"taken at the pin's {supply_v:g} V supply")
            return m
    return _generic(part, number, supply_v, f"pin {number} of {part} is not in the IC pin table")


def isolated_pad(value: str, number: str) -> str | None:
    """Why a connector pad cannot be reached from the cable, or None when it can."""
    found = _table_entry(pins_table.CONNECTORS, value)
    if found is None:
        return None
    part, entry = found
    why = entry.get("isolated", {}).get(number)
    if why is None:
        return None
    return f"{why} of {part} ({entry.get('revision', '')}): a cable cannot reach it"


def clamp_pin_roles(value: str) -> dict[str, str]:
    """Package pin -> role ("io:1", "gnd", "rail", ...) for a clamp in the datasheet table."""
    found = _table_entry(parts_table.TABLE, value)
    return dict(found[1].get("pins", {})) if found else {}
