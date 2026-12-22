"""The label files in `eval/`: what a person read in the sources, to compare the index with."""

import json
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, model_validator

from atlas.config.loader import Config


class GoldError(Exception):
    """A label file is missing or invalid."""


class Gold(BaseModel):
    model_config = ConfigDict(extra="forbid")


class GoldUseCase(Gold):
    raw_name: str
    aliases: list[str] = []
    type: list[str] = []  # any of these is right
    action: list[str | None] = [None]
    at: str  # path:line, where a person can check it


class GoldEndpoint(Gold):
    method: str
    path: str
    base: str = ""  # start of `path` that comes from a base URL, so may be left out
    at: str


class GoldMapping(Gold):
    source: list[str]  # any of these; a target can be filled from several fields
    target: str
    at: str


class GoldPermission(Gold):
    scope_or_role: str
    aliases: list[str] = []
    at: str


class GoldErrors(Gold):
    has_retry: bool | None = None  # None: the files do not say
    handles_429: bool | None = None
    at: str = ""


class GoldVersion(Gold):
    value: str
    at: str


class GoldIntegration(Gold):
    """`optional_*` items are right to find and not wrong to miss."""

    source_id: str
    unit_key: str
    status: Literal["draft", "checked"]
    checked_by: str | None = None
    version: GoldVersion
    use_cases: list[GoldUseCase] = []
    optional_use_cases: list[GoldUseCase] = []
    endpoints: list[GoldEndpoint] = []
    optional_endpoints: list[GoldEndpoint] = []
    mapping_files: list[str] = []  # the files whose mappings are all labelled
    mappings: list[GoldMapping] = []
    optional_mappings: list[GoldMapping] = []
    error_handling: GoldErrors = GoldErrors()
    permissions: list[GoldPermission] = []
    optional_permissions: list[GoldPermission] = []
    notes: str = ""


class GoldName(Gold):
    source_id: str
    unit_key: str
    raw_name: str
    product: str
    unsure: str | None = None  # why it could be grouped differently; not scored


class GoldNames(Gold):
    status: Literal["draft", "checked"]
    checked_by: str | None = None
    names: list[GoldName]


class Expect(Gold):
    count: int | None = None
    all: list[str | list[str]] = []  # every entry must appear; a list means any of its texts
    none: list[str] = []
    not_covered: bool = False

    @model_validator(mode="after")
    def something(self) -> "Expect":
        if self.count is None and not self.all and not self.not_covered:
            raise ValueError("needs count, all or not_covered")
        return self


class Question(Gold):
    id: str
    group: str
    basis: Literal["source", "index"]
    question: str
    expect: Expect


class Questions(Gold):
    status: Literal["draft", "checked"]
    checked_by: str | None = None
    questions: list[Question]


def load_integrations(folder: Path, cfg: Config) -> list[GoldIntegration]:
    out = []
    for path in sorted((folder / "gold" / "extraction").glob("*.json")):
        try:
            gold = GoldIntegration.model_validate_json(path.read_text(encoding="utf-8"))
        except ValueError as e:
            raise GoldError(f"{path}: {e}") from None
        for u in gold.use_cases:
            bad = [t for t in u.type if t not in cfg.taxonomy.types]
            bad += [a for a in u.action if a and a not in cfg.taxonomy.actions]
            if bad or not u.type:
                raise GoldError(f"{path}: '{u.raw_name}' has no type, or not in taxonomy: {bad}")
        out.append(gold)
    if not out:
        raise GoldError(f"No labels in {folder / 'gold' / 'extraction'}.")
    return out


def load_names(folder: Path) -> GoldNames:
    path = folder / "gold" / "products.json"
    try:
        return GoldNames.model_validate(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError) as e:
        raise GoldError(f"{path}: {e}") from None


def load_questions(folder: Path) -> Questions:
    path = folder / "questions.yaml"
    try:
        found = Questions.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
    except (OSError, ValueError, yaml.YAMLError) as e:
        raise GoldError(f"{path}: {e}") from None
    ids = [q.id for q in found.questions]
    if len(set(ids)) != len(ids):
        raise GoldError(f"{path}: question ids are not unique")
    return found
