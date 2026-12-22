"""Request and response bodies of the HTTP API (plan.md §7.5)."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from atlas.agent.citations import Citation
from atlas.trace import RunUsage as Usage

__all__ = ["Citation", "Usage"]

MAX_QUESTION = 1000


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=MAX_QUESTION)
    # Chosen by the client; the server keeps that conversation's last turns in memory.
    session_id: str | None = Field(None, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")


class AskResponse(BaseModel):
    answer: str
    citations: list[Citation]
    run_id: str
    usage: Usage


class BriefRequest(BaseModel):
    product: str = Field(min_length=1, max_length=200)
    platform: str = Field(min_length=1, max_length=100)


class CoverageCell(BaseModel):
    product: str
    platform: str
    category: str | None  # None: integrations whose use cases are not known yet
    integrations: int
    use_cases: int
    evidence_id: int | None  # one use case behind the cell


class CoverageResponse(BaseModel):
    platforms: list[str]  # every configured platform, also those not indexed yet
    products: list[str]  # focus products first, also those without integrations
    cells: list[CoverageCell]
    totals: dict[str, int]  # indexed integrations per platform; 0 when not indexed yet


class EvidenceRow(BaseModel):
    id: int
    source_id: str
    path: str
    line_start: int | None
    line_end: int | None
    url: str | None
    quote: str
    link: str  # its url, else the /files link to the stored lines


class IntegrationRow(BaseModel):
    integration_id: int
    name: str
    platform: str
    version: str | None
    layer: str
    url: str  # the integration at the indexed commit, else its evidence, else the stored file
    products: list[str]
    categories: list[str]  # SIEM, SOAR or Observability, from its use cases
    use_cases: int
    endpoints: int
    mappings: int
    has_retry: bool | None  # None: not known
    evidence_id: int


class IntegrationList(BaseModel):
    total: int  # matching integrations, before limit and offset
    rows: list[IntegrationRow]


class UseCaseRow(BaseModel):
    name: str | None  # readable name; None when only the raw name is known
    raw_name: str
    type: str | None
    action: str | None
    category: str | None
    version_added: str | None
    date_added: str | None
    evidence: EvidenceRow | None


class EndpointRow(BaseModel):
    method: str | None
    host: str | None
    path_template: str
    auth: str | None
    pagination: str | None
    rate_limit: str | None
    use_cases: list[str]
    evidence: EvidenceRow | None


class MappingRow(BaseModel):
    source_field: str
    target_field: str
    target_schema: str | None
    transform: str | None
    use_case: str | None
    evidence: EvidenceRow | None


class ErrorHandling(BaseModel):
    has_retry: bool | None
    backoff: str | None
    handles_429: bool | None
    logs_errors: bool | None
    evidence: EvidenceRow | None


class PermissionRow(BaseModel):
    scope_or_role: str
    use_case: str | None
    evidence: EvidenceRow | None


class IntegrationDetail(BaseModel):
    integration: IntegrationRow
    source_id: str
    publisher: str | None
    aliases: list[str]  # other names of its products
    evidence: EvidenceRow | None  # for the integration itself
    version_evidence: EvidenceRow | None
    use_cases: list[UseCaseRow]
    endpoints: list[EndpointRow]
    mappings: list[MappingRow]  # at most 500; integration.mappings has the total
    error_handling: ErrorHandling | None  # None: nothing known
    permissions: list[PermissionRow]


class RunSummary(BaseModel):
    id: str
    kind: str
    started_at: datetime
    ended_at: datetime | None
    status: str
    input: dict | None  # the question, or what was ingested
    error: str | None
    input_tokens: int
    output_tokens: int
    cost_usd: float
    latency_ms: int | None
    counts: dict | None


class RunDetail(RunSummary):
    sources_read: list | None
    llm_calls: list[dict[str, Any]]  # in order, with prompt and response
    tool_calls: list[dict[str, Any]]  # in order, each with the evidence rows it returned


class StatsResponse(BaseModel):
    integrations: int
    products: int  # with at least one integration
    focus_products: int
    platforms: list[str]  # every configured platform
    by_platform: dict[str, int]  # integrations
    by_layer: dict[str, int]  # integrations
    by_category: dict[str, int]  # integrations with a use case of that category
    field_mappings: dict[str, int]  # per platform
    endpoints: int  # API endpoints read from integrations
    last_ingest: RunSummary | None


class IngestRequest(BaseModel):
    source_ids: list[str] = []  # empty: every source
    reextract: bool = False
    selected_only: bool = False  # only the integrations chosen for a deep read
    limit: int | None = Field(default=None, ge=1)  # at most this many per source; None: all
    units: list[str] = Field(default=[], max_length=500)  # only these, as SOURCE:KEY
    deep: bool = False  # with units: also choose them for a deep read
    offline: bool = False  # read the files saved before; no network
    list_only: bool = False  # download and list what the sources offer; read no integration


class IngestStarted(BaseModel):
    run_id: str  # follow it at /runs/{run_id}


class SourceRun(BaseModel):
    """The last ingest that read one source, with that source's own counts."""

    run_id: str
    status: str
    started_at: datetime
    ended_at: datetime | None
    error: str | None
    counts: dict[str, float]  # new, changed, skipped, failed, removed, catalog, deep, pages, ...


