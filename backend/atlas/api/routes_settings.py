"""LLM providers, the model per role and limits: GET, PUT /settings, POST /settings/test.

Provider values live in `.env` and roles and limits in `config/models.yaml`, so the CLI and the
API read the same settings. Secrets are written, never read back: only their last 4 characters.
"""

import logging
import os
import re
from typing import get_args

import httpx
from fastapi import APIRouter, HTTPException

from atlas.api.schemas import (
    ProviderTestRequest,
    ProviderTestResult,
    SettingsChange,
    SettingsField,
    SettingsModel,
    SettingsProvider,
    SettingsResponse,
    SettingsRole,
    SettingsSaved,
)
from atlas.config import edit
from atlas.config.loader import ConfigError, get_config
from atlas.config.models import Provider
from atlas.llm.cost import price_of
from atlas.settings import Settings, get_settings

log = logging.getLogger(__name__)

router = APIRouter()

ROLE_ABOUT = {
    "agent": "Chat answers and build briefs, with tools",
    "agent_local": "Chat answers on the local model",
    "extract": "Deep parsing of chosen integrations",
    "extract_local": "Deep parsing on the local model",
    "extract_session": "Deep parsing answered in a Claude session",
    "suggest": "Drafting source profiles",
    "licence": "Reading vendor licence pages",
    "licence_session": "Reading licence pages, answered in a Claude session",
    "tiebreak": "Deciding close product names",
    "judge": "Grading the eval set",
}
FAMILY_ENV = {"agent": "ATLAS_AGENT_ROLE", "extract": "ATLAS_EXTRACT_ROLE"}
LIMITS = {  # name -> allowed range
    "agent_max_tool_calls": (1, 50),
    "tool_max_rows": (5, 500),
    "tool_max_chars": (1_000, 100_000),
    "extract_input_chars": (2_000, 200_000),
}
TEST_TIMEOUT_S = 8.0
LIST_TIMEOUT_S = 1.5  # finding local models when the page loads
PLACEHOLDER = re.compile(r"\{([A-Z][A-Z0-9_]*)\}")


def _choices(field: str) -> list[str]:
    return list(get_args(Settings.model_fields[field].annotation))


def _saved(env: str) -> str:
    return os.environ.get(env) or edit.read_env().get(env, "")


def _mask(value: str) -> str:
    return "••••••••" + value[-4:] if len(value) >= 12 else "••••••••" if value else ""


def _http_get(url: str, headers: dict[str, str], timeout: float) -> httpx.Response:
    return httpx.get(url, headers=headers, timeout=timeout, follow_redirects=False)


def _fill(template: str, values: dict[str, str]) -> str:
    return PLACEHOLDER.sub(lambda m: values.get(m[1], ""), template)


def _probe(p: Provider, values: dict[str, str], timeout: float) -> ProviderTestResult:
    """Run the provider's test with these values (unsaved ones win over saved ones)."""
    have = {f.env: values.get(f.env) or _saved(f.env) or (f.default or "") for f in p.fields}
    if missing := [f.label for f in p.fields if f.required and not have[f.env]]:
        return ProviderTestResult(
            ok=False, checked="fields", message=f"Fill in {', '.join(missing)} first."
        )
    if p.test is None:
        return ProviderTestResult(
            ok=True,
            checked="fields",
            message="Every field is filled in. The first model call checks the values.",
        )
    url = _fill(p.test.url, have).rstrip("/")
    if not url.startswith(("http://", "https://")):
        return ProviderTestResult(
            ok=False, checked="request", message="The URL must start with http:// or https://."
        )
    headers = {k: _fill(v, have) for k, v in p.test.headers.items()}
    host = httpx.URL(url).host
    try:
        r = _http_get(url, headers, timeout)
    except httpx.HTTPError as e:
        # The message names the host and the error type only, never what was sent.
        return ProviderTestResult(
            ok=False, checked="request", message=f"Could not reach {host} ({type(e).__name__})."
        )
    if r.status_code in (401, 403):
        return ProviderTestResult(
            ok=False,
            checked="request",
            message=f"{host} refused the values (HTTP {r.status_code}).",
        )
    if r.status_code != 200:
        return ProviderTestResult(
            ok=False, checked="request", message=f"{host} answered HTTP {r.status_code}."
        )
    found: list[SettingsModel] = []
    if spec := p.test.list_models:
        try:
            items = r.json().get(spec["path"], [])
            names = sorted({str(x[spec["key"]]) for x in items if isinstance(x, dict)})
        except (ValueError, KeyError, AttributeError):
            names = []
        prefix = spec.get("prefix", "")
        found = [SettingsModel(id=f"{prefix}{n}", label=f"{n} (local)") for n in names]
    message = f"Connected to {host}." + (f" Found {len(found)} models." if spec else "")
    return ProviderTestResult(ok=True, checked="request", message=message, models=found)


