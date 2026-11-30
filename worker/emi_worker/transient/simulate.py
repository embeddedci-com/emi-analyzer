"""Simulate every exposed line and reduce the waveforms to what a person can compare.

For a protected line there are three circuits: as laid out, the clamp moved to the connector,
and the clamp's ground ideal. For an unprotected line: as laid out, and an illustrative clamp at
the connector. The difference between them is the result; the absolute volts are estimates.

A run can add what-if variants (``what_if``): the same line with another clamp from the
datasheet table, a series resistor before the IC pin, or both, so that a part swap or a
resistor value can be compared on the board's own geometry without editing the layout.
"""

from __future__ import annotations

import dataclasses
import fnmatch
import logging
from dataclasses import dataclass, field

import numpy as np

from . import ngspice, parts, waveforms
from .lines import ExposedLine, Segment
from .models import VendorModel, roles_for
from .netlist import GENERATOR_OHM, Circuit, ClampInstance, build

log = logging.getLogger(__name__)

#: 2: IC pin models with ratings (ic.pin_model, v_margin_v ...), not_simulated.
#: 3: what-if variants (top-level what_if, variants with ids what_if_N).
FORMAT_VERSION = 3
END_S = 60e-9  # the standard measures to 60 ns after the 10 % crossing
OUTPUT_STEP_S = 5e-12
MAX_STEP_S = 2e-12
#: A connector node above this share of the generator's open-circuit voltage means the line
#: barely loads it: nothing on the line takes the discharge, and the voltage figures describe the
#: generator, not the board.
UNCLAMPED_OPEN_CIRCUIT_SHARE = 0.9
IDEAL_GROUND_NH = 0.1
MOVED_CLAMP_STUB_MM = 1.0
WAVEFORM_POINTS = 240

VARIANT_LABELS = {
    "as_laid_out": "As laid out",
    "clamp_at_connector": "Clamp at the connector",
    "ideal_ground": "Clamp ground ideal",
    "reference_clamp": "With a clamp at the connector",
}

#: At most this many what-if variants per run: each adds a full circuit per line and polarity.
MAX_WHAT_IFS = 6
MAX_SERIES_OHM = 10_000.0

# numpy 2 renamed trapz.
_integrate = getattr(np, "trapezoid", None) or np.trapz


@dataclass
class ResolvedClamp:
    kind: str  # vendor | table | illustrative
    part: str
    subckt: str
    definition: str
    pins: list[str]
    source: str
    assumptions: list[str] = field(default_factory=list)
    vendor: VendorModel | None = None


@dataclass
class WhatIf:
    """One what-if variant: another clamp, a series resistor before the IC pin, or both."""

    id: str
    label: str
    lines: list[str] = field(default_factory=list)
    clamp: ResolvedClamp | None = None
    series_ohm: float | None = None

    def applies(self, net: str) -> bool:
        return not self.lines or any(net == p or fnmatch.fnmatchcase(net, p) for p in self.lines)

    def as_dict(self) -> dict:
        return {"id": self.id, "label": self.label, "lines": list(self.lines),
                "clamp": None if self.clamp is None else {"part": self.clamp.part, "source": self.clamp.source,
                                                          "assumptions": list(self.clamp.assumptions)},
                "series_ohm": self.series_ohm}


