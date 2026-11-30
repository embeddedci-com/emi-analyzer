"""Datasheet parameters for protection parts, keyed by part number.

Every value here is read from the manufacturer's datasheet, and every entry names the datasheet
and its revision. Nothing is filled in from memory or typical values: a field the datasheet
does not state is absent, and the model built from the entry says what it assumed instead.

The set is the parts found on the boards this analyzer was calibrated against. Read on
2026-09-11; where the manufacturer's site refused the download, the manufacturer's own PDF was
read from a distributor copy, and ``notes`` says so -- a newer revision may exist. TPD4E05U06,
SMAJ22CA, ESD2CAN36, H24VNT2B and SRV05-4A were added on 2026-11-29, and TPD4E02B04, ESD224
and ESD8004 the same day (low-clamping USB arrays); USBLC6-2SC6's notes were
extended the same day from its datasheet's application section;
the two Hongjiacheng parts from the manufacturer's PDFs as LCSC hosts them.

Entry fields (all optional except topology and source):

  manufacturer, datasheet (URL), revision
  topology      "tvs-uni" | "tvs-bi" | "steering-array" | "rail-clamp"
  pins          package pin number -> role ("io:1", "gnd", "rail", ...)
  feedthrough   pin -> pin, for arrays whose line passes through the package (the IC sits on
                the other pin's net)
  v_br_v        breakdown voltage the model uses: the typical when stated, otherwise the midpoint
                of min and max, otherwise the min -- ``v_br_basis`` says which
  i_t_ma        breakdown test current
  v_c_points    [[amps, volts, "conditions"], ...] maximum clamping voltage
  c_j_pf        line capacitance (typical when stated, otherwise the maximum)
  v_f_points    [[amps, volts], ...] diode forward voltage (maximum)
  notes         what affects modeling
"""

from __future__ import annotations

