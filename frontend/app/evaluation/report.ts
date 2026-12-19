/** Versioned offline JSON report reader. No upload to the backend. */
export type Rankings = { passage_id: string; document: string; page: number | null; match_type: string | null };
export type MetricName = "recall" | "precision" | "mrr" | "ndcg" | "hit";
export type Metrics = Record<MetricName, number | null>;
export type CaseResult = {
  id: string; question: string; expected_answer: string; relevant_ids: string[];
  ranking: Rankings[]; actual_method: string; metrics: (Metrics & { first_relevant_rank: number | null }) | null;
  median_latency_ms: number; ranking_stable: boolean;
};
type Latency = { samples: number; p50_ms: number | null; p95_ms: number | null };
export type ModeResult = {
  mode: string; metrics: Metrics; scored_cases: number; cases: CaseResult[];
  actual_method_counts: Record<string, number>; reranker_applied_runs: number; latency: Latency;
};
export type Generation = {
  model: string; mode: string; attempted: number; successful: number; failed: number;
  metrics: Record<string, number | null>; denominators: Record<string, number>; latency: Latency;
  cases: { id: string; question: string; expected_answer: string; relevant_ids: string[]; ranking: Rankings[]; status: "ok" | "error"; answer?: string; error?: string; latency_ms: number; checks?: { phrase_coverage: number | null; citation_validity: number | null; citation_relevance_precision: number | null; abstention_signal: boolean } }[];
};
export type Report = {
  schema_version: 1; dataset_version: string; dataset_sha256: string; created_at: string;
  config: { top_k: number; repeats: number; embedding_model: string; reranker_model: string | null; passage_count: number; case_count: number; answerable_count: number };
  modes: ModeResult[]; generation: Generation | null;
};
const METRICS: MetricName[] = ["recall", "precision", "mrr", "ndcg", "hit"];
const GEN_METRICS = ["phrase_coverage", "citation_validity", "citation_relevance_precision", "answerable_with_relevant_citation", "unanswerable_abstention_signal"] as const;
const GEN_DENOMS = ["answerable_successful", "unanswerable_successful", "with_citations", "answerable_with_citations"] as const;
function obj(v: unknown): v is Record<string, unknown> { return !!v && typeof v === "object" && !Array.isArray(v); }
function str(v: unknown): v is string { return typeof v === "string"; }
function count(v: unknown): v is number { return typeof v === "number" && Number.isSafeInteger(v) && v >= 0; }
function positive(v: unknown): v is number { return count(v) && v > 0; }
function nonnegative(v: unknown): v is number { return typeof v === "number" && Number.isFinite(v) && v >= 0; }
function ratio(v: unknown): boolean { return v === null || (nonnegative(v) && v <= 1); }
function list(v: unknown): v is string[] { return Array.isArray(v) && v.every(str); }
function ranking(v: unknown): boolean {
  return Array.isArray(v) && v.every(r => obj(r) && str(r.passage_id) && str(r.document) &&
    (r.page === null || positive(r.page)) && (r.match_type === null || str(r.match_type)));
}
function metrics(v: unknown): boolean { return obj(v) && METRICS.every(key => ratio(v[key])); }
function latency(v: unknown): boolean {
  return obj(v) && count(v.samples) && (v.p50_ms === null || nonnegative(v.p50_ms)) && (v.p95_ms === null || nonnegative(v.p95_ms));
}
function caseResult(v: unknown): boolean {
  return obj(v) && str(v.id) && str(v.question) && str(v.expected_answer) && list(v.relevant_ids) &&
    ranking(v.ranking) && str(v.actual_method) && nonnegative(v.median_latency_ms) && typeof v.ranking_stable === "boolean" &&
    (v.metrics === null || (obj(v.metrics) && metrics(v.metrics) && (v.metrics.first_relevant_rank === null || positive(v.metrics.first_relevant_rank))));
}
function mode(v: unknown): boolean {
  return obj(v) && str(v.mode) && metrics(v.metrics) && count(v.scored_cases) &&
    Array.isArray(v.cases) && v.cases.every(caseResult) && obj(v.actual_method_counts) &&
    Object.values(v.actual_method_counts).every(count) && count(v.reranker_applied_runs) && latency(v.latency);
}
function generation(v: unknown): boolean {
  return v === null || (obj(v) && str(v.model) && str(v.mode) && count(v.attempted) && count(v.successful) && count(v.failed) &&
    obj(v.metrics) && GEN_METRICS.every(key => ratio((v.metrics as Record<string, unknown>)[key])) &&
    obj(v.denominators) && GEN_DENOMS.every(key => count((v.denominators as Record<string, unknown>)[key])) && latency(v.latency) &&
    Array.isArray(v.cases) && v.cases.every(c => obj(c) && str(c.id) && str(c.question) && str(c.expected_answer) &&
      list(c.relevant_ids) && ranking(c.ranking) && nonnegative(c.latency_ms) &&
      ((c.status === "error" && str(c.error)) || (c.status === "ok" && str(c.answer) && obj(c.checks) &&
      ratio(c.checks.phrase_coverage) && ratio(c.checks.citation_validity) && ratio(c.checks.citation_relevance_precision) &&
      typeof c.checks.abstention_signal === "boolean"))));
}
export function parseReport(raw: string): Report {
  if (raw.length > 1_000_000) throw new Error("Choose a benchmark JSON report under 1 MB.");
  let value: unknown;
  try { value = JSON.parse(raw.replace(/^\uFEFF/, "")); }
  catch { throw new Error("Invalid JSON. Copy the report produced by the evaluation command."); }
  if (!obj(value) || value.schema_version !== 1 || !str(value.dataset_version) || !str(value.dataset_sha256) ||
      !str(value.created_at) || !Number.isFinite(Date.parse(value.created_at)) || !obj(value.config) ||
      !positive(value.config.top_k) || value.config.top_k > 10 || !positive(value.config.repeats) ||
      !str(value.config.embedding_model) || !(value.config.reranker_model === null || str(value.config.reranker_model)) ||
      !positive(value.config.passage_count) || !positive(value.config.case_count) || !count(value.config.answerable_count) ||
      value.config.answerable_count > value.config.case_count ||
      !Array.isArray(value.modes) || value.modes.length === 0 || value.modes.length > 3 || !value.modes.every(mode) ||
      !generation(value.generation)) throw new Error("Unsupported or incomplete Knowvia benchmark report.");
  return value as unknown as Report;
}
export const MODE_LABELS: Record<string, string> = {
  semantic: "Semantic baseline",
  hybrid_rrf: "Hybrid · RRF",
  hybrid_rrf_cross_encoder: "Hybrid · cross-encoder",
};
export function modeLabel(mode: string): string { return MODE_LABELS[mode] ?? mode; }
export function percent(value: number | null | undefined): string {
  return typeof value === "number" ? `${(value * 100).toFixed(1)}%` : "—";
}
export function milliseconds(value: number | null | undefined): string {
  return typeof value === "number" ? `${Math.round(value).toLocaleString()} ms` : "—";
}
