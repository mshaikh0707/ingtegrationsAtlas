"""Facts read from one integration, before they reach the database (plan.md section 6.1)."""

from typing import Literal

from pydantic import BaseModel

from atlas.config.models import Category

Via = Literal["rule", "heuristic", "llm"]


class Ev(BaseModel):
    """Evidence. `path` is relative to the source's data folder."""

    path: str
    line_start: int
    line_end: int
    quote: str


class UseCaseRec(BaseModel):
    raw_name: str
    name: str | None = None
    description: str | None = None
    type: str | None = None
    action: str | None = None
    category: Category | None = None
    data_objects: list[str] = []
    endpoint_refs: list[str] = []  # "POST /path" strings, linked in the writer
    ev: Ev
    via: Via
    # When it first appeared (plan.md section 6.9), set by chronology.date_use_cases.
    version_added: str | None = None
    date_added: str | None = None  # ISO date
    date_source: Literal["changelog", "git", "package", "inferred"] | None = None
    date_ev: Ev | None = None  # the changelog lines behind it; None for a git date


class EndpointRec(BaseModel):
    method: str | None = None
    url_or_path: str
    auth: str = "unknown"
    pagination: str = "unknown"
    rate_limit: str = "unknown"
    ev: Ev
    via: Via


class MappingRec(BaseModel):
    source_field: str
    target_field: str
    target_schema: str = "custom"
    transform: str | None = None
    use_case_raw_name: str | None = None
    ev: Ev
    via: Via


class ErrorHandlingRec(BaseModel):
    has_retry: bool | None = None
    backoff: str | None = None  # exponential | linear | fixed | none
    max_retries: int | None = None
    handles_429: bool | None = None
    logs_errors: bool | None = None
    ev: Ev
    via: Via


class PermissionRec(BaseModel):
    scope_or_role: str
    use_case_raw_name: str | None = None
    ev: Ev
    via: Via


class LicenceNoteRec(BaseModel):
    """A sentence in the integration's docs that says what licence it needs."""

    statement: str
    tier: str | None = None  # the plan or licence named, as written
    access: str = "licensed"  # a key of priority.yaml licence_access
    use_case_raw_name: str | None = None  # when the statement is in that use case's own file
    ev: Ev
    via: Via


class ChangelogEntry(BaseModel):
    version: str
    date: str | None = None  # ISO date
    notes: str = ""
    ev: Ev


class ChunkRec(BaseModel):
    kind: Literal["docs", "code", "mapping", "licence"]
    text: str
    ev: Ev


class Scalar(BaseModel):
    value: str | list[str]
    ev: Ev
    via: Via


class IntegrationRecord(BaseModel):
    source_id: str
    unit_key: str
    unit_path: str
    commit_or_version: str
    fingerprint: str = ""
    layer: Literal["catalog", "deep"] = "catalog"
    scalars: dict[str, Scalar] = {}
    product_hints: list[str] = []
    use_cases: list[UseCaseRec] = []
    endpoints: list[EndpointRec] = []
    field_mappings: list[MappingRec] = []
    error_handling: ErrorHandlingRec | None = None
    permissions: list[PermissionRec] = []
    licence_notes: list[LicenceNoteRec] = []
    changelog: list[ChangelogEntry] = []
    chunks: list[ChunkRec] = []

    def text(self, field: str) -> str | None:
        scalar = self.scalars.get(field)
        if scalar is None:
            return None
        return scalar.value if isinstance(scalar.value, str) else ", ".join(scalar.value)
