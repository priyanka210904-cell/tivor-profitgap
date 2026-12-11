// The shapes the dashboard shell reads after sign-in (04 §19.3; 09 §6.2 dashboard.spec.v1). Every field is optional
// or loose on purpose: the shell is the reader of two writers that are still converging (the step-12b built
// instance, pg.prescribe.dashspec.build, and the 09 §6.2 schema). A missing field is drawn as "not shown", and the
// self-test reports it; it is never invented here.
//
// Rule: no number in these shapes is ever formatted or computed for display by the browser. `display` and
// `displayShort` are the server's strings (pg.core.format). `amount` is the exact decimal string, read only by the
// self-test (exact decimal sums) and to size chart marks.

export type Tag = "V" | "D" | "A";

/** The figure object of 04 §19.3. `id` / `period` may be left out inside a row that names them. */
export type Figure = {
  id?: string;
  period?: string | null;
  amount?: string | null;
  currency?: string | null;
  display?: string;
  displayShort?: string;
  tag?: string | null;
  status?: string | null;
  prov?: string | null;
  records?: string;
};

/** Rich text: plain runs and figure objects in reading order. Both spellings are read
 * (`{text}` / `{figure}` from dashspec.build, `{t}` / `{fig}` from the 09 §6.2 schema). */
export type Run = { text?: string; t?: string; figure?: Figure; fig?: Figure };
export type Rich = Run[] | string | null | undefined;

export type PeriodOption = string | { id: string; label?: string; partial?: boolean };

export type Axis = { label?: string; ticks?: { at: string; display: string }[] };

/** One module view (09 §6.2 `views[]`); `data.kind` equals the module type. */
export type ModuleView = { period: string; state: "ok" | "not_measurable" | "not_available" | string; data?: ModuleData; note?: string };

// The module data shapes (09 §6.2 `$defs/d_*`). Loose: each renderer reads what it needs and the self-test checks it.
export type ModuleData = { kind?: string; state?: string; note?: string; [key: string]: unknown };

export type ProofItem = {
  kind?: string;
  figure?: Figure;
  where?: string;
  printed?: string;
  printed_value?: string | null;
  display?: string | null;
  source?: string;
  tag?: string | null;
  prov?: string;
  ref?: unknown;
};

export type Module = {
  position?: number;
  module_id?: string;
  type?: string;
  role?: string;
  node_id?: string;
  branch?: string | { node_id?: string; label?: string } | null;
  title?: string;
  subtitle?: Rich;
  finding?: Rich;
  tag?: string | null;
  width?: string;
  figures?: Figure[];
  proof?: ProofItem[];
  data?: ModuleData;
  views?: ModuleView[];
  expandable?: boolean;
};

export type Gap = { node_id?: string; reason?: string; branch?: string | null; line?: string; missing?: string; label?: Rich };

export type Tile = { metric_id?: string; label?: string; definition?: string; figure?: Figure; delta?: Rich; by_period?: Record<string, Figure>;
  /** od-1203-1: a second figure on the same tile (agro: invoiced under cash received), served only when proved. */
  second?: { metric_id?: string; label?: string; definition?: string; figure?: Figure } };

export type BasicsView = { period?: string; opening?: Figure; money_in?: Figure; money_out?: Figure; closing?: Figure; ties?: boolean };

export type Action = {
  // 09 §6.2 shape
  text?: Rich; owner?: string; target?: Rich; by?: string; strength?: string; why?: Rich;
  proof?: ProofItem[]; would_change_our_mind?: Rich; against?: Rich;
  // the panel's plan (dashspec.panel_plan, 06 U-REC-10): a confirmed playbook_action row's block
  action_id?: string; rec_id?: string; order?: string;
  // recommend.view shape
  recommendation?: { title?: string; strength?: string };
  what_would_change_our_mind?: { counter_evidence?: string | null; would_change_if?: string | null } | null;
};