class SourceRow(BaseModel):
    id: str
    platform: str
    categories: list[str]  # default categories
    fetch_mode: str
    locations: list[str]  # repos, organisation, folder or page URLs, as configured
    ref: str
    unit_glob: str
    unit_require: list[str]
    roles: list[str]
    rules: list[str]  # fields with extraction rules
    llm_hint: str
    deep_if: str | list[str]
    profile: str  # the profile file as written
    indexed: bool  # ingested at least once
    integrations: int  # status ok
    deep: int  # of those, read in full
    removed: int
    failed: int
    last_commit: str | None
    fetched_at: datetime | None
    profile_changed: bool  # differs from the profile of the last ingest
    packages: int | None  # archive_dir only: archives waiting in its folder
    last_run: SourceRun | None


class SourcesResponse(BaseModel):
    sources: list[SourceRow]
    running: RunSummary | None  # an ingest in progress


class SourceProduct(BaseModel):
    product: str
    is_focus: bool
    integrations: int  # of this source, for the product
    deep: int  # of those, read in full
    use_cases: int
    categories: list[str]  # SIEM, SOAR or Observability, from the use cases


class SourceProducts(BaseModel):
    """The products one source's integrations are for: GET /sources/{id}/products."""

    source_id: str
    platform: str
    integrations: int  # the source's integrations, all products
    products: list[SourceProduct]  # focus products first, then by integrations


class AvailableIntegration(BaseModel):
    unit_key: str  # with the source id, what POST /ingest takes in `units`
    name: str
    folder: str
    focus_product: str | None  # the focus product it is named after
    status: Literal["available", "indexed", "deep", "failed"]
    integration_id: int | None  # once indexed


class AvailableIntegrations(BaseModel):
    """What a source offers, ingested or not: GET /sources/{id}/available."""

    source_id: str
    platform: str
    fetched_at: datetime | None  # when its files were last downloaded; None: never
    rows: list[AvailableIntegration]  # by name


class ProfileCheckRequest(BaseModel):
    profile: str = Field(max_length=50_000)  # YAML of one source profile


class ProfileCheck(BaseModel):
    ok: bool
    id: str | None
    exists: bool  # a source with this id is configured; saving replaces it
    problems: list[str]


SelectionStatus = Literal["queued", "parsed", "waiting", "failed"]


class SelectionRow(BaseModel):
    """An integration chosen for a deep read, and how its last read went."""

    integration_id: int | None  # None: no longer in the index
    source_id: str
    unit_key: str
    name: str | None
    platform: str | None
    products: list[str]
    layer: str | None
    use_cases: int
    endpoints: int
    mappings: int
    selected_at: datetime
    parsed_at: datetime | None
    status: SelectionStatus  # waiting: an offline model has not answered yet
    last_error: str | None
    last_counts: dict | None  # what the last deep read added


class SelectionResponse(BaseModel):
    extract_role: str
    extract_model: str
    offline: bool  # the model answers only through `atlas extract answers`
    waiting_answers: int  # requests in the outbox with no answer yet
    running: RunSummary | None  # an ingest in progress
    rows: list[SelectionRow]


class SelectionRequest(BaseModel):
    integration_ids: list[int] = Field(min_length=1, max_length=500)


