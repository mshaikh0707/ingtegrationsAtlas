// The API's bodies (plan.md §7.5).

export type Category = "SIEM" | "SOAR" | "Observability";
export const CATEGORIES: Category[] = ["SIEM", "SOAR", "Observability"];

export type Citation = {
  kind: "source" | "query";
  id: number;
  evidence_id: number | null;
  title: string;
  platform: string | null;
  path: string;
  url: string;
  line_start: number | null;
  line_end: number | null;
  quote: string;
};

export type Usage = { input_tokens: number; output_tokens: number; cost_usd: number; latency_ms: number };

export type AskResponse = { answer: string; citations: Citation[]; run_id: string; usage: Usage };

export type CoverageCell = {
  product: string;
  platform: string;
  category: Category | null;
  integrations: number;
  use_cases: number;
  evidence_id: number | null;
};

export type CoverageResponse = {
  platforms: string[];
  products: string[];
  cells: CoverageCell[];
  totals: Record<string, number>;
};

export type IntegrationRow = {
  integration_id: number;
  name: string;
  platform: string;
  version: string | null;
  layer: string;
  url: string;
  categories: Category[];
  use_cases: number;
  evidence_id: number;
};

export type RunSummary = {
  id: string;
  kind: string;
  started_at: string;
  ended_at: string | null;
  status: string;
  input: Record<string, unknown> | null;
  error: string | null;
  input_tokens: number;
  output_tokens: number;
  cost_usd: number;
  latency_ms: number | null;
  counts: Record<string, unknown> | null;
};

export type Evidence = {
  id: number;
  source_id: string;
  path: string;
  line_start: number | null;
  line_end: number | null;
  url: string | null;
  quote: string;
  link: string;
};

export type LlmCall = {
  id: number;
  role: string;
  model: string;
  prompt: unknown;
  response: unknown;
  input_tokens: number;
  output_tokens: number;
  cost_usd: number;
  latency_ms: number;
  cache_hit: boolean;
  at: string;
};

export type ToolCall = {
  seq: number;
  tool: string;
  args: Record<string, unknown>;
  row_count: number | null;
  evidence_ids: number[];
  latency_ms: number | null;
  error: string | null;
  at: string;
  evidence: Evidence[];
};

export type RunDetail = RunSummary & {
  sources_read: unknown[] | null;
  llm_calls: LlmCall[];
  tool_calls: ToolCall[];
};

export type Stats = {
  integrations: number;
  products: number;
  focus_products: number;
  platforms: string[];
  by_platform: Record<string, number>;
  by_layer: Record<string, number>;
  by_category: Record<Category, number>;
  field_mappings: Record<string, number>;
  last_ingest: RunSummary | null;
};

export type Health = { status: string; db: boolean };