export type ProjectionLever = { range_id?: string; unit?: string; display?: string; direction?: string; min: string; max: string; step: string; presets: Record<string, string> };

export type SolutionTab = {
  solution_id?: string;
  problem_id?: string;
  tab?: string;
  name?: string;
  build?: { status?: string; confirmed_on?: string; weeks_display?: string; includes?: string[] };
  /** pg.prescribe.solutions.get_solution, client view (when the build carries it). */
  view?: SolutionView | null;
  // 09 §6.2 solution_tab fields
  story?: Record<string, unknown>;
  projection?: Record<string, unknown>;
  fair_note?: string;
  kinds?: string[];
};

export type SolutionView = {
  solution_id?: string;
  name?: string | null;
  kinds?: string[];
  story?: { key: string; title?: string; number?: number; shown?: boolean; [k: string]: unknown }[];
  projection?: {
    spec?: Record<string, unknown>;
    note?: string;
    assumptions?: { lever_id?: string; text?: string; source?: string }[];
    redeploy_or_reduce?: string;
    cautious?: ProjectionResultView;
    expected?: ProjectionResultView;
    ambitious?: ProjectionResultView;
  } | null;
};

export type ProjectionResultView = { outputs?: { id: string; display?: string | null; before_display?: string | null; copy_key?: string | null; tag?: string; internal?: boolean }[]; levers?: Record<string, string> };

export type Spec = {
  schema?: string;
  version?: number;
  job_ref?: string;
  efm_sha256?: string;
  render_mode?: string;
  pack?: { id?: string; label?: string; layout?: string; glyph?: string; motif?: { pattern?: string; glyph?: string }; hero_type?: string };
  client?: { name?: string; currency?: string };
  period?: { main?: string | null; options?: PeriodOption[] };
  trust?: { level?: string; label?: string };
  frame?: string[];
  header?: { client_name?: string; pack_label?: string; fingerprint?: string; fingerprint_short?: string; trust_label?: string; playbook?: { format: string; href: string }[] };
  solutions_panel?: {
    state?: string; text?: string | null; actions?: Action[]; fixes_link?: string | boolean | null;
    parts?: { title: string; blocks: { kind: string; text: Rich }[] }[];
    bottom_line?: Rich; what_went_wrong?: { text: Rich }[]; turnaround?: Rich; verdict?: Rich; only_if?: Rich[];
  };
  question?: { asked?: string; answer?: Rich; chips?: { node_id?: string; label?: Rich; status?: string; status_words?: string; missing?: string | null }[] };
  key_numbers?: { tiles?: Tile[]; fewer_line?: string | null };   // fewer_line: code's fixed line under 1-3 tiles (J2)
  money_basics?: { state?: string; figures?: Record<string, Figure>; line?: string | null; views?: BasicsView[]; missing?: string };
  evidence?: { modules?: Module[]; gaps?: Gap[] };
  whats_coming?: { state?: string; block?: Record<string, unknown> | null };
  radar?: { state?: string; reason?: string | null; max_items?: string; items?: RadarItem[] };
  fixes?: { state?: string; tabs?: SolutionTab[]; none_line?: string | null };
  notes?: (string | Rich)[] | { items?: Rich[] };
  footer?: { fingerprint?: string; efm_sha256?: string; generated_on?: string; not_an_audit?: string | boolean; signoff_line?: string };
  build_problems?: string[];
};

export type RadarItem = {
  headline?: Rich; figure?: Figure | null; why?: Rich; proof?: ProofItem[]; next?: Rich; who?: Rich;
  forecast?: boolean; severity_label?: string; assumptions?: string[];
};

export type Manifest = { job_code?: string; efm_sha256?: string; published_at?: string; current?: boolean; files?: Record<string, { sha256?: string; href?: string }> };

/** Everything the page draws from: fetched after sign-in, never in the bundle (S7). */
export type Loaded = { code: string; manifest: Manifest; spec: Spec; data: unknown; provenance: unknown };