def _provider_of(model: str, providers: dict[str, Provider]) -> str | None:
    for pid, p in providers.items():
        if any(m.id == model for m in p.models):
            return pid
    head = model.split("/", 1)[0] + "/"
    for pid, p in providers.items():
        prefixes = {m.id.split("/", 1)[0] + "/" for m in p.models}
        if p.test and p.test.list_models:
            prefixes.add(p.test.list_models.get("prefix", ""))
        if head in prefixes:
            return pid
    return None


def _env_keys(providers: dict[str, Provider]) -> set[str]:
    return {f.env for p in providers.values() for f in p.fields} | set(FAMILY_ENV.values())


@router.get("/settings")
def settings() -> SettingsResponse:
    cfg, s = get_config(), get_settings()
    providers = cfg.providers.providers
    out = []
    for pid, p in providers.items():
        fields = []
        for f in p.fields:
            value = _saved(f.env)
            fields.append(
                SettingsField(
                    env=f.env,
                    label=f.label,
                    secret=f.secret,
                    required=f.required,
                    placeholder=f.placeholder,
                    is_set=bool(value),
                    value=None if f.secret else (value or f.default),
                    last4=value[-4:] if f.secret and len(value) >= 12 else None,
                )
            )
        models = [SettingsModel(id=m.id, label=m.label) for m in p.models]
        if p.test and p.test.list_models:  # local models: ask quietly, an absent server is fine
            found = _probe(p, {}, LIST_TIMEOUT_S)
            models += [m for m in found.models if m.id not in {x.id for x in models}]
        configured = all(
            x.is_set or (f.default and not f.secret)
            for x, f in zip(fields, p.fields, strict=True)
            if f.required
        )
        out.append(
            SettingsProvider(
                id=pid,
                name=p.name,
                group=p.group,
                about=p.about,
                note=p.note,
                fields=fields,
                configured=bool(configured),
                testable=p.test is not None,
                models=models,
            )
        )
    in_use = {s.agent_role, s.extract_role}
    roles = []
    for role, spec in cfg.models.roles.items():
        family = next((f for f in FAMILY_ENV if role.startswith(f)), None)
        price = price_of(cfg.models.prices, spec.model)
        roles.append(
            SettingsRole(
                role=role,
                about=ROLE_ABOUT.get(role, ""),
                family=family,
                in_use=role in in_use if family else True,
                model=spec.model,
                provider=_provider_of(spec.model, providers),
                tool_mode=spec.tool_mode,
                output=spec.output,
                price_input=price.input if price else None,
                price_output=price.output if price else None,
            )
        )
    e = cfg.models.embeddings
    return SettingsResponse(
        providers=out,
        roles=roles,
        agent_role=s.agent_role,
        agent_roles=_choices("agent_role"),
        extract_role=s.extract_role,
        extract_roles=_choices("extract_role"),
        limits=cfg.models.limits.model_dump(),
        embeddings=f"{e.provider} · {e.model} · {e.dim} dims",
    )