TABLE: dict[str, dict] = {
    "USBLC6-2SC6": {
        "manufacturer": "STMicroelectronics",
        "datasheet": "https://www.st.com/resource/en/datasheet/usblc6-2.pdf",
        "revision": "Doc ID 11265 Rev 5, October 2011",
        "topology": "steering-array",
        "pins": {"1": "io:1", "2": "gnd", "3": "io:2", "4": "io:2", "5": "rail", "6": "io:1"},
        "feedthrough": {"1": "6", "6": "1", "3": "4", "4": "3"},
        "v_br_v": 6.0, "v_br_basis": "min, VBUS to GND (the rail TVS)", "i_t_ma": 1.0,
        "v_c_points": [[1.0, 12.0, "8/20 µs, I/O to GND"], [5.0, 17.0, "8/20 µs, I/O to GND"]],
        "c_j_pf": 2.5,
        "v_f_points": [[0.01, 1.1]],
        "notes": "st.com timed out; ST's Rev 5 PDF read from a distributor copy (rechecked "
                 "2026-11-29: the copies LCSC serves are still Rev 5). Pins 1/6 and 3/4 are the "
                 "same internal line (flow-through layout, Figure 18). C I/O-GND 2.5 pF typ, 3.5 pF "
                 "max at 1.65 V. Clamping is 8/20 us only; no TLP data. IEC 61000-4-2 15 kV contact "
                 "in Table 1 (8 kV contact on page 1). VBUS (pin 5) goes to the 5 V supply with "
                 "CBUS = 100 nF at the pin (Figures 14 and 18); unconnected, the rail TVS is not "
                 "in the path to ground. Figure 17 gives ST's PSpice cell: Dlow GND->I/O (CJO 0.9p, "
                 "RS 0.2), Dhigh I/O->VBUS (CJO 2.0p, RS 0.52), Dzener GND->VBUS (BV 7.3, CJO 40p, "
                 "RS 0.84), all M 0.3333 VJ 0.6 TT 0.1u; L I/O 750p, R I/O 110m, L GND 550p, "
                 "R GND 60m.",
    },
    "USBLC6-4SC6": {
        "manufacturer": "STMicroelectronics",
        "datasheet": "https://www.st.com/resource/en/datasheet/usblc6-4.pdf",
        "revision": "Doc ID 11068 Rev 4, September 2011",
        "topology": "steering-array",
        "pins": {"1": "io:1", "2": "gnd", "3": "io:2", "4": "io:3", "5": "rail", "6": "io:4"},
        "v_br_v": 6.0, "v_br_basis": "min, VBUS to GND (the rail TVS)", "i_t_ma": 1.0,
        "v_c_points": [[1.0, 12.0, "8/20 µs, I/O to GND"], [5.0, 17.0, "8/20 µs, I/O to GND"]],
        "c_j_pf": 3.0,
        "v_f_points": [[0.01, 0.86]],
        "notes": "st.com timed out; ST's Rev 4 PDF read from a distributor copy.",
    },
    "PESD5V0S1BA": {
        "manufacturer": "Nexperia",
        "datasheet": "https://assets.nexperia.com/documents/data-sheet/PESD5V0S1BA.pdf",
        "revision": "v.6, 26 April 2024",
        "topology": "tvs-bi",
        "pins": {"1": "io:1", "2": "gnd"},
        "v_br_v": 7.5, "v_br_basis": "midpoint of 5.5 V min and 9.5 V max", "i_t_ma": 1.0,
        "v_c_points": [[1.0, 10.0, "8/20 µs, pin 1 to pin 2"], [12.0, 14.0, "8/20 µs, pin 1 to pin 2"]],
        "c_j_pf": 35.0,
        "notes": "Symmetric bidirectional device; the 50 Ω differential resistance at 1 mA is a "
                 "low-current slope, not an ESD dynamic resistance, and is not used.",
    },
    "PESD3V3L4UG": {
        "manufacturer": "Nexperia",
        "datasheet": "https://assets.nexperia.com/documents/data-sheet/PESDXL4UF_G_W.pdf",
        "revision": "PESDxL4UF/UG/UW Rev. 04, 28 February 2008",
        "topology": "tvs-uni",
        "pins": {"1": "io:1", "2": "gnd", "3": "io:2", "4": "io:3", "5": "io:4"},
        "v_br_v": 5.6, "v_br_basis": "typical", "i_t_ma": 1.0,
        "v_c_points": [[1.0, 8.0, "8/20 µs, I/O to pin 2"], [3.0, 12.0, "8/20 µs, I/O to pin 2"]],
        "c_j_pf": 22.0,
        "notes": "Four unidirectional diodes, common anode on pin 2.",
    },
    "SRV05-4": {
        "manufacturer": "Semtech",
        "datasheet": "https://www.semtech.com/products/circuit-protection/tvs-diodes/srv05-4",
        "revision": "Revision 01/18/2008",
        "topology": "steering-array",
        "pins": {"1": "io:1", "2": "gnd", "3": "io:2", "4": "io:3", "5": "rail", "6": "io:4"},
        "v_br_v": 6.0, "v_br_basis": "min, pin 5 to pin 2 (the rail TVS)", "i_t_ma": 1.0,
        "v_c_points": [[1.0, 12.5, "8/20 µs, I/O to ground"], [5.0, 17.5, "8/20 µs, I/O to ground"]],
        "c_j_pf": 3.0,
        "v_f_points": [[0.015, 1.2]],
        "notes": "Semtech's 2008 PDF read from a distributor copy; the product page lists a "
                 "2018-12-15 revision that could not be retrieved. Rated to 12 A, tabulated to 5 A.",
    },
    "SMAJ5.0A": {
        "manufacturer": "Littelfuse",
        "datasheet": "https://www.littelfuse.com/products/tvs-diodes/surface-mount/smaj",
        "revision": "SMAJ Series, revised 02/22/22",
        "topology": "tvs-uni",
        "v_br_v": 6.7, "v_br_basis": "midpoint of 6.4 V min and 7.0 V max", "i_t_ma": 10.0,
        "v_c_points": [[43.5, 9.2, "10/1000 µs rating basis"]],
        "v_f_points": [[25.0, 3.5]],
        "notes": "littelfuse.com refused the download; Littelfuse's PDF read from a distributor copy. "
                 "Clamping is on the 10/1000 µs basis, not 8/20 µs. Capacitance is graph-only.",
    },
    "SMAJ22A": {
        "manufacturer": "Littelfuse",
        "datasheet": "https://www.littelfuse.com/products/tvs-diodes/surface-mount/smaj",
        "revision": "SMAJ Series, revised 02/22/22",
        "topology": "tvs-uni",
        "v_br_v": 25.65, "v_br_basis": "midpoint of 24.4 V min and 26.9 V max", "i_t_ma": 1.0,
        "v_c_points": [[11.3, 35.5, "10/1000 µs rating basis"]],
        "v_f_points": [[25.0, 3.5]],
        "notes": "Same datasheet and caveats as SMAJ5.0A.",
    },
    "SMAJ36CA": {
        "manufacturer": "Littelfuse",
        "datasheet": "https://www.littelfuse.com/products/tvs-diodes/surface-mount/smaj",
        "revision": "SMAJ Series, revised 02/22/22",
        "topology": "tvs-bi",
        "pins": {"1": "io:1", "2": "gnd"},
        "v_br_v": 42.1, "v_br_basis": "midpoint of 40 V min and 44.2 V max", "i_t_ma": 1.0,
        "v_c_points": [[6.9, 58.1, "10/1000 µs rating basis, both polarities"]],
        "notes": "Same datasheet and caveats as SMAJ5.0A; uni and bidirectional parts share the row.",
    },
    "SMBJ5.0A": {
        "manufacturer": "Littelfuse",
        "datasheet": "https://www.littelfuse.com/products/tvs-diodes/surface-mount/smbj",
        "revision": "SMBJ Series, revised 06/03/20",
        "topology": "tvs-uni",
        "v_br_v": 6.7, "v_br_basis": "midpoint of 6.4 V min and 7.0 V max", "i_t_ma": 10.0,
        "v_c_points": [[65.3, 9.2, "10/1000 µs rating basis"]],
        "v_f_points": [[50.0, 3.5]],
        "notes": "littelfuse.com refused the download; Littelfuse's PDF read from a re-hosted copy. "
                 "Clamping is on the 10/1000 µs basis. Capacitance is graph-only.",
    },
    "SMF13CA": {
        "manufacturer": "Diotec Semiconductor",
        "datasheet": "https://diotec.com/request/datasheet/smf50a.pdf",
        "revision": "SMF5.0 ... SMF220CA, version 2026-07-02",
        "topology": "tvs-bi",
        "pins": {"1": "io:1", "2": "gnd"},
        "v_br_v": 15.15, "v_br_basis": "midpoint of 14.4 V min and 15.9 V max", "i_t_ma": 1.0,
        "v_c_points": [[9.3, 21.5, "10/1000 µs, both directions"]],
        "notes": "A Littelfuse datasheet listing the CA part could not be retrieved; Diotec's is used, "
                 "and its SMF13A row matches Littelfuse's SMF13A exactly.",
    },
    "SMAJ22CA": {
        "manufacturer": "Littelfuse",
        "datasheet": "https://www.littelfuse.com/products/tvs-diodes/surface-mount/smaj",
        "revision": "SMAJ Series, revised 02/22/22",
        "topology": "tvs-bi",
        "pins": {"1": "io:1", "2": "gnd"},
        "v_br_v": 25.65, "v_br_basis": "midpoint of 24.4 V min and 26.9 V max", "i_t_ma": 1.0,
        "v_c_points": [[11.3, 35.5, "10/1000 µs rating basis, both polarities"]],
        "notes": "Same row as SMAJ22A (the datasheet's uni and bidirectional parts share it) and the "
                 "same caveats as SMAJ5.0A.",
    },
    "TPD4E05U06": {
        "manufacturer": "Texas Instruments",
        "datasheet": "https://www.ti.com/lit/ds/symlink/tpd4e05u06.pdf",
        "revision": "SLVSBO7O, revised August 2024",
        "topology": "tvs-uni",
        "pins": {"1": "io:1", "2": "io:2", "3": "gnd", "4": "io:3", "5": "io:4", "8": "gnd"},
        "v_br_v": 7.5, "v_br_basis": "midpoint of 6.5 V min and 8.5 V max", "i_t_ma": 1.0,
        "v_c_points": [[1.0, 10.0, "TLP, I/O to GND"], [5.0, 14.0, "TLP, I/O to GND"]],
        "c_j_pf": 0.5,
        "notes": "DQA package pin numbers: D1+ 1, D1- 2, D2+ 4, D2- 5, GND 3 and 8; pins 6, 7, 9, 10 are "
                 "NC, for straight-through routing. Each I/O is a unidirectional diode to GND: GND to "
                 "I/O 3 V at 1 A, 7 V at 5 A (TLP). R_DYN 0.8 ohm typ. Clamping is on the TLP basis, "
                 "not 8/20 µs. IEC 61000-4-2 12 kV contact.",
    },
    "ESD2CAN36": {
        "manufacturer": "Texas Instruments",
        "datasheet": "https://www.ti.com/lit/ds/symlink/esd2can36-q1.pdf",
        "revision": "SLVSH16B, revised June 2025",
        "topology": "tvs-bi",
        "pins": {"1": "io:1", "2": "io:2", "3": "gnd"},
        "v_br_v": 40.0, "v_br_basis": "typical (37.8 V min, 44.2 V max) at 10 mA", "i_t_ma": 10.0,
        "v_c_points": [[1.0, 43.0, "8/20 µs, IO to GND"], [4.3, 61.0, "8/20 µs, IO to GND"],
                       [16.0, 63.0, "TLP, IO to GND or GND to IO"]],
        "c_j_pf": 2.8,
        "notes": "A snapback device: the breakdown voltage is before it latches into snapback, which "
                 "the generic model does not reproduce, so it reads high at mid currents. R_DYN 0.49 "
                 "ohm (TLP). Both IO pins clamp to GND symmetrically. IEC 61000-4-2 25 kV contact.",
    },
    "H24VNT2B": {
        "manufacturer": "Zhuhai Hongjiacheng",
        "datasheet": "https://www.lcsc.com/product-detail/C20615827.html",
        "revision": "Rev:2.0",
        "topology": "tvs-bi",
        "pins": {"1": "io:1", "2": "io:2", "3": "gnd"},
        "v_br_v": 28.35, "v_br_basis": "midpoint of 26.7 V min and 30 V max", "i_t_ma": 1.0,
        "v_c_points": [[1.0, 35.0, "8/20 µs"], [7.0, 55.0, "8/20 µs"]],
        "c_j_pf": 36.0,
        "notes": "Dual bidirectional, pins 1 and 2 to common pin 3. V_RWM 24 V, I_PP 7 A (8/20 µs). "
                 "IEC 61000-4-2 30 kV contact and air. C_J 36 pF max at 0 V, used as is.",
    },
    "SRV05-4A": {
        "manufacturer": "Zhuhai Hongjiacheng",
        "datasheet": "https://www.lcsc.com/product-detail/C20615829.html",
        "revision": "Rev:2.1",
        "topology": "steering-array",
        "pins": {"1": "io:1", "2": "gnd", "3": "io:2", "4": "io:3", "5": "rail", "6": "io:4"},
        "v_br_v": 6.0, "v_br_basis": "min (no typ or max given), rail TVS pin 5 to pin 2", "i_t_ma": 1.0,
        "v_c_points": [[4.0, 15.0, "8/20 µs"]],
        "c_j_pf": 1.0,
        "v_f_points": [[0.01, 1.0]],
        "notes": "Pinout as Semtech's SRV05-4. I_PP 4 A (8/20 µs); IEC 61000-4-2 15 kV contact and "
                 "air; C_J 1.0 pF typ I/O to GND; V_F 1.0 V max at 10 mA.",
    },
    "TPD4E02B04": {
        "manufacturer": "Texas Instruments",
        "datasheet": "https://www.ti.com/lit/ds/symlink/tpd4e02b04.pdf",
        "revision": "SLVSD85B, revised July 2016",
        "topology": "tvs-bi",
        "pins": {"1": "io:1", "2": "io:2", "3": "gnd", "4": "io:3", "5": "io:4", "8": "gnd"},
        "v_br_v": 5.8, "v_br_basis": "holding voltage after snapback (V_BRF 5.5-7.5 V, 6.4 V typ, is before it)",
        "i_t_ma": 1.0,
        "v_c_points": [[1.0, 6.6, "TLP, IO to GND and GND to IO"], [5.0, 8.8, "TLP, IO to GND and GND to IO"]],
        "c_j_pf": 0.25,
        "notes": "DQA package, same pinout as TPD4E05U06 (IO 1, 2, 4, 5; GND 3, 8; NC 6, 7, 9, 10 for "
                 "straight-through routing). Symmetric snapback clamp; R_DYN 0.47 ohm. Modeled from the "
                 "holding voltage so the fit follows the TLP curve; the sub-nanosecond trigger overshoot "
                 "of a snapback device is not modeled. IEC 61000-4-2 12 kV contact.",
    },
    "ESD224": {
        "manufacturer": "Texas Instruments",
        "datasheet": "https://www.ti.com/lit/ds/symlink/esd224.pdf",
        "revision": "SLVSEB4A, revised March 2018",
        "topology": "tvs-bi",
        "pins": {"1": "io:1", "2": "io:2", "3": "gnd", "4": "io:3", "5": "io:4", "8": "gnd"},
        "v_br_v": 6.3, "v_br_basis": "holding voltage after snapback (V_BRF 5-7.9 V is before it)",
        "i_t_ma": 1.0,
        "v_c_points": [[1.0, 7.0, "TLP, intrinsic, IO to GND and GND to IO"],
                       [5.0, 9.0, "TLP, intrinsic, IO to GND and GND to IO"],
                       [16.0, 14.0, "TLP, intrinsic, IO to GND and GND to IO"]],
        "c_j_pf": 0.5,
        "notes": "DQA package with connector-side IOs on 1, 2, 4, 5 and system-side IOs on 10, 9, 7, 6, "
                 "GND 3 and 8. TI: tying 1-10, 2-9, 4-7, 5-6 together (through routing) reduces its "
                 "clamping performance; the system side sees 8 V at 8 kV contact when split. The generic "
                 "model is the intrinsic (connector-side) clamp only. R_DYN 0.5 ohm (100 ns TLP). IEC "
                 "61000-4-2 12 kV contact. Snapback trigger overshoot not modeled.",
    },
    "ESD8004": {
        "manufacturer": "onsemi",
        "datasheet": "https://www.onsemi.com/download/data-sheet/pdf/esd8004-d.pdf",
        "revision": "ESD8004/D Rev. 8, March 2025",
        "topology": "tvs-bi",
        "pins": {"1": "io:1", "2": "io:2", "3": "gnd", "4": "io:3", "5": "io:4", "8": "gnd"},
        "v_br_v": 1.19, "v_br_basis": "holding voltage after snapback (V_BR 5.5-7.0 V is before it)",
        "i_t_ma": 25.0,
        "v_c_points": [[8.0, 4.9, "TLP, IEC level 2 equivalent, IO to GND"],
                       [16.0, 8.0, "TLP, IEC level 4 equivalent, IO to GND"]],
        "c_j_pf": 0.30,
        "notes": "UDFN10 2.5 x 1 mm, IO 1, 2, 4, 5; GND 3, 8; NC 6, 7, 9, 10 (flow-through). Deep "
                 "snapback: holds at 1.19 V (25 mA). -4.5 V at -8 A and -8.0 V at -16 A TLP. R_DYN 0.40 "
                 "ohm IO to GND, 0.45 GND to IO. IEC 61000-4-2 15 kV contact. Modeled from the holding "
                 "voltage; the trigger overshoot (V_BR 5.5-7 V) in the first nanosecond is not modeled.",
    },
    "BAT54S": {
        "manufacturer": "Nexperia",
        "datasheet": "https://assets.nexperia.com/documents/data-sheet/BAT54S.pdf",
        "revision": "v.6, 1 July 2022",
        "topology": "rail-clamp",
        "pins": {"1": "anode-d1", "2": "cathode-d2", "3": "common"},
        "c_j_pf": 10.0,
        "v_f_points": [[0.0001, 0.24], [0.001, 0.32], [0.01, 0.40], [0.03, 0.50], [0.1, 0.80]],
        "notes": "A Schottky pair, not a TVS: no breakdown, clamping or ESD rating. Forward voltage "
                 "above 100 mA is graph-only, so discharge-level currents are extrapolated. The "
                 "usual rail-clamp wiring (pin 1 ground, pin 2 supply, pin 3 line) is assumed.",
    },
}