def what_ifs_from(raw, defined: dict[str, "ResolvedClamp"] | None = None) -> list[WhatIf]:
    """Parse the run's ``what_if`` list. Raises ValueError with a message for the user.

    Each entry: ``clamp`` (a part in the datasheet table), ``series_ohm`` (a resistor between
    the clamp and the IC pin, replacing one that is there), at least one of the two; ``lines``
    (net names or globs, default every line); ``label``.
    """
    if raw in (None, []):
        return []
    if not isinstance(raw, list):
        raise ValueError("what_if must be a list of variants")
    if len(raw) > MAX_WHAT_IFS:
        raise ValueError(f"at most {MAX_WHAT_IFS} what-if variants per run")
    defined = {} if defined is None else defined
    out = []
    for i, entry in enumerate(raw, 1):
        where = f"what_if {i}"
        if not isinstance(entry, dict):
            raise ValueError(f"{where} must be an object")
        part = str(entry.get("clamp") or "").strip()
        series = entry.get("series_ohm")
        if not part and series is None:
            raise ValueError(f"{where}: give a clamp, a series_ohm or both")
        clamp = None
        if part:
            spec = parts.lookup(part)
            if spec is None:
                raise ValueError(f"{where}: {part} is not in the clamp datasheet table")
            name = parts.safe_name(spec.part)
            if name not in defined:
                text, pins = parts.clamp_subckt(spec, name)
                defined[name] = ResolvedClamp("table", spec.part, name, text, pins, spec.source,
                                              assumptions=list(spec.assumptions))
            clamp = defined[name]
        if series is not None:
            try:
                series = float(series)
            except (TypeError, ValueError):
                raise ValueError(f"{where}: series_ohm must be a number") from None
            if not 0.0 <= series <= MAX_SERIES_OHM:
                raise ValueError(f"{where}: series_ohm must be 0 to {MAX_SERIES_OHM:g} ohm")
        lines = entry.get("lines") or []
        if not isinstance(lines, list) or not all(isinstance(n, str) and n for n in lines):
            raise ValueError(f"{where}: lines must be a list of net names")
        auto = " + ".join(x for x in (clamp.part if clamp else "",
                                      f"{series:g} ohm before the IC" if series is not None else "") if x)
        label = str(entry.get("label") or f"What if: {auto}")[:80]
        out.append(WhatIf(id=f"what_if_{i}", label=label, lines=[str(n) for n in lines],
                          clamp=clamp, series_ohm=series))
    return out


def _like(template: Segment | None, length: float, vias: int = 0) -> Segment:
    if template is not None and template.length_mm > 0:
        ps, z0 = template.td_ps / template.length_mm, template.z0_ohm
    else:
        ps, z0 = 6.0, (template.z0_ohm if template is not None else 50.0)
    return Segment(length_mm=max(length, 0.0), td_ps=max(length, 0.0) * ps, z0_ohm=z0, vias=vias)


def resolve_clamp(line: ExposedLine, vendor: dict[str, VendorModel], defined: dict[str, ResolvedClamp]) -> ResolvedClamp:
    key = parts._norm(line.clamp_part)
    vm = vendor.get(key)
    if vm is not None and vm.accepted:
        name = vm.subckt
        if name not in defined:
            defined[name] = ResolvedClamp("vendor", line.clamp_part, name, vm.text, vm.pins,
                                          f"uploaded model {vm.filename}", vendor=vm)
        return defined[name]
    spec = parts.lookup(line.clamp_part)
    kind = "table"
    extra: list[str] = []
    if spec is None:
        spec = parts.illustrative_clamp(line.clamp_part)
        kind = "illustrative"
        extra.append(f"{line.clamp_part or line.clamp_ref} is not in the datasheet table")
    if vm is not None and not vm.accepted:
        extra.append(f"the uploaded model for {vm.part} was rejected, so it was not used")
    name = parts.safe_name(spec.part + ("_ILL" if kind == "illustrative" else ""))
    if name not in defined:
        text, pins = parts.clamp_subckt(spec, name)
        defined[name] = ResolvedClamp(kind, spec.part, name, text, pins, spec.source or "illustrative",
                                      assumptions=list(spec.assumptions))
    base = defined[name]
    return ResolvedClamp(base.kind, base.part, base.subckt, base.definition, base.pins, base.source,
                         assumptions=base.assumptions + extra)


def _instance(line: ExposedLine, clamp: ResolvedClamp, kind_of) -> ClampInstance:
    if clamp.kind == "vendor" and clamp.vendor is not None:
        roles = roles_for(clamp.pins, clamp.vendor.pad_to_pin, line.clamp_pads, line.clamp_pad,
                          line.through_pad, kind_of)
    else:
        # A generic model's rail is supplied only when the part's rail pin is on a supply; an
        # unconnected rail floats behind the model's own gigaohm.
        roles = ["nc" if (pin == "rail" and line.clamp_rail_v is None) else pin for pin in clamp.pins]
    return ClampInstance(subckt=clamp.subckt, roles=roles, rail_v=line.clamp_rail_v)


