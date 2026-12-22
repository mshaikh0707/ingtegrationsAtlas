"""Config contracts (plan.md section 4)."""

from typing import Any, Literal, Self

from pydantic import BaseModel as PydanticModel
from pydantic import ConfigDict, Field, model_validator


class BaseModel(PydanticModel):
    """Reject unknown keys, so a typo in a config file is an error."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)


# Free text; common: manifest, connector, playbook, mapping, changelog, docs, code, metrics, other
Role = str


class DocUrl(BaseModel):
    url: str
    product: str | None = None  # canonical product name, for licensing docs
    kind: Literal["licence", "api_permissions", "addon_doc", "other"] = "other"


class FetchSpec(BaseModel):
    mode: Literal["git", "git_org", "archive_dir", "http_docs"]
    repo: str | None = None  # git
    org: str | None = None  # git_org: organisation name
    repo_filter: str | None = None  # git_org: regex on repo name
    repos: list[str] = []  # explicit repo URLs (alternative to org listing)
    ref: str = "HEAD"
    sparse_paths: list[str] = []  # git: sparse-checkout paths (no-cone patterns)
    path: str | None = None  # archive_dir: folder under ATLAS_DATA_DIR
    urls: list[DocUrl] = []  # http_docs; may be empty while a profile is being filled
    urls_from: Literal["licensing"] | None = None  # http_docs: add licensing_sources.yaml URLs
    api_base: str | None = None  # git_org: API root used to list the organisation's repos

    @model_validator(mode="after")
    def _has_location(self) -> Self:
        if self.mode == "git" and not self.repo:
            raise ValueError("mode git needs 'repo'")
        if self.mode == "git_org" and not self.repos and not (self.org and self.api_base):
            raise ValueError("mode git_org needs 'repos', or both 'org' and 'api_base'")
        if self.mode == "archive_dir" and not self.path:
            raise ValueError("mode archive_dir needs 'path'")
        return self


class NameRule(BaseModel):
    from_: Literal["path", "rule"] = Field("path", alias="from")
    part: int = -1  # path component index


class UnitSpec(BaseModel):
    glob: str = "."  # relative to source root; "." = whole repo is one unit
    require: list[str] = []  # glob(s) that must exist inside the unit
    include: list[str] = []  # fnmatch on unit name; empty = all
    exclude: list[str] = []
    skip_if: dict[str, str] = {}  # file glob -> regex; a matching file marks an unfinished template
    name: NameRule = NameRule()
    link: str | None = None  # "{repo_web}/blob/{commit}/{path}#L{start}-L{end}"


class ConfSelector(BaseModel):
    stanza: str = ".*"  # regex on stanza name
    key: str  # regex on key
    value: str | None = None  # optional regex on value with named groups


class TableSelector(BaseModel):
    heading: str | None = None  # regex on the section heading containing the table
    columns: dict[str, int]  # field -> column index


class Selector(BaseModel):
    role: Role
    jmespath: str | None = None  # JSON / YAML / TOML
    regex: str | None = None  # text; named groups become fields
    conf: ConfSelector | None = None  # .conf / .ini / .spec
    table: TableSelector | None = None  # Markdown tables
    kql: bool = False  # read `Name = expression` from the text `jmespath` finds, or the whole file
    fields: dict[str, str] = {}  # record field -> jmespath relative to each selected item
    many: bool = False  # selection is a list of records
    type: str | None = None  # use-case type hint (taxonomy key)
    action: str | None = None
    category: Literal["SIEM", "SOAR", "Observability"] | None = None
    target_schema: str | None = None  # for field_mappings (CIM, ECS, ...)
    file: str | None = None  # only files matching this glob (relative to the unit)
    name_from_path: int | None = None  # use this path component as the use case's raw name

    @model_validator(mode="after")
    def _one_kind(self) -> Self:
        kinds = [self.regex, self.conf, self.table, None if self.kql else self.jmespath]
        if sum(x is not None for x in kinds) + self.kql != 1:
            raise ValueError("a selector needs exactly one of jmespath, regex, conf, table, kql")
        return self


class ChangelogSpec(BaseModel):
    role: Role = "changelog"
    format: Literal[
        "markdown_table", "markdown_headings", "yaml_list", "keep_a_changelog", "release_notes_dir"
    ]
    columns: dict[str, int] = {}  # markdown_table: version, date, notes
    version_key: str = "version"  # yaml_list
    date_key: str = "date"
    notes_key: str = "changes"
    date_format: str | None = None  # strptime format; without it only ISO dates are read
    filename_version: str | None = None  # release_notes_dir: regex with group 'version'


ScalarField = Literal["name", "version", "publisher", "description", "categories", "product_hint"]
ListField = Literal["use_cases", "endpoints", "field_mappings", "permissions"]


class LLMSpec(BaseModel):
    hint: str = ""
    roles: list[Role] = ["connector", "playbook", "mapping", "docs", "code"]


class DepthSpec(BaseModel):
    # selected: the integrations chosen in the app (deep_selection); a list: unit keys or names.
    deep_if: Literal["selected", "all", "none", "focus_product"] | list[str] = "selected"


class SourceProfile(BaseModel):
    id: str
    platform: str
    default_categories: list[Literal["SIEM", "SOAR", "Observability"]]
    fetch: FetchSpec
    unit: UnitSpec = UnitSpec()
    roles: dict[Role, list[str]] = {}  # role -> globs relative to unit root; first match wins
    rules: dict[str, list[Selector]] = {}  # keys: ScalarField | ListField
    changelog: ChangelogSpec | None = None
    llm: LLMSpec = LLMSpec()
    depth: DepthSpec = DepthSpec()
    # Manifest category -> category of its log ingestion, when the manifest names only one of them.
    category_map: dict[str, Literal["SIEM", "SOAR", "Observability"]] = {}
    # What this source adds around a product's own field names; left out when comparing platforms.
    field_noise: str | None = None
    # File roles read for licence statements, and what in them is not about the product's licence.
    licence_roles: list[Role] = ["docs", "manifest", "connector", "playbook"]
    licence_noise: str | None = None  # regex; e.g. the platform's own subscription
    max_file_bytes: int = 2_000_000


class FocusProduct(BaseModel):
    name: str
    vendor: str
    aliases: list[str] = []


class FuzzySpec(BaseModel):
    merge_at: float = 92
    ask_llm_from: float = 75


class ProductsConfig(BaseModel):
    focus: list[FocusProduct]
    fuzzy: FuzzySpec = FuzzySpec()
    strip_words: list[str] = []

    @model_validator(mode="after")
    def _aliases_unique(self) -> Self:
        owner: dict[str, str] = {}
        for p in self.focus:
            for alias in p.aliases:
                if owner.setdefault(alias.lower(), p.name) != p.name:
                    raise ValueError(f"alias '{alias}' is used by {owner[alias.lower()]}, {p.name}")
        return self


Category = Literal["SIEM", "SOAR", "Observability"]


class UseCaseType(BaseModel):
    category: Category | None
    keywords: list[str] = []


class GlossaryEntry(BaseModel):
    """(Phase 2) A term the chat defines word for word (config/glossary.yaml)."""

    aliases: list[str] = []
    definition: str


class TaxonomyConfig(BaseModel):
    types: dict[str, UseCaseType]
    actions: dict[str, list[str]]
    vocab: dict[Literal["auth", "pagination", "rate_limit", "schemas"], list[str]]


class RoleSpec(BaseModel):
    model: str
    temperature: float | None = None
    max_tokens: int = 2000
    output: Literal["text", "json_schema"] = "text"
    tool_mode: Literal["native", "json_actions"] = "native"
    options: dict[str, Any] = {}  # passed to the provider as they are
    max_input_chars: int | None = None  # extraction excerpts; default limits.extract_input_chars


class Price(BaseModel):
    input: float
    output: float


class EmbeddingSpec(BaseModel):
    provider: Literal["fastembed"] = "fastembed"
    model: str
    dim: int


class Limits(BaseModel):
    extract_input_chars: int = 24000
    agent_max_tool_calls: int = 10
    tool_max_rows: int = 50
    tool_max_chars: int = 12000  # of one tool result, as the model sees it


class ModelsConfig(BaseModel):
    roles: dict[
        Literal[
            "extract",
            "extract_local",
            "extract_session",
            "tiebreak",
            "licence",
            "licence_session",
            "suggest",
            "agent",
            "agent_local",
            "judge",
        ],
        RoleSpec,
    ]
    embeddings: EmbeddingSpec
    prices: dict[str, Price]
    limits: Limits = Limits()


ENV_NAME = r"^[A-Z][A-Z0-9_]{1,63}$"


class ProviderField(BaseModel):
    env: str = Field(pattern=ENV_NAME)  # the .env variable it is stored in
    label: str
    secret: bool = False  # never sent back; only its last 4 characters are shown
    required: bool = True
    placeholder: str = ""
    default: str | None = None


class ProviderTest(BaseModel):
    """One GET that shows the values work without spending tokens. {ENV} is replaced."""

    url: str
    headers: dict[str, str] = {}
    list_models: dict[str, str] | None = None  # {path, key, prefix}: models found become choices


class ProviderModel(BaseModel):
    id: str
    label: str


class Provider(BaseModel):
    name: str
    group: Literal["direct", "local", "cloud"]
    about: str = ""
    note: str = ""
    fields: list[ProviderField] = []
    test: ProviderTest | None = None
    models: list[ProviderModel] = []


class ProvidersConfig(BaseModel):
    providers: dict[str, Provider] = {}


class PriorityConfig(BaseModel):
    weights: dict[Literal["coverage", "maturity", "licence", "depth"], float]
    licence_access: dict[str, float]
    tiers: dict[Literal["p1_top_fraction", "p2_top_fraction"], float]

    @model_validator(mode="after")
    def _weights_sum(self) -> Self:
        if len(self.weights) != 4 or abs(sum(self.weights.values()) - 1) > 1e-6:
            raise ValueError("weights needs all four parts, adding up to 1")
        return self


class ViewDoc(BaseModel):
    description: str
    columns: dict[str, str]
