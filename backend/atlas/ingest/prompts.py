"""The extraction prompt and the schema of its answer (plan.md section 6.7)."""

from typing import Literal

from pydantic import BaseModel, Field

from atlas.config.models import SourceProfile, TaxonomyConfig
from atlas.ingest.records import IntegrationRecord
from atlas.ingest.trim import Excerpt

PROMPT_VERSION = "extract-v1.1"  # v1 plus rule 10


class ExEv(BaseModel):
    path: str
    line_start: int
    line_end: int
    quote: str = Field(max_length=400)  # copied verbatim; 200 asked for, some slack allowed


class ExUseCase(BaseModel):
    raw_name: str
    name: str | None = None
    type: str
    action: str | None = None
    category: Literal["SIEM", "SOAR", "Observability"] | None = None
    data_objects: list[str] = []
    endpoints: list[str] = []
    ev: ExEv


class ExEndpoint(BaseModel):
    method: str | None = None
    url_or_path: str
    auth: str = "unknown"
    pagination: str = "unknown"
    rate_limit: str = "unknown"
    ev: ExEv


class ExMapping(BaseModel):
    source_field: str
    target_field: str
    target_schema: str = "custom"
    transform: str | None = None
    use_case_raw_name: str | None = None
    ev: ExEv


class ExErrorHandling(BaseModel):
    has_retry: bool | None = None
    backoff: str | None = None
    max_retries: int | None = None
    handles_429: bool | None = None
    logs_errors: bool | None = None
    ev: ExEv


class ExPermission(BaseModel):
    scope_or_role: str
    use_case_raw_name: str | None = None
    ev: ExEv


class ExtractionOutput(BaseModel):
    products: list[str] = []
    use_cases: list[ExUseCase] = []
    endpoints: list[ExEndpoint] = []
    field_mappings: list[ExMapping] = []
    error_handling: ExErrorHandling | None = None
    permissions: list[ExPermission] = []


SYSTEM = """You extract facts about ONE software integration from excerpts of its files.
Return JSON that matches the schema exactly.

Rules:
1. Use only the excerpts. Never use outside knowledge about the product or platform.
2. Every item needs ev: the file path, the line numbers shown before "|", and a quote
   copied character for character from those lines (at most 200 characters).
3. If a fact is not in the excerpts, leave it out. Do not guess.
4. Use-case type must be one of: {types}. Use "other" if none fits.
5. action: one of {actions} when the use case performs that action, else null.
6. category: SIEM (ingesting logs, alerts, intel, assets, vulnerabilities),
   SOAR (enrichment, response actions, case or identity management), Observability (metrics).
7. auth: one of {auth}. pagination: one of {pagination}. rate_limit: one of {rate_limit}.
   Use "unknown" if the excerpts do not show it; use "none_found" for rate_limit only when
   the code that calls the API is shown and has no handling.
8. Do not repeat anything listed under ALREADY FOUND; you may add endpoints to those use cases.
9. data_objects: the kinds of data the use case reads or changes (e.g. "system log events",
   "device", "user"), in a few words each.
10. List at most {max_items} items of each kind, the ones the integration relies on most."""


MAX_ITEMS = 12  # of each kind; a longer answer can outgrow the model's output limit


def system(taxonomy: TaxonomyConfig) -> str:
    return SYSTEM.format(
        max_items=MAX_ITEMS,
        types=", ".join(taxonomy.types),
        actions=", ".join(taxonomy.actions),
        auth=", ".join(taxonomy.vocab["auth"]),
        pagination=", ".join(taxonomy.vocab["pagination"]),
        rate_limit=", ".join(taxonomy.vocab["rate_limit"]),
    )


def user(profile: SourceProfile, rec: IntegrationRecord, excerpts: list[Excerpt]) -> str:
    raw_names = ", ".join(u.raw_name for u in rec.use_cases) or "none"
    blocks = "\n".join(
        f"=== {e.path} lines {e.line_start}-{e.line_end} ===\n{e.text}" for e in excerpts
    )
    return (
        f"PLATFORM: {profile.platform}\n"
        f"ABOUT THIS PLATFORM: {profile.llm.hint}\n"
        f"INTEGRATION: {rec.text('name') or rec.unit_key} "
        f"(version {rec.text('version') or 'unknown'})\n"
        "ALREADY FOUND:\n"
        f"- use cases: {raw_names}\n"
        f"- field mappings: {len(rec.field_mappings)}\n"
        f"EXCERPTS:\n{blocks}"
    )