@router.post("/settings/test")
def test_provider(body: ProviderTestRequest) -> ProviderTestResult:
    """Try a provider's values with one request that uses no tokens. Nothing is saved."""
    providers = get_config().providers.providers
    if body.provider not in providers:
        raise HTTPException(404, f"There is no provider '{body.provider}'.")
    p = providers[body.provider]
    if unknown := sorted(set(body.values) - {f.env for f in p.fields}):
        raise HTTPException(422, f"{p.name} has no field {', '.join(unknown)}.")
    return _probe(p, body.values, TEST_TIMEOUT_S)


def _preview(env_text: str, keys: set[str], secrets: set[str]) -> str:
    values = {}
    for line in env_text.splitlines():
        m = re.match(r"^\s*([A-Z][A-Z0-9_]*)\s*=\s*(.*)$", line)
        if m and m[1] in keys:
            values[m[1]] = m[2]
    lines = [f"{k}={_mask(v) if k in secrets else v}" for k, v in values.items()]
    return "# .env on the server: only the lines Settings manages\n" + "\n".join(lines)


@router.put("/settings")
def save_settings(body: SettingsChange) -> SettingsSaved:
    """Write the model per role and limits to models.yaml and provider values to .env.

    With dry_run the files are not touched; the response shows what would be written.
    """
    cfg, s = get_config(), get_settings()
    providers = cfg.providers.providers
    allowed = _env_keys(providers)
    secrets = {f.env for p in providers.values() for f in p.fields if f.secret}
    if bad := sorted(set(body.env) - allowed):
        raise HTTPException(422, f"Settings does not manage {', '.join(bad)}.")
    for name, value in body.limits.items():
        if name not in LIMITS:
            raise HTTPException(422, f"There is no limit '{name}'.")
        low, high = LIMITS[name]
        if not low <= value <= high:
            raise HTTPException(422, f"{name} must be between {low:,} and {high:,}.")
    env: dict[str, str | None] = dict(body.env)
    for family, chosen in (("agent", body.agent_role), ("extract", body.extract_role)):
        if chosen is None:
            continue
        if chosen not in _choices(f"{family}_role"):
            raise HTTPException(422, f"'{chosen}' is not a {family} role.")
        env[FAMILY_ENV[family]] = chosen

    models_path = s.config_dir / "models.yaml"
    old_models = models_path.read_text(encoding="utf-8")
    try:
        new_models = edit.edit_models(old_models, body.roles, body.limits)
        old_env = edit.ENV_FILE.read_text(encoding="utf-8") if edit.ENV_FILE.exists() else ""
        new_env = edit.edit_env(old_env, env)
    except edit.EditError as e:
        raise HTTPException(422, str(e)) from None

    changed: list[str] = []
    for role, model in body.roles.items():
        if cfg.models.roles[role].model != model:
            changed.append(f"{role} model")
    for name, value in body.limits.items():
        if getattr(cfg.models.limits, name) != value:
            changed.append(name)
    for key, value in env.items():
        if (value or "") != _saved(key):
            changed.append(key)

    if not body.dry_run and changed:
        edit.write_atomic(models_path, new_models)
        edit.write_atomic(edit.ENV_FILE, new_env)
        edit.apply_env(env)
        get_settings.cache_clear()
        get_config.cache_clear()
        try:
            get_config()
        except ConfigError:  # cannot happen after edit_models checked it; keep the API serving
            log.exception("the config does not load after saving settings")
            edit.write_atomic(models_path, old_models)
            get_config.cache_clear()
            raise HTTPException(
                500, "The saved settings did not load, so models.yaml was put back."
            ) from None
        log.info("settings saved: %s", ", ".join(changed))
    return SettingsSaved(
        saved=not body.dry_run and bool(changed),
        changed=changed,
        models_yaml=new_models,
        env_preview=_preview(new_env, allowed, secrets),
    )
