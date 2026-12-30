export type Value = number | null;
export type Interval = { mean: Value; lower: Value; upper: Value };
export type Test = Interval & {
  status: string;
  p_raw: Value;
  family_p: Value;
  p_holm: Value;
  significant: boolean;
};
export type Scores = Record<
  string,
  { mse_bp2: Value; hit: Value; hit_n: number }
>;
export type Study = {
  report_sha256: string;
  start: string;
  scheduled: number;
  valid: number;
  clocks: Record<string, { age_ms: number; bounded: number }>;
  eligible: number;
  scored: Record<string, number>;
  winners: Record<string, string>;
  scores: Record<string, Record<string, Scores>>;
  tests: Record<string, Record<string, Test>>;
  diagnostics: Record<string, Interval>;
  gating: {
    primary_relative_gain: Value;
    primary_shortfall_seconds: Value;
    information_shortfall_seconds: Record<string, Value>;
    original_gate: boolean;
    jointly_supported_representation: boolean;
    tensor_increment: boolean;
    across_learner_families: boolean;
  };
  paper: Record<
    string,
    {
      attempts: number;
      filled: number;
      unfilled: number;
      unresolved: number;
      net: Value;
    }
  >;
  arbitrage: {
    eligible: number;
    committed: number;
    full: number;
    partial: number;
    net_usd: Value;
  };
};

export const effects = [
  {
    key: "data_simple",
    pair: "AC",
    name: "Add market data to ridge",
    explanation:
      "Keep the regression fixed and add liquidity, quote changes, trades and timing.",
  },
  {
    key: "data_advanced",
    pair: "BD",
    name: "Add market data to G + T",
    explanation:
      "Give the same augmented regression richer inputs and compute features from them too.",
  },
  {
    key: "representation_prices",
    pair: "AB",
    name: "Add G + T to prices",
    explanation:
      "Keep the price histories fixed and add geometry and tensor features derived from them.",
  },
  {
    key: "representation_rich",
    pair: "CD",
    name: "Add G + T to all inputs",
    explanation:
      "Test whether geometry and tensor features help beyond ordinary access to the same rich data.",
  },
  {
    key: "interaction",
    pair: "CDAB",
    name: "Measure the interaction",
    explanation:
      "Does adding G + T reduce error more with richer inputs? This includes the cost of fitting extra predictors.",
  },
];

export const count = (n: number) => n.toLocaleString("en-US");
export const number = (n: Value, signed = false) =>
  n === null
    ? "—"
    : (n < 0 ? "−" : signed && n > 0 ? "+" : "") +
      Number(Math.abs(n).toPrecision(5));
export const percent = (n: Value) => (n === null ? "—" : number(n * 100) + "%");
export const interval = (r: Interval) =>
  r.lower === null ? "—" : "[" + number(r.lower) + ", " + number(r.upper) + "]";
export const formula = (pair: string) =>
  pair.length === 2 ? pair[0] + " − " + pair[1] : "(C − D) − (A − B)";

export const periods = ["first", "second"] as const;
export type Period = (typeof periods)[number];
export const periodNames = { first: "Primary", second: "Later" };
export const gates = {
  original_gate: "Original engine test",
  jointly_supported_representation: "Representation",
  tensor_increment: "Tensor increment",
  across_learner_families: "Across learners",
};
export const repetitionLabels = {
  positive: "Repeated positive",
  negative: "Repeated negative",
  unresolved: "Unresolved",
  reversed: "Reversed",
};
type Stratum = { n: number; share: Value };
export type Comparison = {
  signs: Record<string, keyof typeof repetitionLabels>;
  delayed: boolean;
  timing_status: string;
  crossed_utc_date: boolean;
  request_gap_s: number;
  receipt_gap_s: number;
  volatility_five_seconds: Record<Period, { low: Stratum; high: Stratum }>;
  criteria_met_in_both: Record<keyof typeof gates, boolean>;
  monte_carlo_flags: Record<
    Period,
    Record<
      string,
      { rank: number; p_raw: number; critical: number; monte_carlo_se: number }
    >
  >;
};
export type StudyBundle = {
  synthetic: boolean;
  scheduled_each: Value;
  studies: Record<Period, Study | null>;
  comparison: Comparison | null;
};
