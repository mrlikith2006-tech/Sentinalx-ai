export type Metric = {
  value: number | null;
  low: number | null;
  high: number | null;
  n: number | null;
};
export type Comparison = {
  comparison_id: string;
  label: string;
  metric: string;
  level: string;
  difference?: number | null;
  ci_low?: number | null;
  ci_high?: number | null;
  cohens_dz?: number | null;
  p_value?: number | null;
  p_holm?: number | null;
  test?: string | null;
  significance?: string;
  caveat?: string | null;
  n_seeds?: number;
  n_records?: number;
  n_pairs?: number;
  ablation: boolean;
};
export type Experiment = {
  id: string;
  title: string;
  owner: string;
  domain: string;
  status: string;
  tags: string[];
  references: string[];
  limitations: string[];
  seeds: number[];
  configuration: object;
  environment: object;
  dataset: object;
  trials: { seed: number; status: string; duration_seconds?: number | null }[];
  command: string | null;
  hypothesis: string | null;
  systems: {
    name: string;
    meta: object;
    metrics: Readonly<Record<string, Metric | undefined>>;
  }[];
  comparisons: Comparison[];
};
export type ExperimentSummary = Pick<
  Experiment,
  "id" | "title" | "owner" | "domain" | "status" | "tags"
>;
export type Question = {
  id: string;
  title: string;
  register_status: string;
  hypotheses: { label: string; text: string }[];
};