class SelectionChange(BaseModel):
    added: int
    unknown: list[int]  # ids not in the index


class SettingsField(BaseModel):
    env: str
    label: str
    secret: bool
    required: bool
    placeholder: str
    is_set: bool
    value: str | None  # None for a secret: it is never sent back
    last4: str | None  # a secret's last 4 characters, when it is long enough to show them


class SettingsModel(BaseModel):
    id: str
    label: str


class SettingsProvider(BaseModel):
    id: str
    name: str
    group: Literal["direct", "local", "cloud"]
    about: str
    note: str
    fields: list[SettingsField]
    configured: bool  # every required field has a value
    testable: bool  # a test makes a real request; otherwise it only checks the fields
    models: list[SettingsModel]  # with any found by its test (local models)


class SettingsRole(BaseModel):
    role: str
    about: str
    family: Literal["agent", "extract"] | None  # one of these is in use, chosen in .env
    in_use: bool
    model: str
    provider: str | None
    tool_mode: str
    output: str
    price_input: float | None  # USD per million tokens; None: not in the price table
    price_output: float | None


class SettingsResponse(BaseModel):
    providers: list[SettingsProvider]
    roles: list[SettingsRole]
    agent_role: str
    agent_roles: list[str]
    extract_role: str
    extract_roles: list[str]
    limits: dict[str, int]
    embeddings: str


class ProviderTestRequest(BaseModel):
    provider: str
    values: dict[str, str] = {}  # unsaved values to try; saved ones are used for the rest


class ProviderTestResult(BaseModel):
    ok: bool
    checked: Literal["request", "fields"]
    message: str
    models: list[SettingsModel] = []


class SettingsChange(BaseModel):
    roles: dict[str, str] = {}  # role -> model id
    limits: dict[str, int] = {}
    env: dict[str, str | None] = {}  # provider values to set; None removes one
    agent_role: str | None = None
    extract_role: str | None = None
    dry_run: bool = False


class SettingsSaved(BaseModel):
    saved: bool
    changed: list[str]  # what differs from the files now
    models_yaml: str  # the whole file as it would be written
    env_preview: str  # only the lines Settings manages, secrets masked


class GraphCapability(BaseModel):
    type: str  # use-case type from the taxonomy
    category: str | None
    use_cases: int


class GraphLink(BaseModel):
    """One product on one platform."""

    platform: str
    integrations: int
    deep: int  # of those, read in full
    capabilities: list[GraphCapability]


class GraphProduct(BaseModel):
    product: str
    is_focus: bool
    links: list[GraphLink]


class GraphPlatform(BaseModel):
    platform: str
    indexed: bool  # False: nothing read yet, so a missing link is unknown, not a gap
    integrations: int
    schemas: dict[str, int]  # field mappings per target schema


class Graph(BaseModel):
    """Every indexed product and platform: GET /graph."""

    platforms: list[GraphPlatform]
    products: list[GraphProduct]


class ProductGraphIntegration(BaseModel):
    integration_id: int
    name: str
    platform: str
    version: str | None
    layer: str
    other_products: list[str]  # it also covers these
    evidence_id: int | None


class ProductGraphEndpoint(BaseModel):
    endpoint_id: int
    integration_id: int
    method: str | None
    host: str | None  # None: the source does not state it
    path_template: str
    auth: str | None
    evidence_id: int | None


class ProductGraphCapability(BaseModel):
    integration_id: int
    type: str
    category: str | None
    use_cases: int
    names: list[str]
    evidence_id: int | None


class ProductGraphSchema(BaseModel):
    integration_id: int
    schema_name: str = Field(alias="schema")  # "schema" is taken on BaseModel
    mappings: int
    evidence_id: int | None


class ProductGraphScope(BaseModel):
    integration_id: int
    scope: str
    evidence_id: int | None


class ProductGraph(BaseModel):
    """One product's integrations and what each connects it to: GET /graph/products/{name}."""

    product: str
    platforms: list[str]  # every configured platform
    indexed: list[str]
    integrations: list[ProductGraphIntegration]
    endpoints: list[ProductGraphEndpoint]
    capabilities: list[ProductGraphCapability]
    schemas: list[ProductGraphSchema]
    scopes: list[ProductGraphScope]
    evidence: dict[int, EvidenceRow]  # every evidence id above, to open its source
