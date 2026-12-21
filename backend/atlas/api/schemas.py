"""Request and response bodies of the HTTP API (plan.md §7.5)."""

from datetime import datetime
from typing import Any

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


class IntegrationRow(BaseModel):
    integration_id: int
    name: str
    platform: str
    version: str | None
    layer: str
    url: str  # the integration at the indexed commit, else its evidence, else the stored file
    categories: list[str]  # SIEM, SOAR or Observability, from its use cases
    use_cases: int
    evidence_id: int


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
    last_ingest: RunSummary | None


class IngestRequest(BaseModel):
    source_ids: list[str] = []  # empty: every source
    reextract: bool = False


class IngestStarted(BaseModel):
    run_id: str  # follow it at /runs/{run_id}
