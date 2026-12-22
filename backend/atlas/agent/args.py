"""Arguments of each agent tool. Their JSON schemas are what the model sees."""

import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

Category = Literal["SIEM", "SOAR", "Observability"]


class Args(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ResolveArgs(Args):
    """Find the canonical product, platform, use-case type or action behind a name."""

    text: str = Field(description="The name as the user wrote it")


class FindIntegrationsArgs(Args):
    """Count and list integrations. All filters are optional and combine with AND.
    The result has the exact total and the count per platform."""

    product: str | None = Field(None, description="Product being integrated, any spelling")
    platform: str | None = Field(None, description="Platform the integration is built for")
    category: Category | None = None
    use_case_type: str | None = Field(None, description="A use-case type from the list")
    action: str | None = Field(None, description="A response action from the list")
    auth: str | None = None
    has_retry: bool | None = None
    pagination: str | None = None
    path_contains: str | None = Field(None, description="Text inside an API path")
    target_schema: str | None = Field(None, description="Schema that fields are mapped to")
    added_after: str | None = Field(None, description="ISO date")
    layer: Literal["catalog", "deep"] | None = None
    group_by: Literal["none", "platform", "product"] = "none"


class GetIntegrationArgs(Args):
    """Everything known about one integration: version, use cases, API calls, field mappings."""

    integration_id: int = Field(description="From a find_integrations row")


class CompareMappingsArgs(Args):
    """How a product's fields are mapped on each platform, side by side. Use it for every question
    about field mappings. With `source_field`: where that one field ends up."""

    product: str = Field(description="Product whose data is mapped, any spelling")
    source_field: str | None = Field(
        None, description="A field of the product's own data, such as actor.id"
    )
    platforms: list[str] = Field([], description="Only these platforms; leave out for all")

    @field_validator("platforms", mode="before")
    @classmethod
    def _as_list(cls, value: Any) -> Any:
        return re.split(r"\s*(?:,|\band\b|\bvs\b)\s*", value) if isinstance(value, str) else value


class CoverageArgs(Args):
    """Which platforms cover each product, per category. With `have` and `missing`: products
    that have the first category but not the second."""

    have: Category | None = None
    missing: Category | None = None
    product: str | None = None
    platform: str | None = None
    focus_only: bool = False


class PrioritiesArgs(Args):
    """Which use cases to build first: P1, P2 or P3 per product and use case, with the score's
    parts (coverage, maturity, licence access, depth) and the platforms that have it."""

    product: str | None = Field(None, description="Only this product, any spelling")
    platform: str | None = Field(
        None, description="Only use cases this platform already has. For gaps use missing_on"
    )
    missing_on: str | None = Field(
        None, description="Only use cases this platform lacks: what it does not have, to build"
    )
    tier: Literal["P1", "P2", "P3"] | None = None
    use_case_type: str | None = Field(None, description="A use-case type from the list")


class LicensingArgs(Args):
    """What licence a product's use cases need: its editions, which editions include each
    feature, the minimum edition per use case, what integrations' docs say, and API scopes."""

    product: str = Field(description="Product, any spelling")
    use_case_type: str | None = Field(None, description="Only this use-case type")
    action: str | None = Field(None, description="Only this response action")
