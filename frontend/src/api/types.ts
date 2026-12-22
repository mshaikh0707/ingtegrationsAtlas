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
  products: string[];
  categories: Category[];
  use_cases: number;
  endpoints: number;
  mappings: number;
  has_retry: boolean | null;
  evidence_id: number;
};

export type IntegrationList = { total: number; rows: IntegrationRow[] };

export type UseCaseRow = {
  name: string | null;
  raw_name: string;
  type: string | null;
  action: string | null;
  category: Category | null;
  version_added: string | null;
  date_added: string | null;
  evidence: Evidence | null;
};

export type EndpointRow = {
  method: string | null;
  host: string | null;
  path_template: string;
  auth: string | null;
  pagination: string | null;
  rate_limit: string | null;
  use_cases: string[];
  evidence: Evidence | null;
};

export type MappingRow = {
  source_field: string;
  target_field: string;
  target_schema: string | null;
  transform: string | null;
  use_case: string | null;
  evidence: Evidence | null;
};

export type ErrorHandling = {
  has_retry: boolean | null;
  backoff: string | null;
  handles_429: boolean | null;
  logs_errors: boolean | null;
  evidence: Evidence | null;
};

export type PermissionRow = { scope_or_role: string; use_case: string | null; evidence: Evidence | null };

export type IntegrationDetail = {
  integration: IntegrationRow;
  source_id: string;
  publisher: string | null;
  aliases: string[];
  evidence: Evidence | null;
  version_evidence: Evidence | null;
  use_cases: UseCaseRow[];
  endpoints: EndpointRow[];
  mappings: MappingRow[];
  error_handling: ErrorHandling | null;
  permissions: PermissionRow[];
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
  endpoints: number;
  last_ingest: RunSummary | null;
};

export type Health = { status: string; db: boolean };

export type SourceRun = {
  run_id: string;
  status: string;
  started_at: string;
  ended_at: string | null;
  error: string | null;
  counts: Record<string, number>;
};

export type SourceRow = {
  id: string;
  platform: string;
  categories: Category[];
  fetch_mode: "git" | "git_org" | "archive_dir" | "http_docs";
  locations: string[];
  ref: string;
  unit_glob: string;
  unit_require: string[];
  roles: string[];
  rules: string[];
  llm_hint: string;
  deep_if: string | string[];
  profile: string;
  indexed: boolean;
  integrations: number;
  deep: number;
  removed: number;
  failed: number;
  last_commit: string | null;
  fetched_at: string | null;
  profile_changed: boolean;
  packages: number | null;
  last_run: SourceRun | null;
};

export type SourcesResponse = { sources: SourceRow[]; running: RunSummary | null };

/** GET /sources/{id}/products: the products one source's integrations are for. */
export type SourceProduct = {
  product: string;
  is_focus: boolean;
  integrations: number;
  deep: number; // of those, read in full
  use_cases: number;
  categories: Category[];
};
export type SourceProducts = { source_id: string; platform: string; integrations: number; products: SourceProduct[] };

/** GET /sources/{id}/available: what a source offers, ingested or not. */
export type AvailableStatus = "available" | "indexed" | "deep" | "failed";
export type AvailableIntegration = {
  unit_key: string;
  name: string;
  folder: string;
  focus_product: string | null;
  status: AvailableStatus;
  integration_id: number | null;
};
export type AvailableIntegrations = {
  source_id: string;
  platform: string;
  fetched_at: string | null; // when its files were last downloaded; null: never
  rows: AvailableIntegration[];
};

export type ProfileCheck = { ok: boolean; id: string | null; exists: boolean; problems: string[] };

export type SelectionStatus = "queued" | "parsed" | "waiting" | "failed";

export type SelectionRow = {
  integration_id: number | null;
  source_id: string;
  unit_key: string;
  name: string | null;
  platform: string | null;
  products: string[];
  layer: string | null;
  use_cases: number;
  endpoints: number;
  mappings: number;
  selected_at: string;
  parsed_at: string | null;
  status: SelectionStatus;
  last_error: string | null;
  last_counts: Record<string, number> | null;
};

export type SelectionResponse = {
  extract_role: string;
  extract_model: string;
  offline: boolean;
  waiting_answers: number;
  running: RunSummary | null;
  rows: SelectionRow[];
};

export type SelectionChange = { added: number; unknown: number[] };

export type SettingsField = {
  env: string;
  label: string;
  secret: boolean;
  required: boolean;
  placeholder: string;
  is_set: boolean;
  value: string | null;
  last4: string | null;
};
export type SettingsModel = { id: string; label: string };
export type SettingsProvider = {
  id: string;
  name: string;
  group: "direct" | "local" | "cloud";
  about: string;
  note: string;
  fields: SettingsField[];
  configured: boolean;
  testable: boolean;
  models: SettingsModel[];
};
export type SettingsRole = {
  role: string;
  about: string;
  family: "agent" | "extract" | null;
  in_use: boolean;
  model: string;
  provider: string | null;
  tool_mode: string;
  output: string;
  price_input: number | null;
  price_output: number | null;
};
export type SettingsResponse = {
  providers: SettingsProvider[];
  roles: SettingsRole[];
  agent_role: string;
  agent_roles: string[];
  extract_role: string;
  extract_roles: string[];
  limits: Record<string, number>;
  embeddings: string;
};
export type ProviderTestResult = { ok: boolean; checked: "request" | "fields"; message: string; models: SettingsModel[] };
export type SettingsChange = {
  roles: Record<string, string>;
  limits: Record<string, number>;
  env: Record<string, string | null>;
  agent_role?: string;
  extract_role?: string;
  dry_run?: boolean;
};
export type SettingsSaved = { saved: boolean; changed: string[]; models_yaml: string; env_preview: string };