def _reference_instance(reference: ResolvedClamp) -> ClampInstance:
    return ClampInstance(subckt=reference.subckt,
                         roles=["nc" if pin == "rail" else pin for pin in reference.pins])


def resolve_pin(line: ExposedLine, overrides: dict | None = None) -> parts.PinModel | None:
    if line.ic_pad is None:
        return None
    return parts.pin_model(line.ic_pad.ref, line.ic_pad.value, line.ic_pad.number, line.ic_supply_v, overrides)


def _what_if_fields(line: ExposedLine, w: WhatIf, laid: dict | None, kind_of) -> dict | None:
    """A what-if variant's circuit fields, or None when it changes nothing on this line."""
    has_ic = line.ic_pad is not None
    series = w.series_ohm if has_ic else None
    if w.clamp is None and series is None:
        return None
    if laid is not None:
        fields = dict(laid)
        if w.clamp is not None:
            fields["clamp"] = _instance(line, w.clamp, kind_of)
    elif w.clamp is not None:
        if not has_ic:
            return None
        # An unprotected line gets the clamp where the reference clamp goes: at the connector.
        tree = line.tree
        full = tree.ic_path or tree.trunk
        fields = dict(trunk=_like(full, 0.0), clamp_stub=_like(full, MOVED_CLAMP_STUB_MM),
                      ic_stub=_like(full, full.length_mm, full.vias), ground_nh=line.via_nh,
                      clamp=ClampInstance(subckt=w.clamp.subckt,
                                          roles=["nc" if p == "rail" else p for p in w.clamp.pins]),
                      ic_from_through=False)
    else:
        fields = dict(trunk=line.tree.trunk, clamp_stub=None, ic_stub=line.tree.ic_stub, ground_nh=0.0, clamp=None)
    if series is not None:
        # Replaces a resistor already after the clamp; otherwise it sits at the IC pin, at the
        # end of the routed path, where the whole stub is still in front of it.
        fields["ic_series_ohm"] = series
    return fields


def _circuits(line: ExposedLine, clamp: ResolvedClamp | None, reference: ResolvedClamp, kind_of,
              polarities: list[int], pin: parts.PinModel | None = None,
              what_ifs: list[WhatIf] | tuple = ()) -> list[tuple[str, Circuit]]:
    tree = line.tree
    has_ic = line.ic_pad is not None
    through = line.through_pad is not None
    base = dict(via_nh=line.via_nh, lead=line.lead,
                series_ohm=line.series_resistor[1] if line.series_resistor else None,
                ic_series_ohm=line.series_after[1] if line.series_after else None, ic_tail=line.ic_tail,
                has_ic=has_ic, supply_v=line.ic_supply_v, ic_from_through=through,
                net_c_nf=line.net_c_nf, pin=pin)
    variants: list[tuple[str, dict]] = []

    if clamp is not None:
        laid = dict(trunk=tree.trunk, clamp_stub=tree.clamp_stub, ic_stub=tree.ic_stub,
                    ground_nh=line.ground_nh, clamp=_instance(line, clamp, kind_of))
        variants.append(("as_laid_out", laid))
        if line.series_resistor is None:
            if through:
                ic_len = (tree.ic_stub.length_mm if tree.ic_stub else 0.0) + max(tree.trunk.length_mm - MOVED_CLAMP_STUB_MM, 0.0)
                moved = dict(laid, trunk=_like(tree.trunk, MOVED_CLAMP_STUB_MM), clamp_stub=_like(tree.trunk, 0.0),
                             ic_stub=_like(tree.ic_stub, ic_len, tree.ic_stub.vias if tree.ic_stub else 0))
            else:
                ic_path = tree.ic_path
                moved = dict(laid, trunk=_like(tree.trunk, 0.0),
                             clamp_stub=_like(tree.clamp_path or tree.trunk, MOVED_CLAMP_STUB_MM),
                             ic_stub=_like(ic_path, ic_path.length_mm, ic_path.vias) if ic_path else None)
            variants.append(("clamp_at_connector", moved))
        variants.append(("ideal_ground", dict(laid, ground_nh=IDEAL_GROUND_NH)))
    else:
        variants.append(("as_laid_out", dict(trunk=tree.trunk, clamp_stub=None, ic_stub=tree.ic_stub,
                                             ground_nh=0.0, clamp=None)))
        if has_ic:
            full = tree.ic_path or tree.trunk
            variants.append(("reference_clamp", dict(
                trunk=_like(full, 0.0), clamp_stub=_like(full, MOVED_CLAMP_STUB_MM),
                ic_stub=_like(full, full.length_mm, full.vias),
                ground_nh=line.via_nh, clamp=_reference_instance(reference), ic_from_through=False)))

    laid_fields = next((f for v, f in variants if v == "as_laid_out"), None) if clamp is not None else None
    for w in what_ifs:
        if not w.applies(line.net):
            continue
        fields = _what_if_fields(line, w, laid_fields, kind_of)
        if fields is not None:
            variants.append((w.id, fields))

    out = []
    n = 0
    for variant, fields in variants:
        for polarity in polarities:
            out.append((variant, Circuit(key=f"k{n}", polarity=polarity, **{**base, **fields})))
            n += 1
    return out


