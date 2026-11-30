"""Datasheet limits and input structure of IC pins a discharge can reach, keyed by part number.

The generic pin (a CMOS input with a diode to its supply and one from ground) is wrong for most
pins that face a connector: a current-sense input rated to 40 V has no diode to its 3.3 V
supply, a CAN bus pin rides a +-58 V common mode, and a USB switch is 5.5 V tolerant. Modeled as
a CMOS input, each of them takes amps through a diode that does not exist. This table says,
per pin, which structure the datasheet describes and what the pin is rated to, so a result can
show margin against the pin's own limit instead of raw current.

Every value is read from the manufacturer's datasheet, and every entry names the datasheet and
its revision. Nothing is filled in from memory: a value the datasheet does not state is absent,
and the pin model says what it assumed instead. Read on 2026-11-29.

Entry fields:

  manufacturer, datasheet (URL), revision, package (the pin numbers below are for it)
  hbm_v        HBM rating for all pins (JS-001), when stated
  groups       list of pin groups that share a structure and limits:
      pins         package pin number -> datasheet pin name
      kind         "cmos" | "hv-input" | "bus" | "switch" | "power" (see parts.PIN_KINDS)
      abs_min_v, abs_max_v   absolute maximum ratings for the pin, to ground
      abs_max_above_supply_v  for a limit that follows the rail ("(V+) + 0.5 V"): the upper limit
                   is the pin's supply plus this, used when abs_max_v is absent
      c_pf         pin capacitance, when stated (the generic 5 pF otherwise)
      hbm_v        a pin-specific HBM rating (CAN bus pins), overriding the part's
      iec_contact_kv   a system-level contact discharge rating for the pin itself, in kV
      gnd_diode    True when the datasheet states a clamp current below ground, False when the
                   pin is rated far below ground; absent = assumed from abs_min_v
      notes        what affects modeling

``CONNECTORS`` lists connector pads a cable cannot reach: the chip side of integrated magnetics
and LEDs inside a jack. A discharge on the cable arrives at the cable side, which is not on the
board, so injecting at these pads overstates what reaches the IC.
"""

from __future__ import annotations