// POST /brief (plan.md §7.4, §7.5). `cite` is the number of a citation in `citations`.
export type BriefPlatform = { platform: string; integration: string; cite: number | null };
export type BriefEndpoint = BriefPlatform & { method: string | null; path: string; auth: string | null };
export type BriefUseCase = {
  use_case: string;
  type: string;
  action: string | null;
  category: Category | null;
  on_target: boolean;
  usual: boolean;
  platforms: BriefPlatform[];
  endpoints: BriefEndpoint[];
  licence: string | null;
  licence_cite: number | null;
  priority: string | null;
};
export type BriefMapping = BriefPlatform & { source_field: string; target_field: string; target_schema: string };
export type BriefErrorHandling = BriefPlatform & { has_retry: boolean | null; backoff: string | null; handles_429: boolean | null };
export type BriefPermission = BriefPlatform & { scope_or_role: string };
export type BriefResponse = {
  product: string;
  platform: string;
  exists: boolean;
  on_target: BriefPlatform[];
  other_platforms: string[];
  categories: Category[];
  summary: string;
  summary_by: "model" | "rules";
  summary_note: string | null;
  sections: Record<string, BriefUseCase[]>;
  endpoints: BriefEndpoint[];
  mappings: BriefMapping[];
  error_handling: BriefErrorHandling[];
  permissions: BriefPermission[];
  truncated: Record<string, number>;
  stats: { other_platforms: number; use_cases: number; to_build: number; sources: number };
  citations: Citation[];
  run_id: string;
  usage: Usage;
};

// GET /products/{name}
export type ProductDetail = {
  product: string;
  vendor: string | null;
  is_focus: boolean;
  aliases: string[];
  platforms: string[];
  indexed: string[];
  integrations: {
    integration_id: number;
    platform: string;
    name: string;
    version: string | null;
    layer: string;
    evidence_id: number | null;
  }[];
  use_cases: {
    use_case_id: number;
    integration_id: number;
    platform: string;
    name: string;
    type: string;
    action: string | null;
    category: Category | null;
    version_added: string | null;
    date_added: string | null;
    date_source: string | null;
    evidence_id: number | null;
    date_evidence_id: number | null;
  }[];
  licence: {
    kind: "tier" | "feature" | "requirement";
    name: string | null;
    free_trial: string | null;
    nfr: string | null;
    licensed: string | null;
    min_tier: string | null;
    use_case_type: string | null;
    access: string | null;
    evidence_id: number | null;
    action: string | null;
    /** Requirements: scope_match, doc_statement, connector_doc or unknown. */
    basis: string | null;
    notes: string | null;
    /** free_trial, nfr, base, licensed, add_on or enterprise_only, of the tier or of min_tier. */
    tier_kind: string | null;
    tier_rank: number | null;
  }[];
  /** The vendor pages listed for this product; fetched is null when the page was never saved. */
  licence_sources: { url: string; kind: string; fetched: string | null }[];
  /** Sentences from an integration's own docs about the licence it needs. */
  licence_notes: {
    note_id: number;
    integration_id: number;
    platform: string;
    integration: string;
    use_case: string | null;
    type: string | null;
    action: string | null;
    statement: string;
    tier: string | null;
    access: string;
    evidence_id: number | null;
  }[];
  /** Permissions an integration names for one use case. */
  scopes: { type: string; action: string | null; scope: string; evidence_id: number | null }[];
  priorities: {
    use_case_type: string;
    action: string | null;
    score: number;
    tier: string;
    components: { C: number; M: number; L: number; D: number; weights: Record<string, number>; licence_basis: string };
  }[];
  evidence: Record<string, Evidence>;
};

/** GET /graph: every indexed product and platform. */
export type GraphCapability = { type: string; category: Category | null; use_cases: number };
export type GraphLink = { platform: string; integrations: number; deep: number; capabilities: GraphCapability[] };
export type GraphProduct = { product: string; is_focus: boolean; links: GraphLink[] };
export type GraphPlatform = {
  platform: string;
  indexed: boolean; // false: nothing read yet, so a missing link is unknown, not a gap
  integrations: number;
  schemas: Record<string, number>; // field mappings per target schema
};
export type Graph = { platforms: GraphPlatform[]; products: GraphProduct[] };

/** GET /graph/products/{name}: what one product's integrations connect it to. */
type Cited = { integration_id: number; evidence_id: number | null };
export type ProductGraph = {
  product: string;
  platforms: string[];
  indexed: string[];
  integrations: (Cited & { name: string; platform: string; version: string | null; layer: string; other_products: string[] })[];
  endpoints: (Cited & { endpoint_id: number; method: string | null; host: string | null; path_template: string; auth: string | null })[];
  capabilities: (Cited & { type: string; category: Category | null; use_cases: number; names: string[] })[];
  schemas: (Cited & { schema: string; mappings: number })[];
  scopes: (Cited & { scope: string })[];
  evidence: Record<number, Evidence>;
};
