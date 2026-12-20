CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE source (
  id TEXT PRIMARY KEY, platform TEXT NOT NULL, default_categories TEXT[] NOT NULL,
  fetch_mode TEXT NOT NULL, location TEXT NOT NULL, ref TEXT, last_commit TEXT,
  profile_hash TEXT NOT NULL, updated_at TIMESTAMPTZ NOT NULL DEFAULT now());

CREATE TABLE evidence (
  id BIGSERIAL PRIMARY KEY, source_id TEXT NOT NULL REFERENCES source(id),
  path TEXT NOT NULL, line_start INT NOT NULL, line_end INT NOT NULL,
  commit_or_version TEXT NOT NULL, url TEXT, quote TEXT NOT NULL,
  fetched_at TIMESTAMPTZ NOT NULL DEFAULT now());
CREATE INDEX ON evidence (source_id, path);

CREATE TABLE integration (
  id BIGSERIAL PRIMARY KEY, source_id TEXT NOT NULL REFERENCES source(id),
  unit_key TEXT NOT NULL, name TEXT NOT NULL, raw_name TEXT NOT NULL, version TEXT,
  publisher TEXT, description TEXT, categories TEXT[] NOT NULL DEFAULT '{}',
  layer TEXT NOT NULL CHECK (layer IN ('catalog','deep')),
  path TEXT NOT NULL, url TEXT, commit_or_version TEXT NOT NULL, fingerprint TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'ok' CHECK (status IN ('ok','failed','removed')), error TEXT,
  evidence_id BIGINT REFERENCES evidence(id),
  first_seen_at TIMESTAMPTZ NOT NULL DEFAULT now(), updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (source_id, unit_key));

CREATE TABLE product (
  id BIGSERIAL PRIMARY KEY, canonical_name TEXT NOT NULL UNIQUE, vendor TEXT,
  is_focus BOOLEAN NOT NULL DEFAULT false);

CREATE TABLE product_alias (
  alias_norm TEXT PRIMARY KEY, product_id BIGINT NOT NULL REFERENCES product(id) ON DELETE CASCADE,
  method TEXT NOT NULL CHECK (method IN ('config','exact','fuzzy','llm','new')),
  confidence REAL NOT NULL);

CREATE TABLE integration_product (
  integration_id BIGINT NOT NULL REFERENCES integration(id) ON DELETE CASCADE,
  product_id BIGINT NOT NULL REFERENCES product(id),
  role TEXT NOT NULL DEFAULT 'primary' CHECK (role IN ('primary','secondary')),
  PRIMARY KEY (integration_id, product_id));

CREATE TABLE use_case (
  id BIGSERIAL PRIMARY KEY, integration_id BIGINT NOT NULL REFERENCES integration(id) ON DELETE CASCADE,
  raw_name TEXT NOT NULL, name TEXT, description TEXT, type TEXT NOT NULL, action TEXT,
  category TEXT CHECK (category IN ('SIEM','SOAR','Observability')),
  data_objects TEXT[] NOT NULL DEFAULT '{}',
  version_added TEXT, date_added DATE,
  date_source TEXT CHECK (date_source IN ('changelog','git','package','inferred')),
  via TEXT NOT NULL CHECK (via IN ('rule','heuristic','llm')), confidence REAL NOT NULL DEFAULT 1.0,
  evidence_id BIGINT REFERENCES evidence(id),
  UNIQUE (integration_id, raw_name));

CREATE TABLE api_endpoint (
  id BIGSERIAL PRIMARY KEY, integration_id BIGINT NOT NULL REFERENCES integration(id) ON DELETE CASCADE,
  method TEXT, host TEXT, path_template TEXT NOT NULL,
  auth TEXT NOT NULL DEFAULT 'unknown', pagination TEXT NOT NULL DEFAULT 'unknown',
  rate_limit TEXT NOT NULL DEFAULT 'unknown',
  via TEXT NOT NULL, evidence_id BIGINT REFERENCES evidence(id),
  UNIQUE NULLS NOT DISTINCT (integration_id, method, host, path_template));

CREATE TABLE use_case_endpoint (
  use_case_id BIGINT NOT NULL REFERENCES use_case(id) ON DELETE CASCADE,
  endpoint_id BIGINT NOT NULL REFERENCES api_endpoint(id) ON DELETE CASCADE,
  PRIMARY KEY (use_case_id, endpoint_id));

CREATE TABLE field_mapping (
  id BIGSERIAL PRIMARY KEY, integration_id BIGINT NOT NULL REFERENCES integration(id) ON DELETE CASCADE,
  use_case_id BIGINT REFERENCES use_case(id) ON DELETE SET NULL,
  source_field TEXT NOT NULL, target_field TEXT NOT NULL, target_schema TEXT NOT NULL DEFAULT 'custom',
  transform TEXT, via TEXT NOT NULL, evidence_id BIGINT REFERENCES evidence(id));
CREATE INDEX ON field_mapping (source_field);

CREATE TABLE error_handling (
  integration_id BIGINT PRIMARY KEY REFERENCES integration(id) ON DELETE CASCADE,
  has_retry BOOLEAN, backoff TEXT, max_retries INT, handles_429 BOOLEAN, logs_errors BOOLEAN,
  via TEXT NOT NULL, evidence_id BIGINT REFERENCES evidence(id));

