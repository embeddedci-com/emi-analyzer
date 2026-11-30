/**
 * The shape of `transient.json`, written by the worker's ESD simulation
 * (worker/emi_worker/transient/simulate.py), and the parameters a transient run accepts
 * (server/emi/transient.go). Kept in its own file so the viewer's board types stay about
 * the board.
 */

/** A vendor SPICE model attached to one part value for a run. */
export interface TransientModelRef {
  part: string
  /** Object key from the upload endpoint; the server only accepts this organization's uploads. */
  key: string
  filename: string
  subckt?: string
  /** Pad number on the footprint -> subcircuit pin name. */
  pins?: Record<string, string>
}

export interface TransientParams {
  standard?: string
  /** IEC 61000-4-2 contact discharge level: 1–4 is 2, 4, 6 or 8 kV. */
  level: number
  polarity?: 'both' | 'positive' | 'negative'
  lines?: string[]
  models?: TransientModelRef[]
}

export interface TransientSegment {
  length_mm: number
  td_ps: number
  z0_ohm: number
  vias: number
}

export type TransientVariantId =
  | 'as_laid_out'
  | 'clamp_at_connector'
  | 'ideal_ground'
  | 'reference_clamp'
  /** A run's what-if variants: what_if_1, what_if_2, ... (see TransientResult.what_if). */
  | `what_if_${number}`

export interface TransientVariant {
  id: TransientVariantId
  label: string
  worst_polarity: 'positive' | 'negative'
  v_pin_peak_v?: number
  i_pin_peak_a?: number
  e_pin_uj?: number
  v_clamp_peak_v?: number
  i_clamp_peak_a?: number
  v_connector_peak_v: number
  /** Format 2, pins with datasheet ratings: the voltage the board's protection holds the pin to. */
  v_pin_max_v?: number
  v_pin_min_v?: number
  /** Distance to the nearer absolute maximum rating; negative when past it. */
  v_margin_v?: number
  ns_beyond_abs_max?: number
  q_pin_uc?: number
  /** Charge through the pin over the HBM charge (100 pF x V_HBM). */
  q_ratio?: number
  i_ratio?: number
  pin_status?: TransientPinStatus
  rating_basis?: string
  /** Nothing took the current: the node rose past a tenth of the charge voltage. */
  unclamped: boolean
  /** Sampled on the line's `t_ns` grid. */
  v_pin?: number[]
  i_clamp?: number[]
}

export type TransientPinStatus = 'below_abs_max' | 'within_rating' | 'beyond_rating' | 'unrated'

export interface TransientPinModel {
  kind: 'cmos' | 'hv-input' | 'bus' | 'switch' | 'power'
  description: string
  part: string
  pin: string
  /** From a datasheet (or a run setting); false is the generic CMOS input. */
  known: boolean
  abs_min_v: number | null
  abs_max_v: number | null
  hbm_v: number | null
  source: string
  assumptions: string[]
}

export type ClampModelKind = 'vendor' | 'table' | 'illustrative'

export interface TransientLine {
  net: string
  connector: { ref: string; pad: string }
  x: number
  y: number
  clamp: null | {
    ref: string
    pad: string
    part: string
    model: ClampModelKind
    source: string
    assumptions: string[]
  }
  series_resistor: null | TransientSeriesResistor
  /** Every series resistor on the line; older results have only series_resistor. */
  series_resistors?: TransientSeriesResistor[]
  through: null | { ref: string; pad: string }
  ic: null | {
    ref: string
    pad: string
    supply: string
    supply_v: number
    part?: string
    pin_model?: TransientPinModel | null
  }
  geometry: {
    routed: boolean
    trunk: TransientSegment
    clamp_stub: TransientSegment | null
    ic_stub: TransientSegment | null
    lead: TransientSegment | null
    clamp_ground_mm: number
    clamp_ground_nh: number
    via_nh: number
    /** Capacitance to ground on the IC's net, lumped at the pin. */
    net_c_nf?: number
  }
  notes: string[]
  variants?: TransientVariant[]
  t_ns?: number[]
  /** The simulation of this line failed; the message is ngspice's. */
  error?: string
}

export interface TransientModelCheck {
  name: string
  ok: boolean
  detail: string
}

export interface TransientModelResult {
  part: string
  file: string
  subckt: string
  status: 'accepted' | 'rejected'
  reasons: string[]
  checks: TransientModelCheck[]
}

export interface TransientDoc {
  format_version: number
  standard: string
  discharge: 'contact'
  level: number
  kv: number
  polarities: string[]
  /** Where the simulated source misses the standard's table. Empty when it conforms. */
  source_check: string[]
  reference_clamp: { part: string; model: string; assumptions: string[] }
  lines: TransientLine[]
  /** Connector pads a cable cannot reach (format 2). */
  not_simulated?: { net: string; connector: { ref: string; pad: string }; reason: string }[]
  models: TransientModelResult[]
  /** What-if variants the run asked for (format 3). */
  what_if?: {
    id: string
    label: string
    lines: string[]
    clamp: { part: string; source: string; assumptions: string[] } | null
    series_ohm: number | null
  }[]
  assumptions: string[]
  notes: string[]
}

export interface TransientSeriesResistor {
  ref: string
  ohm: number
  /** Missing on results from before the position was reported: those are before the clamp. */
  position?: 'before_clamp' | 'after_clamp'
}