PINS: dict[str, dict] = {
    "INA226": {
        "manufacturer": "Texas Instruments",
        "datasheet": "https://www.ti.com/lit/ds/symlink/ina226.pdf",
        "revision": "SBOS547C, revised August 2026",
        "package": "DGS (VSSOP-10)",
        "hbm_v": 2500,
        "groups": [{
            "pins": {"10": "IN+", "9": "IN-", "8": "VBUS"},
            "kind": "hv-input",
            "abs_min_v": -0.3, "abs_max_v": 40.0,
            "notes": "IN+/IN- common mode -0.3 to 40 V and VBUS -0.3 to 40 V whatever VS is, so there "
                     "is no diode to the supply. 5 mA input current into any pin (DC). Section 7.1: an "
                     "excessive dV/dt can trigger the internal ESD protection; 10 ohm in series with "
                     "each input protects it up to the 40 V rating. Pin capacitance is not stated.",
        }],
    },
    "TCAN1044": {
        "manufacturer": "Texas Instruments",
        "datasheet": "https://www.ti.com/lit/ds/symlink/tcan1044-q1.pdf",
        "revision": "TCAN1044-Q1 SLLSF17D, revised March 2025 (covers the V variant)",
        "package": "D (SOIC-8) and DRB (VSON-8)",
        "hbm_v": 3000,
        "groups": [{
            "pins": {"7": "CANH", "6": "CANL"},
            "kind": "bus",
            "abs_min_v": -58.0, "abs_max_v": 58.0,
            "c_pf": 20.0,
            "hbm_v": 10000,
            "iec_contact_kv": 8.0,
            "gnd_diode": False,
            "notes": "CANH/CANL -58 to 58 V. HBM 10 kV on CANH/CANL (3 kV other pins); system ESD "
                     "8 kV contact, 15 kV air, powered (SAE J2962-2). C_I 20 pF max to ground. The "
                     "on-die clamp's trigger voltage and I-V are not stated. The datasheet cites ISO 10650 "
                     "for the system test; its 8 kV contact rating is taken as equivalent to IEC "
                     "61000-4-2 contact at 8 kV.",
        }],
    },
    "TS3USB221": {
        "manufacturer": "Texas Instruments",
        "datasheet": "https://www.ti.com/lit/ds/symlink/ts3usb221.pdf",
        "revision": "SCDS220M, revised November 2024",
        "package": "RSE (UQFN-10) and DRC (VSON-10)",
        "hbm_v": 2000,
        "groups": [{
            "pins": {"1": "1D+", "2": "1D-", "3": "2D+", "4": "2D-", "7": "D-", "8": "D+"},
            "kind": "switch",
            "abs_min_v": -0.5, "abs_max_v": 7.0,
            "c_pf": 6.0,
            "gnd_diode": True,
            "notes": "Switch I/O -0.5 to 7 V, 5.5 V tolerant at any VCC (no diode to VCC); I/O clamp "
                     "current -50 mA below 0 V. Cio(ON) 6 pF max. HBM 2 kV, CDM 1.5 kV.",
        }],
    },
    "STM32H563": {
        "manufacturer": "STMicroelectronics",
        "datasheet": "https://www.st.com/resource/en/datasheet/stm32h563zi.pdf",
        "revision": "DS14258 Rev 6",
        "package": "LQFP144 (STM32H563ZxT)",
        "hbm_v": 2000,
        "groups": [
            {
                "pins": {"10": "PF0", "11": "PF1", "77": "PD8", "78": "PD9", "82": "PD13", "105": "PA13",
                         "109": "PA14", "119": "PD5", "122": "PD6", "26": "PC0", "28": "PC2"},
                "kind": "hv-input",
                "abs_min_v": -0.3, "abs_max_v": 6.0,
                "c_pf": 5.0,
                "gnd_diode": True,
                "notes": "FT pins (FT_f, FT_h, FT_fh, FT_sh, FT_a; Table 14). Table 17: VIN on FT_xxx pins "
                         "VSS - 0.3 to min(min(VDD, VDDA, VDDUSB, VDDIO2) + 4.0, 6.0) V, so 6.0 V when powered "
                         "at 2 V or more and 4.0 V unpowered; 6.0 V is used. Table 18: positive injection "
                         "(VIN > VDDIO) is not possible on FT and TT pins, so no diode to VDD; negative "
                         "injection -5 mA max. Above 4 V the internal pull-up/down must be off. CIO 5 pF. "
                         "Table 55: HBM 2000 V (class 2) for packages without SMPS, and for every pin but "
                         "VFBSMPS on those with it; CDM 500 V. Only the pins listed are in the table; the "
                         "others stay generic.",
            },
            {
                "pins": {"25": "NRST"},
                "kind": "hv-input",
                "abs_min_v": -0.3, "abs_max_v": 4.0,
                "c_pf": 5.0,
                "gnd_diode": True,
                "notes": "RST pin: Table 17 'any other pins' VSS - 0.3 to 4.0 V; Table 18 lists NRST with "
                         "the FT/TT pins (no positive injection, -5 mA negative).",
            },
        ],
    },
    "ICE40UP5K": {
        "manufacturer": "Lattice Semiconductor",
        "datasheet": "https://www.latticesemi.com/view_document?document_id=51968",
        "revision": "FPGA-DS-02008-2.4, February 2025",
        "package": "SG48 (QFN-48)",
        "groups": [{
            "pins": {"12": "IOB_22a", "13": "IOB_24a", "18": "IOB_31b", "19": "IOB_29b"},
            "kind": "cmos",
            "abs_min_v": -0.5, "abs_max_v": 3.6,
            "c_pf": 6.0,
            "notes": "Table 4.1: I/O tri-state voltage applied -0.5 to 3.60 V (an absolute limit, not "
                     "VCCIO-relative). Table 4.5 note 4: input pins are clamped to VCCIO and GND by a diode. "
                     "C1 I/O capacitance 6 pF. Section 4.8 gives no ESD rating ('contact Lattice'), so "
                     "there is no HBM figure and no charge ratio. Only the pins listed are in the table; "
                     "every bank I/O has the same structure (the RGB and IRLED pins differ).",
        }],
    },
    "TPS2116": {
        "manufacturer": "Texas Instruments",
        "datasheet": "https://www.ti.com/lit/ds/symlink/tps2116.pdf",
        "revision": "SLVSFG1A, revised May 2021",
        "package": "DRL (SOT-583-8)",
        "hbm_v": 2000,
        "groups": [{
            "pins": {"2": "VOUT", "7": "VOUT", "3": "VIN1", "6": "VIN2"},
            "kind": "power",
            "abs_min_v": -0.3, "abs_max_v": 6.0,
            "notes": "VIN1, VIN2 and VOUT -0.3 to 6 V; 2.5 A, 4 A pulsed (1 ms). HBM 2 kV, CDM 500 V. "
                     "Pin capacitance and the internal clamp are not stated.",
        }],
    },
    "TPS25947": {
        "manufacturer": "Texas Instruments",
        "datasheet": "https://www.ti.com/lit/ds/symlink/tps25947.pdf",
        "revision": "SLVSFC9C, revised May 2026",
        "package": "RPW (VQFN-10)",
        "hbm_v": 2000,
        "groups": [
            {
                "pins": {"5": "IN"},
                "kind": "power",
                "abs_min_v": -15.0, "abs_max_v": 28.0,
                "gnd_diode": False,
                "notes": "IN max(-15, VOUT - 21) to 28 V; -15 V used. Input slew rate 100 V/us rising. "
                         "HBM 2 kV, CDM 500 V.",
            },
            {
                "pins": {"6": "OUT"},
                "kind": "power",
                "abs_min_v": -0.3, "abs_max_v": 28.0,
                "notes": "OUT -0.3 to min(28, VIN + 21) V; -0.8 V allowed for under 1 us. HBM 2 kV.",
            },
        ],
    },
    "LSF0108": {
        "manufacturer": "Nexperia",
        "datasheet": "https://assets.nexperia.com/documents/data-sheet/LSF0108_Q100.pdf",
        "revision": "LSF0108-Q100 Rev. 3.1, 25 July 2024",
        "package": "DHVQFN20 (SOT764-1) and TSSOP20 (SOT360-1), same pin numbers",
        "hbm_v": 2000,
        "groups": [{
            "pins": {"3": "A1", "4": "A2", "5": "A3", "6": "A4", "7": "A5", "8": "A6", "9": "A7", "10": "A8",
                     "18": "B1", "17": "B2", "16": "B3", "15": "B4", "14": "B5", "13": "B6", "12": "B7",
                     "11": "B8"},
            "kind": "switch",
            "abs_min_v": -0.5, "abs_max_v": 7.0,
            "c_pf": 5.3,
            "notes": "Table 4: VI -0.5 to +7.0 V on refA, refB, An, Bn and EN, referenced to GND (not to "
                     "the reference pins), so there is no diode to a supply; input clamping current -50 mA "
                     "for VI < 0 V, so a junction from ground conducts. I/O channel current 128 mA max. "
                     "Features: 5 V tolerant I/O, HBM JS-001 class 2 exceeds 2000 V, CDM exceeds 1000 V. "
                     "Table 6: Cio(on) 5.3 pF typ, 12.5 pF max; Cio(off) 2.6 pF typ.",
        }],
    },
    "OPA2992": {
        "manufacturer": "Texas Instruments",
        "datasheet": "https://www.ti.com/lit/ds/symlink/opa2992.pdf",
        "revision": "SBOSA10F, revised March 2024",
        "package": "D (SOIC-8), dual",
        "hbm_v": 2500,
        "groups": [
            {
                "pins": {"3": "IN1+", "2": "IN1-", "5": "IN2+", "6": "IN2-"},
                "kind": "cmos",
                "abs_min_v": -0.5, "abs_max_above_supply_v": 0.5,
                "c_pf": 1.0,
                "notes": "Section 5.1: signal input pins (V-) - 0.5 to (V+) + 0.5 V, 10 mA; note 3: input "
                         "pins are diode-clamped to the power-supply rails, and inputs that swing more than "
                         "0.5 V beyond the rails must be current limited to 10 mA. The limits follow the "
                         "rails: the upper limit is set as supply + 0.5 V at the pin's positive supply, and the "
                         "lower as -0.5 V to ground, which is conservative on a split supply (V- below "
                         "ground allows more). "
                         "HBM 2.5 kV, CDM 1.5 kV (5.2). Common-mode input impedance 6 TOhm || 1 pF, "
                         "differential 100 MOhm || 9 pF (5.7).",
            },
            {
                "pins": {"1": "OUT1", "7": "OUT2"},
                "kind": "cmos",
                "abs_min_v": -0.5, "abs_max_above_supply_v": 0.5,
                "notes": "Outputs: section 5.1 gives only 'output short-circuit: continuous' and no voltage "
                         "limit or clamp structure; modeled like the inputs (diodes to the rails), which is "
                         "an assumption, with the inputs' rail-relative limits. HBM 2.5 kV applies to all pins.",
            },
        ],
    },
    "SY6280": {
        "manufacturer": "Silergy",
        "datasheet": "https://static.chipdip.ru/lib/008/DOC013008826.pdf",
        "revision": "SY6280/A Rev1.0C",
        "package": "SOT23-5 (SY6280AAC, SY6280AAAC)",
        "hbm_v": 2000,
        "groups": [
            {
                "pins": {"1": "OUT", "5": "IN"},
                "kind": "power",
                "abs_min_v": -0.3, "abs_max_v": 6.0,
                "notes": "All pins -0.3 to 6 V. Reverse blocking with no body diode: OUT can be forced "
                         "above IN at shutdown, so OUT has no path to IN. HBM 2 kV, MM 200 V. The SY6280 "
                         "discharges OUT through 120 ohm at shutdown (not the A variant). Pin capacitance "
                         "and the internal clamp are not stated. silergy.com needs a login; Silergy's "
                         "PDF read from a distributor copy (Rev 0.3, a preliminary spec, gives the "
                         "same 6 V and 2 kV).",
            },
            {
                "pins": {"4": "EN"},
                "kind": "hv-input",
                "abs_min_v": -0.3, "abs_max_v": 6.0,
                "notes": "All pins -0.3 to 6 V; recommended 0 to 5.5 V for every pin but IN, independent "
                         "of IN, so no diode from EN to IN is assumed. EN leakage 1 uA max at 5 V.",
            },
        ],
    },
}

CONNECTORS: dict[str, dict] = {
    "HR911105A": {
        "manufacturer": "HanRun",
        "datasheet": "https://www.lcsc.com/product-detail/C12074.html",
        "revision": "HR911105A REV A/2",
        "isolated": {
            "1": "chip side of the integrated magnetics (TD+)",
            "2": "chip side of the integrated magnetics (TD-)",
            "3": "chip side of the integrated magnetics (RD+)",
            "4": "chip-side center tap",
            "5": "chip-side center tap",
            "6": "chip side of the integrated magnetics (RD-)",
            "9": "LED inside the jack",
            "10": "LED inside the jack",
            "11": "LED inside the jack",
            "12": "LED inside the jack",
        },
        "notes": "1500 Vrms isolation, UTP side to chip side. The cable side ends in 4 x 75 ohm and "
                 "1000 pF 2 kV to CHS GND (pin 8); none of the cable pins reach the board.",
    },
}