def _grid() -> np.ndarray:
    dense = np.linspace(0.0, 5e-9, WAVEFORM_POINTS * 2 // 3, endpoint=False)
    coarse = np.linspace(5e-9, END_S, WAVEFORM_POINTS - len(dense))
    return np.concatenate([dense, coarse])


def _time_beyond(t: np.ndarray, beyond: np.ndarray) -> float:
    """Total time, in ns, that a condition holds on the output grid."""
    if len(t) < 2:
        return 0.0
    dt = np.diff(t)
    return float(np.sum(dt[beyond[:-1] & beyond[1:]])) * 1e9


#: A pin within this of its absolute maximum has not reached it: the clamp model's own knee.
MARGIN_TOLERANCE_V = 0.05

PIN_STATUS = {
    "below_abs_max": "stays within its absolute maximum ratings",
    "within_rating": "exceeds its absolute maximum; its ESD structure takes no more than its rating proves",
    "beyond_rating": "exceeds its absolute maximum, and its ESD structure takes more than its rating proves",
    "unrated": "no datasheet ratings for this pin",
}


def _limits(v: np.ndarray, t: np.ndarray, pin: parts.PinModel) -> tuple[float | None, float]:
    """(margin to the nearer absolute maximum, negative when past it; ns spent past it)."""
    margins, over = [], np.zeros(len(t), dtype=bool)
    if pin.abs_max_v is not None:
        margins.append(pin.abs_max_v - float(v.max()))
        over |= v > pin.abs_max_v + MARGIN_TOLERANCE_V
    if pin.abs_min_v is not None:
        margins.append(float(v.min()) - pin.abs_min_v)
        over |= v < pin.abs_min_v - MARGIN_TOLERANCE_V
    return (min(margins) if margins else None), _time_beyond(t, over)


def _margin(vp: np.ndarray, ip: np.ndarray, t: np.ndarray, pin: parts.PinModel, kv: float,
            v_open: np.ndarray | None = None) -> dict:
    """How close the pin came to its absolute maximum ratings, and what its ESD structure took.

    A pin whose ESD structure is not published is simulated twice. With the structure not
    conducting (``v_open``), the pin shows the voltage the board's own protection holds it to:
    within the absolute maximum, the structure never conducts and the pin is fine whatever it
    is. With the structure conducting from the absolute maximum (``vp``, ``ip``), the pin takes
    the most current it could. A pin rated for system-level discharge (a CAN bus pin's IEC
    rating) is within it at any level up to that rating. Otherwise what it is proven to survive
    is the HBM test, and the charge through the pin is compared with the HBM charge, 100 pF x
    V_HBM. The peak current is compared with the HBM peak (V_HBM / 1.5 kOhm) for reference only:
    a contact discharge's first peak rises in under a nanosecond, far faster than HBM, so a peak
    ratio over 1 is common on pins that survive.
    """
    held = v_open if v_open is not None else vp
    out: dict = {"v_pin_max_v": round(float(held.max()), 2), "v_pin_min_v": round(float(held.min()), 2)}
    if v_open is not None:
        out["v_pin_conducting_max_v"] = round(float(vp.max()), 2)
        out["v_pin_conducting_min_v"] = round(float(vp.min()), 2)
    margin, beyond_ns = _limits(held, t, pin)
    if margin is not None:
        out["v_margin_v"] = round(margin, 2)
        out["ns_beyond_abs_max"] = round(beyond_ns, 2)
    charge_uc = float(_integrate(np.abs(ip), t)) * 1e6
    out["q_pin_uc"] = round(charge_uc, 4)
    if pin.i_rating_a:
        out["i_ratio"] = round(float(np.abs(ip).max()) / pin.i_rating_a, 3)
        out["q_ratio"] = round(charge_uc / (parts.HBM_CHARGE_PF * 1e-6 * pin.hbm_v), 3)
    if not pin.known or margin is None:
        out["pin_status"] = "unrated"
    elif margin >= -MARGIN_TOLERANCE_V:
        out["pin_status"] = "below_abs_max"
    elif pin.iec_contact_kv:
        out["pin_status"] = "within_rating" if kv <= pin.iec_contact_kv else "beyond_rating"
        out["rating_basis"] = f"rated for {pin.iec_contact_kv:g} kV contact discharge"
    elif pin.hbm_v:
        out["pin_status"] = "within_rating" if out["q_ratio"] <= 1.0 else "beyond_rating"
        out["rating_basis"] = f"charge against HBM {pin.hbm_v:g} V (100 pF)"
    else:
        # Past a datasheet's absolute maximum, with no ESD rating to judge the charge against.
        out["pin_status"] = "unrated"
        out["rating_basis"] = "past its absolute maximum; the datasheet states no ESD rating"
    return out


def _metrics(result: ngspice.Waveforms, circuit: Circuit, source_peak_a: float, kv: float = 0.0,
             open_twin: Circuit | None = None) -> dict:
    v = circuit.vectors()
    t = result.time
    out: dict = {}

    def signed_peak(name: str) -> float:
        arr = result[v[name]]
        return float(arr[int(np.argmax(np.abs(arr)))])

    if "v_pin" in v:
        vp, ip = result[v["v_pin"]], result[v["i_pin"]]
        out["v_pin_peak_v"] = round(signed_peak("v_pin"), 2)
        out["i_pin_peak_a"] = round(signed_peak("i_pin"), 3)
        out["e_pin_uj"] = round(abs(float(_integrate(vp * ip, t))) * 1e6, 3)
        if circuit.pin is not None:
            v_open = result[open_twin.vectors()["v_pin"]] if open_twin is not None else None
            out.update(_margin(vp, ip, t, circuit.pin, kv, v_open))
    if "v_clamp" in v:
        out["v_clamp_peak_v"] = round(signed_peak("v_clamp"), 2)
        out["i_clamp_peak_a"] = round(signed_peak("i_clamp"), 3)
    out["v_connector_peak_v"] = round(signed_peak("v_connector"), 1)
    # Judged at the connector, not by how much current the clamp takes: a series resistor in
    # front of a clamp rightly limits that current, and the first version of this test called
    # every R-clamp on a real board unclamped. What "nothing takes the current" really means is
    # that the line barely loads the generator, so the connector reaches its open-circuit voltage.
    open_circuit_v = source_peak_a * GENERATOR_OHM
    out["unclamped"] = abs(out["v_connector_peak_v"]) > UNCLAMPED_OPEN_CIRCUIT_SHARE * open_circuit_v
    return out


def simulate_line(line: ExposedLine, clamp: ResolvedClamp | None, reference: ResolvedClamp, level: int,
                  polarities: list[int], kind_of, pin: parts.PinModel | None = None,
                  what_ifs: list[WhatIf] | tuple = ()) -> dict:
    spec = waveforms.CONTACT_LEVELS[level]
    samples = waveforms.esd_samples(spec.kv, end_s=END_S)
    if pin is None:
        pin = resolve_pin(line)
    circuits = _circuits(line, clamp, reference, kind_of, polarities, pin, what_ifs)
    # Every subcircuit a circuit uses, defined once.
    known = {c.subckt: c.definition for c in (clamp, reference, *(w.clamp for w in what_ifs)) if c is not None}
    used = {c.clamp.subckt for _, c in circuits if c.clamp is not None}
    definitions = [known[name] for name in sorted(used) if name in known]
    labels = {**VARIANT_LABELS, **{w.id: w.label for w in what_ifs}}

    # A pin whose ESD structure is unpublished gets a twin of every circuit with the structure
    # not conducting: the voltage the board's protection alone holds the pin to.
    twins: dict[str, Circuit] = {}
    if pin is not None and not pin.supply_diode:
        held = dataclasses.replace(pin, esd_structure=False)
        twins = {c.key: dataclasses.replace(c, key=f"{c.key}o", pin=held) for _, c in circuits}

    def run(with_twins: dict[str, Circuit]) -> ngspice.Waveforms:
        text = build([c for _, c in circuits] + list(with_twins.values()), definitions, samples, END_S,
                     OUTPUT_STEP_S, MAX_STEP_S, title=f"{line.net} at {line.connector}")
        return ngspice.run(text, expect_end_s=END_S)

    fallback_note = None
    try:
        result = run(twins)
    except ngspice.SimulationError:
        if not twins:
            raise
        # The twin is a pin with almost nothing on it, the stiffest circuit in the deck; when it
        # alone stops the run, the conducting circuits still say what the pin takes.
        twins = {}
        result = run(twins)
        fallback_note = ("the run with the pin's ESD structure not conducting did not converge, so the "
                         "margin is from the conducting run and reads no worse than about the abs max")

    grid = _grid()
    by_variant: dict[str, list[tuple[Circuit, dict]]] = {}
    for variant, circuit in circuits:
        by_variant.setdefault(variant, []).append(
            (circuit, _metrics(result, circuit, spec.peak_a, spec.kv, twins.get(circuit.key))))

    def severity(item) -> float:
        _, m = item
        if m.get("pin_status", "unrated") != "unrated":
            # The worst polarity is the one that comes closest to the pin's own rating: a pin
            # rated -0.3 to 40 V is closer to its limit at -5 V than at +20 V. Past the rating,
            # what the ESD structure takes decides.
            if m["v_margin_v"] >= 0:
                return -m["v_margin_v"] - 1e3
            return m.get("q_ratio", 0.0) + (1e3 if m["pin_status"] == "beyond_rating" else 0.0)
        return abs(m.get("v_pin_peak_v", m.get("v_clamp_peak_v", m["v_connector_peak_v"])))

    variants_out = []
    for variant, runs in by_variant.items():
        circuit, worst = max(runs, key=severity)
        entry = {"id": variant, "label": labels[variant],
                 "worst_polarity": "positive" if circuit.polarity > 0 else "negative", **worst}
        vecs = circuit.vectors()
        if "v_pin" in vecs:
            entry["v_pin"] = [round(float(x), 3) for x in np.interp(grid, result.time, result[vecs["v_pin"]])]
        if "i_clamp" in vecs:
            entry["i_clamp"] = [round(float(x), 4) for x in np.interp(grid, result.time, result[vecs["i_clamp"]])]
        variants_out.append(entry)

    out = {"variants": variants_out, "t_ns": [round(float(x) * 1e9, 4) for x in grid]}
    if fallback_note:
        out["pin_note"] = fallback_note
    return out


def reference_clamp() -> ResolvedClamp:
    spec = parts.illustrative_clamp()
    name = parts.safe_name(spec.part + "_REF")
    text, pins = parts.clamp_subckt(spec, name)
    return ResolvedClamp("illustrative", spec.part, name, text, pins, spec.source or "illustrative",
                         assumptions=list(spec.assumptions))


def simulate(lines: list[ExposedLine], level: int, polarities: list[int], vendor: dict[str, VendorModel],
             transform, kind_of, progress=None, check_stop=None, pin_overrides: dict | None = None,
             not_simulated: list[dict] | None = None, what_ifs: list[WhatIf] | tuple = ()) -> dict:
    spec = waveforms.CONTACT_LEVELS[level]
    defined: dict[str, ResolvedClamp] = {}
    reference = reference_clamp()

    out_lines = []
    for i, line in enumerate(lines):
        if check_stop:
            check_stop()
        if progress:
            progress(i, len(lines), line)
        clamp = resolve_clamp(line, vendor, defined) if line.clamp_ref else None
        pin = resolve_pin(line, pin_overrides)
        x, y = transform.pt(line.connector_pad.x, line.connector_pad.y)
        resistors = [{"ref": r[0], "ohm": r[1], "position": position}
                     for r, position in ((line.series_resistor, "before_clamp"), (line.series_after, "after_clamp"))
                     if r is not None]
        entry = {
            "net": line.net,
            "connector": {"ref": line.connector, "pad": line.connector_pad.number},
            "x": round(x, 3), "y": round(y, 3),
            "clamp": None if clamp is None else {
                "ref": line.clamp_ref, "pad": line.clamp_pad.number, "part": line.clamp_part,
                "model": clamp.kind, "source": clamp.source, "assumptions": clamp.assumptions,
            },
            "series_resistor": resistors[0] if resistors else None,
            "series_resistors": resistors,
            "through": None if line.through_pad is None else {"ref": line.through_pad.ref, "pad": line.through_pad.number},
            "ic": None if line.ic_pad is None else {"ref": line.ic_pad.ref, "pad": line.ic_pad.number,
                                                     "part": line.ic_pad.value,
                                                     "supply": line.ic_supply_net, "supply_v": line.ic_supply_v,
                                                     "pin_model": pin.as_dict() if pin else None},
            "geometry": {
                "routed": line.tree.routed,
                "trunk": line.tree.trunk.as_dict(),
                "clamp_stub": line.tree.clamp_stub.as_dict() if line.tree.clamp_stub else None,
                "ic_stub": line.tree.ic_stub.as_dict() if line.tree.ic_stub else None,
                "lead": line.lead.as_dict() if line.lead else None,
                "ic_tail": line.ic_tail.as_dict() if line.ic_tail else None,
                "clamp_ground_mm": round(line.ground_gap_mm, 2),
                "clamp_ground_nh": round(line.ground_nh, 3),
                "via_nh": round(line.via_nh, 3),
                "net_c_nf": round(line.net_c_nf, 2),
            },
            "notes": list(line.notes),
        }
        try:
            sim = simulate_line(line, clamp, reference, level, polarities, kind_of, pin, what_ifs)
            note = sim.pop("pin_note", None)
            if note:
                entry["notes"].append(note)
            entry.update(sim)
        except ngspice.SimulationError as exc:
            log.warning("simulation of %s failed: %s", line.net, exc)
            entry["error"] = str(exc)
        out_lines.append(entry)

    return {
        "format_version": FORMAT_VERSION,
        "standard": waveforms.STANDARD,
        "discharge": "contact",
        "level": level,
        "kv": spec.kv,
        "polarities": ["positive" if p > 0 else "negative" for p in polarities],
        "source_check": waveforms.conformance(level),
        "reference_clamp": {"part": reference.part, "model": reference.kind, "assumptions": reference.assumptions},
        "lines": out_lines,
        "not_simulated": list(not_simulated or []),
        "models": [vm.as_dict() for vm in vendor.values()],
        "what_if": [w.as_dict() for w in what_ifs],
    }
