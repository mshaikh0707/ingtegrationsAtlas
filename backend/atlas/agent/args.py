"""Arguments of each agent tool. Their JSON schemas are what the model sees."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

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


class CoverageArgs(Args):
    """Which platforms cover each product, per category. With `have` and `missing`: products
    that have the first category but not the second."""

    have: Category | None = None
    missing: Category | None = None
    product: str | None = None
    platform: str | None = None
    focus_only: bool = False
