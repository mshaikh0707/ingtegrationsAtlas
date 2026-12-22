"""Load and cross-check every config file."""

import hashlib
import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, get_args

import jmespath
import yaml
from jmespath.exceptions import JMESPathError
from pydantic import BaseModel, ValidationError

from atlas.config.models import (
    DocUrl,
    GlossaryEntry,
    ListField,
    ModelsConfig,
    PriorityConfig,
    ProductsConfig,
    ProvidersConfig,
    ScalarField,
    SourceProfile,
    TaxonomyConfig,
    ViewDoc,
)
from atlas.settings import get_settings

RULE_FIELDS = {*get_args(ScalarField), *get_args(ListField)}


class ConfigError(Exception):
    """One or more config files are invalid; the message lists every problem."""


class Config(BaseModel):
    profiles: dict[str, SourceProfile]
    products: ProductsConfig
    taxonomy: TaxonomyConfig
    models: ModelsConfig
    priority: PriorityConfig
    providers: ProvidersConfig
    licensing: dict[str, list[DocUrl]]
    views: dict[str, ViewDoc]
    schemas: dict[str, frozenset[str]]  # schema -> its official field names
    glossary: dict[str, GlossaryEntry] = {}  # term -> definition, for the chat's guard


def profile_hash(profile: SourceProfile) -> str:
    dump = json.dumps(profile.model_dump(mode="json", by_alias=True), sort_keys=True)
    return hashlib.sha256(dump.encode()).hexdigest()


def _read(path: Path) -> Any:
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except FileNotFoundError:
        raise ConfigError(f"{path.name}: file not found") from None
    except yaml.YAMLError as e:
        raise ConfigError(f"{path.name}: invalid YAML: {e}") from None


def _validate[M: BaseModel](model: type[M], data: Any, where: str) -> M:
    try:
        return model.model_validate(data)
    except ValidationError as e:
        lines = [f"{where}: {'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors()]
        raise ConfigError("\n".join(lines)) from None


def check_profile(p: SourceProfile, taxonomy: TaxonomyConfig) -> list[str]:
    """Problems Pydantic cannot see: names that must exist elsewhere, and bad expressions."""
    out: list[str] = []
    roles = set(p.roles)
    for field, selectors in p.rules.items():
        if field not in RULE_FIELDS:
            out.append(f"rules.{field}: unknown field, expected one of {sorted(RULE_FIELDS)}")
        for i, s in enumerate(selectors):
            at = f"rules.{field}.{i}"
            if s.role not in roles:
                out.append(f"{at}: role '{s.role}' is not defined under roles")
            if s.type and s.type not in taxonomy.types:
                out.append(f"{at}: unknown taxonomy type '{s.type}'")
            if s.action and s.action not in taxonomy.actions:
                out.append(f"{at}: unknown taxonomy action '{s.action}'")
            if s.target_schema and s.target_schema not in taxonomy.vocab["schemas"]:
                out.append(f"{at}: unknown target_schema '{s.target_schema}'")
            for expr in [s.jmespath, *s.fields.values()]:
                if expr:
                    try:
                        jmespath.compile(expr)
                    except JMESPathError as e:
                        out.append(f"{at}: bad jmespath '{expr}': {e}")
            patterns = [s.regex]
            if s.conf:
                patterns += [s.conf.stanza, s.conf.key, s.conf.value]
            if s.table:
                patterns.append(s.table.heading)
            for pattern in filter(None, patterns):
                try:
                    re.compile(pattern)
                except re.error as e:
                    out.append(f"{at}: bad regex '{pattern}': {e}")
    for name in ("field_noise", "licence_noise"):
        try:
            re.compile(getattr(p, name) or "")
        except re.error as e:
            out.append(f"{name}: bad regex: {e}")
    if p.changelog and p.changelog.role not in roles:
        out.append(f"changelog: role '{p.changelog.role}' is not defined under roles")
    return out


def _field_list(path: Path) -> frozenset[str]:
    """One field name per line; lines starting with `#` are comments."""
    lines = path.read_text(encoding="utf-8").splitlines()
    return frozenset(x.strip() for x in lines if x.strip() and not x.startswith("#"))


def load_all(config_dir: Path) -> Config:
    problems: list[str] = []

    def attempt(fn):
        try:
            return fn()
        except ConfigError as e:
            problems.append(str(e))
            return None

    def single(name: str, model: type[BaseModel]):
        return attempt(lambda: _validate(model, _read(config_dir / name), name))

    products = single("products.yaml", ProductsConfig)
    taxonomy = single("taxonomy.yaml", TaxonomyConfig)
    models = single("models.yaml", ModelsConfig)
    priority = single("priority.yaml", PriorityConfig)
    providers = (
        single("providers.yaml", ProvidersConfig)
        if (config_dir / "providers.yaml").exists()
        else ProvidersConfig()
    )

    licensing: dict[str, list[DocUrl]] = {}
    raw_licensing = attempt(lambda: _read(config_dir / "licensing_sources.yaml")) or {}
    for product, urls in raw_licensing.items():
        where = f"licensing_sources.yaml: {product}"
        if products and product not in {f.name for f in products.focus}:
            problems.append(f"{where}: not a focus product in products.yaml")
        checked = [
            attempt(lambda d={"product": product, **u}, w=where: _validate(DocUrl, d, w))
            for u in urls
        ]
        licensing[product] = [u for u in checked if u]

    views: dict[str, ViewDoc] = {}
    for name, doc in (attempt(lambda: _read(config_dir / "views.yaml")) or {}).items():
        if view := attempt(lambda d=doc, n=name: _validate(ViewDoc, d, f"views.yaml: {n}")):
            views[name] = view

    profiles: dict[str, SourceProfile] = {}
    for path in sorted((config_dir / "sources").glob("*.yaml")):
        where = f"sources/{path.name}"
        p = attempt(lambda x=path, w=where: _validate(SourceProfile, _read(x), w))
        if not p:
            continue
        if p.id != path.stem:
            problems.append(f"{where}: id '{p.id}' must match the file name")
        if taxonomy:
            problems += [f"{where}: {x}" for x in check_profile(p, taxonomy)]
        profiles[p.id] = p

    for p in profiles.values():
        if p.fetch.urls_from == "licensing":
            p.fetch.urls = [*p.fetch.urls, *(u for urls in licensing.values() for u in urls)]

    schemas = {p.stem: _field_list(p) for p in sorted((config_dir / "schemas").glob("*.txt"))}
    for name in schemas:
        if taxonomy and name not in taxonomy.vocab["schemas"]:
            problems.append(f"schemas/{name}.txt: '{name}' is not in the taxonomy's schemas")

    glossary: dict[str, GlossaryEntry] = {}
    if (config_dir / "glossary.yaml").exists():
        for term, doc in (attempt(lambda: _read(config_dir / "glossary.yaml")) or {}).items():
            if entry := attempt(
                lambda d=doc, t=term: _validate(GlossaryEntry, d, f"glossary.yaml: {t}")
            ):
                glossary[str(term)] = entry

    if problems:
        raise ConfigError("\n".join(problems))
    return Config(
        profiles=profiles,
        products=products,
        taxonomy=taxonomy,
        models=models,
        priority=priority,
        providers=providers,
        licensing=licensing,
        views=views,
        schemas=schemas,
        glossary=glossary,
    )


@lru_cache
def get_config() -> Config:
    return load_all(get_settings().config_dir)