CREATE TABLE permission (
  id BIGSERIAL PRIMARY KEY, integration_id BIGINT NOT NULL REFERENCES integration(id) ON DELETE CASCADE,
  use_case_id BIGINT REFERENCES use_case(id) ON DELETE SET NULL,
  scope_or_role TEXT NOT NULL, via TEXT NOT NULL, evidence_id BIGINT REFERENCES evidence(id));

CREATE TABLE licence_tier (
  id BIGSERIAL PRIMARY KEY, product_id BIGINT NOT NULL REFERENCES product(id) ON DELETE CASCADE,
  tier_name TEXT NOT NULL,
  kind TEXT NOT NULL CHECK (kind IN ('free_trial','nfr','base','licensed','add_on','enterprise_only')),
  rank INT NOT NULL DEFAULT 0,          -- cheapest = 0
  evidence_id BIGINT REFERENCES evidence(id));

CREATE TABLE licence_feature (
  id BIGSERIAL PRIMARY KEY, product_id BIGINT NOT NULL REFERENCES product(id) ON DELETE CASCADE,
  feature TEXT NOT NULL,                -- feature or API scope name
  free_trial TEXT NOT NULL DEFAULT 'unknown' CHECK (free_trial IN ('yes','no','unknown')),
  nfr TEXT NOT NULL DEFAULT 'unknown' CHECK (nfr IN ('yes','no','unknown')),
  licensed TEXT NOT NULL DEFAULT 'unknown' CHECK (licensed IN ('yes','no','unknown')),
  min_tier_id BIGINT REFERENCES licence_tier(id),
  evidence_id BIGINT REFERENCES evidence(id));

CREATE TABLE licence_requirement (
  id BIGSERIAL PRIMARY KEY, product_id BIGINT NOT NULL REFERENCES product(id) ON DELETE CASCADE,
  use_case_type TEXT NOT NULL, action TEXT, tier_id BIGINT REFERENCES licence_tier(id),
  access TEXT NOT NULL DEFAULT 'unknown',  -- key of priority.yaml licence_access
  basis TEXT NOT NULL CHECK (basis IN ('scope_match','doc_statement','unknown')),
  notes TEXT, evidence_id BIGINT REFERENCES evidence(id));

CREATE TABLE priority_score (
  product_id BIGINT NOT NULL REFERENCES product(id) ON DELETE CASCADE,
  use_case_type TEXT NOT NULL, action TEXT NOT NULL DEFAULT '',
  score REAL NOT NULL, tier TEXT NOT NULL CHECK (tier IN ('P1','P2','P3')),
  components JSONB NOT NULL, computed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (product_id, use_case_type, action));

CREATE TABLE integration_change (
  id BIGSERIAL PRIMARY KEY, run_id TEXT NOT NULL, integration_id BIGINT REFERENCES integration(id) ON DELETE SET NULL,
  change TEXT NOT NULL CHECK (change IN ('new','changed','removed')), detail JSONB,
  at TIMESTAMPTZ NOT NULL DEFAULT now());

CREATE TABLE chunk (
  id BIGSERIAL PRIMARY KEY, integration_id BIGINT REFERENCES integration(id) ON DELETE CASCADE,
  evidence_id BIGINT REFERENCES evidence(id), kind TEXT NOT NULL,   -- docs, code, mapping, licence
  text TEXT NOT NULL,
  tsv tsvector GENERATED ALWAYS AS (to_tsvector('english', text)) STORED,
  embedding vector(384), embed_model TEXT NOT NULL);
CREATE INDEX ON chunk USING GIN (tsv);
CREATE INDEX ON chunk USING hnsw (embedding vector_cosine_ops);

CREATE TABLE llm_cache (
  key TEXT PRIMARY KEY, model TEXT NOT NULL, response JSONB NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now());

-- traces
CREATE TABLE run (
  id TEXT PRIMARY KEY, kind TEXT NOT NULL CHECK (kind IN ('ingest','ask','eval','brief')),
  started_at TIMESTAMPTZ NOT NULL DEFAULT now(), ended_at TIMESTAMPTZ,
  status TEXT NOT NULL DEFAULT 'running', input JSONB, sources_read JSONB,
  input_tokens INT NOT NULL DEFAULT 0, output_tokens INT NOT NULL DEFAULT 0,
  cost_usd NUMERIC(12,6) NOT NULL DEFAULT 0, latency_ms INT, counts JSONB, error TEXT);

CREATE TABLE llm_call (
  id BIGSERIAL PRIMARY KEY, run_id TEXT NOT NULL REFERENCES run(id) ON DELETE CASCADE,
  role TEXT NOT NULL, model TEXT NOT NULL, prompt JSONB NOT NULL, response JSONB,
  input_tokens INT, output_tokens INT, cost_usd NUMERIC(12,6), latency_ms INT,
  cache_hit BOOLEAN NOT NULL DEFAULT false, integration_id BIGINT, at TIMESTAMPTZ NOT NULL DEFAULT now());

CREATE TABLE tool_call (
  id BIGSERIAL PRIMARY KEY, run_id TEXT NOT NULL REFERENCES run(id) ON DELETE CASCADE,
  seq INT NOT NULL, tool TEXT NOT NULL, args JSONB NOT NULL, row_count INT,
  evidence_ids BIGINT[] NOT NULL DEFAULT '{}', latency_ms INT, error TEXT);
