"""What a new integration should cover, from what the other platforms already do (plan.md 7.4).

`build_brief(product, platform)` reads the product's use cases, endpoints, field mappings,
error handling, permissions, licence and priority rows on every platform except the target,
groups the use cases by type, and asks the `agent` model once (no tools) for a short summary
that may cite only the evidence ids it was given. Sentences without a valid citation are
dropped; when nothing is left, or the model is unavailable, a summary is written from the rows.
"""

import logging
import re
from collections import defaultdict
from typing import Any, Literal

from pydantic import BaseModel
from sqlalchemy import Connection, text

from atlas import trace
from atlas.agent import prompts
from atlas.agent.citations import MARKER, Citation, local_link
from atlas.agent.tools import Names
from atlas.config.loader import get_config
from atlas.llm import gateway
from atlas.llm.gateway import LLMOutputError, LLMUnavailable
from atlas.settings import get_settings
from atlas.store.db import agent_engine

log = logging.getLogger(__name__)

MAX_ROWS = 60  # endpoints, mappings and permissions each; the rest are counted, not listed
MAX_PROMPT_LINES = 80
SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z])")


class PlatformRef(BaseModel):
    platform: str
    integration: str
    cite: int | None = None


class EndpointRow(BaseModel):
    platform: str
    integration: str
    method: str | None
    path: str
    auth: str | None = None
    cite: int | None = None


class UseCaseRow(BaseModel):
    use_case: str
    type: str
    action: str | None
    category: str | None
    on_target: bool  # the target platform already has it for this product
    usual: bool  # the target platform has use cases of this type for any product
    platforms: list[PlatformRef]
    endpoints: list[EndpointRow]
    licence: str | None = None
    licence_cite: int | None = None
    priority: str | None = None


class MappingRow(BaseModel):
    platform: str
    integration: str
    source_field: str
    target_field: str
    target_schema: str
    cite: int | None = None


class ErrorHandlingRow(BaseModel):
    platform: str
    integration: str
    has_retry: bool | None
    backoff: str | None
    handles_429: bool | None
    cite: int | None = None


class PermissionRow(BaseModel):
    platform: str
    integration: str
    scope_or_role: str
    cite: int | None = None


class BriefStats(BaseModel):
    other_platforms: int
    use_cases: int
    to_build: int
    sources: int


class Brief(BaseModel):
    product: str
    platform: str
    exists: bool  # the product already has an integration on the target platform
    on_target: list[PlatformRef]
    other_platforms: list[str]
    categories: list[str]
    summary: str
    summary_by: Literal["model", "rules"]
    summary_note: str | None = None
    sections: dict[str, list[UseCaseRow]]
    endpoints: list[EndpointRow]
    mappings: list[MappingRow]
    error_handling: list[ErrorHandlingRow]
    permissions: list[PermissionRow]
    truncated: dict[str, int]  # rows left out of each list
    stats: BriefStats
    citations: list[Citation]
    run_id: str
    usage: trace.RunUsage


class _Cites:
    """Numbers evidence ids in order of first use."""

    def __init__(self) -> None:
        self.order: dict[int, int] = {}

    def __call__(self, evidence_id: int | None) -> int | None:
        if evidence_id is None:
            return None
        return self.order.setdefault(evidence_id, len(self.order) + 1)


def _rows(c: Connection, sql: str, **values: Any) -> list[Any]:
    return list(c.execute(text(sql), values).all())


def _label(r: Any) -> str:
    return r.name or (r.action.replace("_", " ") if r.action else None) or r.raw_name


def _key(r: Any) -> str:
    return r.action or re.sub(r"\W+", " ", (r.name or r.raw_name).lower()).strip()


def _gather(c: Connection, product: str, platform: str) -> dict[str, Any]:
    p = {"product": product, "platform": platform}
    integrations = _rows(
        c,
        "SELECT integration_id, platform, name, evidence_id FROM v_integration "
        "WHERE :product = ANY(products) ORDER BY platform, name",
        **p,
    )
    use_cases = _rows(
        c,
        "SELECT use_case_id, integration_id, platform, integration, raw_name, name, type, action, "
        "category, "
        "evidence_id FROM v_use_case WHERE product = :product ORDER BY type, platform, use_case_id",
        **p,
    )
    usual = set(
        c.execute(
            text("SELECT DISTINCT type FROM v_use_case WHERE platform = :platform"), p
        ).scalars()
    )
    endpoints = _rows(
        c,
        "SELECT endpoint_id, integration_id, platform, integration, method, path_template, auth, "
        "use_cases, has_retry, backoff, handles_429, evidence_id, error_handling_evidence_id "
        "FROM v_endpoint "
        "WHERE :product = ANY(products) AND platform <> :platform "
        "ORDER BY platform, integration, path_template",
        **p,
    )
    # The agent reads views only: an endpoint names its use cases, within its integration.
    by_name = {(u.integration_id, u.raw_name): u.use_case_id for u in use_cases}
    links = [
        (by_name[(e.integration_id, n)], e.endpoint_id)
        for e in endpoints
        for n in e.use_cases
        if (e.integration_id, n) in by_name
    ]
    mappings = _rows(
        c,
        "SELECT platform, integration, source_field, target_field, target_schema, evidence_id "
        "FROM v_field_mapping WHERE product = :product AND platform <> :platform "
        "ORDER BY target_schema = 'custom', platform, source_field",
        **p,
    )
    errors = list(
        {
            e.integration_id: e for e in endpoints if e.error_handling_evidence_id is not None
        }.values()
    )
    permissions = _rows(
        c,
        "SELECT DISTINCT platform, integration, scope_or_role, evidence_id FROM v_permission "
        "WHERE product = :product AND platform <> :platform ORDER BY platform, scope_or_role",
        **p,
    )
    licences = _rows(
        c,
        "SELECT name, use_case_type, access, evidence_id FROM v_licence "
        "WHERE product = :product AND kind = 'requirement' AND basis <> 'unknown'",
        **p,
    )
    priorities = _rows(
        c,
        "SELECT use_case_type, action, tier FROM v_priority WHERE product = :product",
        **p,
    )
    categories = list(
        c.execute(
            text(
                "SELECT DISTINCT category FROM v_coverage WHERE product = :product "
                "AND category IS NOT NULL ORDER BY category"
            ),
            p,
        ).scalars()
    )
    return {
        "integrations": integrations,
        "use_cases": use_cases,
        "usual": usual,
        "endpoints": endpoints,
        "links": links,
        "mappings": mappings,
        "errors": errors,
        "permissions": permissions,
        "licences": licences,
        "priorities": priorities,
        "categories": categories,
    }


def _use_case_rows(
    data: dict[str, Any], platform: str, endpoint_rows: dict[int, EndpointRow], cite: _Cites
) -> dict[str, list[UseCaseRow]]:
    here = {(u.type, _key(u)) for u in data["use_cases"] if u.platform == platform}
    linked: dict[int, list[int]] = defaultdict(list)
    for use_case_id, endpoint_id in data["links"]:
        linked[use_case_id].append(endpoint_id)
    licences = {(lr.use_case_type, lr.name): lr for lr in data["licences"]}
    priorities = {(pr.use_case_type, pr.action or None): pr.tier for pr in data["priorities"]}

    groups: dict[tuple[str, str], list[Any]] = {}
    for u in data["use_cases"]:
        if u.platform != platform:
            groups.setdefault((u.type, _key(u)), []).append(u)

    sections: dict[str, list[UseCaseRow]] = {}
    for (kind, key), found in groups.items():
        first = found[0]
        refs = list(
            {
                (u.platform, u.integration): PlatformRef(
                    platform=u.platform, integration=u.integration, cite=cite(u.evidence_id)
                )
                for u in found
            }.values()
        )
        ends = [
            endpoint_rows[e]
            for u in found
            for e in linked.get(u.use_case_id, [])
            if e in endpoint_rows
        ]
        licence = licences.get((kind, first.action)) or licences.get((kind, kind))
        sections.setdefault(kind, []).append(
            UseCaseRow(
                use_case=_label(first),
                type=kind,
                action=first.action,
                category=first.category,
                on_target=(kind, key) in here,
                usual=kind in data["usual"],
                platforms=refs,
                endpoints=list({id(e): e for e in ends}.values())[:6],
                licence=licence.access if licence else None,
                licence_cite=cite(licence.evidence_id) if licence else None,
                priority=priorities.get((kind, first.action)) or priorities.get((kind, None)),
            )
        )
    for rows in sections.values():
        rows.sort(key=lambda r: (r.on_target, -len(r.platforms), r.use_case.lower()))
    return dict(sorted(sections.items(), key=lambda s: -len(s[1])))


def _facts(brief: dict[str, Any], evidence: dict[int, int]) -> list[str]:
    """One line per fact the summary may use, each with its evidence marker."""
    back = {n: e for e, n in evidence.items()}

    def marker(n: int | None) -> str:
        return f" [E{back[n]}]" if n is not None and n in back else ""

    lines = []
    for ref in brief["on_target"]:
        lines.append(f"Already on {ref.platform}: {ref.integration}{marker(ref.cite)}")
    for kind, rows in brief["sections"].items():
        for r in rows:
            where = "; ".join(
                f"{x.platform} ({x.integration}){marker(x.cite)}" for x in r.platforms
            )
            state = "already on target" if r.on_target else "not on target"
            lines.append(f"Use case {kind}: {r.use_case} ({state}) on {where}")
    for e in brief["endpoints"][:15]:
        lines.append(f"Endpoint on {e.platform}: {e.method or ''} {e.path}{marker(e.cite)}")
    for m in brief["mappings"][:10]:
        lines.append(
            f"Mapping on {m.platform}: {m.source_field} -> {m.target_field} "
            f"({m.target_schema}){marker(m.cite)}"
        )
    for h in brief["error_handling"]:
        lines.append(
            f"Error handling on {h.platform}: retry={h.has_retry}, backoff={h.backoff}, "
            f"handles_429={h.handles_429}{marker(h.cite)}"
        )
    return lines[:MAX_PROMPT_LINES]


def _supported(summary: str, allowed: set[str]) -> str:
    """Keep the sentences that cite at least one supplied evidence id; drop other markers."""
    kept = []
    for sentence in SENTENCE.split(summary.strip()):
        markers = MARKER.findall(sentence)
        cleaned = MARKER.sub(lambda m: m[0] if m[1] in allowed else "", sentence)
        if any(m in allowed for m in markers):
            kept.append(re.sub(r"\s+([.,;])", r"\1", cleaned).strip())
    return " ".join(kept)


def _rules_summary(brief: dict[str, Any], evidence: dict[int, int]) -> str:
    back = {n: e for e, n in evidence.items()}

    def marker(n: int | None) -> str:
        return f" [E{back[n]}]" if n is not None and n in back else ""

    product, target = brief["product"], brief["platform"]
    rows = [r for rs in brief["sections"].values() for r in rs]
    if not rows:
        return ""
    others = brief["other_platforms"]
    first = {p.platform: p for r in rows for p in reversed(r.platforms)}
    named = ", ".join(f"{p}{marker(first[p].cite) if p in first else ''}" for p in others)
    todo = [r for r in rows if not r.on_target]
    parts = [
        f"{product} has {len(rows)} use case{'s' if len(rows) != 1 else ''} on {named}, "
        f"in {len(brief['sections'])} use-case type{'s' if len(brief['sections']) != 1 else ''}."
    ]
    if todo:
        top = max(todo, key=lambda r: len(r.platforms))
        leads = sum(len(r.platforms) == len(top.platforms) for r in todo) == 1
        which = "the one on most platforms is" if leads else "such as"
        parts.append(
            f"{len(todo)} of them are not on {target} yet, {which} "
            f"{top.use_case}{marker(top.platforms[0].cite)}."
        )
    else:
        parts.append(f"{target} already has every one of them.")
    if brief["endpoints"]:
        e = brief["endpoints"][0]
        parts.append(
            f"The other platforms call {len(brief['endpoints'])} API endpoint"
            f"{'s' if len(brief['endpoints']) != 1 else ''}, such as {e.method or ''} "
            f"{e.path}{marker(e.cite)}.".replace("  ", " ")
        )
    return " ".join(parts)


def _number(summary: str, cite: _Cites) -> str:
    return MARKER.sub(lambda m: f"[{cite(int(m[1][1:]))}]" if m[1][0] == "E" else "", summary)


def build_brief(product: str, target_platform: str) -> Brief:
    """The brief for building `product` on `target_platform`.

    Raises NothingFound for an unknown product and ToolError for an unknown platform.
    """
    cfg = get_config()
    role = get_settings().agent_role
    with agent_engine().connect() as c:
        names = Names(c, cfg)
        name, _ = names.need_product(product)
        platform = names.need_platform(target_platform)

    with trace.run("brief", {"product": name, "platform": platform, "role": role}) as run:
        with agent_engine().connect() as c:
            data = _gather(c, name, platform)
        # Summary citations come first; until then every row gets a provisional number.
        draft = _Cites()
        brief = _assemble(data, name, platform, draft)
        facts = _facts(brief, draft.order)
        allowed = {f"E{e}" for e in draft.order}

        summary, by, note = "", "rules", None
        if facts:
            messages = [
                {"role": "system", "content": prompts.BRIEF_SYSTEM},
                {
                    "role": "user",
                    "content": prompts.BRIEF_USER.format(
                        product=name, platform=platform, facts="\n".join(facts)
                    ),
                },
            ]
            try:
                reply = gateway.complete(role, messages).text or ""
                summary = _supported(reply, allowed)
                if summary:
                    by = "model"
                else:
                    note = "The model's summary cited nothing it was given, so it was replaced."
            except (LLMUnavailable, LLMOutputError) as e:
                log.warning("brief summary not written by the model: %s", e)
                note = f"The model could not write the summary: {e}"
        if not summary:
            summary = _rules_summary(brief, draft.order)

        cite = _Cites()
        summary = _number(summary, cite)
        final = _assemble(data, name, platform, cite)
        with agent_engine().connect() as c:
            citations = _citations(c, cite.order, cfg)
        run.counts = {
            "use_cases": sum(len(r) for r in final["sections"].values()),
            "citations": len(citations),
        }
        final["stats"]["sources"] = len(citations)
        return Brief(
            **final,
            summary=summary,
            summary_by=by,  # type: ignore[arg-type]
            summary_note=note,
            citations=citations,
            run_id=run.id,
            usage=run.usage(),
        )


def _assemble(data: dict[str, Any], product: str, platform: str, cite: _Cites) -> dict[str, Any]:
    on_target = [
        PlatformRef(platform=i.platform, integration=i.name, cite=cite(i.evidence_id))
        for i in data["integrations"]
        if i.platform == platform
    ]
    others = list(dict.fromkeys(i.platform for i in data["integrations"] if i.platform != platform))
    endpoint_rows = {
        e.endpoint_id: EndpointRow(
            platform=e.platform,
            integration=e.integration,
            method=e.method,
            path=e.path_template,
            auth=e.auth,
            cite=cite(e.evidence_id),
        )
        for e in data["endpoints"]
    }
    sections = _use_case_rows(data, platform, endpoint_rows, cite)
    endpoints = list(endpoint_rows.values())
    mappings = [
        MappingRow(
            platform=m.platform,
            integration=m.integration,
            source_field=m.source_field,
            target_field=m.target_field,
            target_schema=m.target_schema,
            cite=cite(m.evidence_id),
        )
        for m in data["mappings"][:MAX_ROWS]
    ]
    errors = [
        ErrorHandlingRow(
            platform=h.platform,
            integration=h.integration,
            has_retry=h.has_retry,
            backoff=h.backoff,
            handles_429=h.handles_429,
            cite=cite(h.error_handling_evidence_id),
        )
        for h in data["errors"]
    ]
    permissions = [
        PermissionRow(
            platform=x.platform,
            integration=x.integration,
            scope_or_role=x.scope_or_role,
            cite=cite(x.evidence_id),
        )
        for x in data["permissions"][:MAX_ROWS]
    ]
    rows = [r for rs in sections.values() for r in rs]
    return {
        "product": product,
        "platform": platform,
        "exists": bool(on_target),
        "on_target": on_target,
        "other_platforms": others,
        "categories": data["categories"],
        "sections": sections,
        "endpoints": endpoints[:MAX_ROWS],
        "mappings": mappings,
        "error_handling": errors,
        "permissions": permissions,
        "truncated": {
            k: n - MAX_ROWS
            for k, n in (
                ("endpoints", len(endpoints)),
                ("mappings", len(data["mappings"])),
                ("permissions", len(data["permissions"])),
            )
            if n > MAX_ROWS
        },
        "stats": {
            "other_platforms": len(others),
            "use_cases": len(rows),
            "to_build": sum(not r.on_target for r in rows),
            "sources": 0,
        },
    }


def _citations(c: Connection, order: dict[int, int], cfg: Any) -> list[Citation]:
    platforms = {p.id: p.platform for p in cfg.profiles.values()}
    rows = {
        r.id: r
        for r in c.execute(
            text("SELECT * FROM evidence WHERE id = ANY(:ids)"), {"ids": list(order)}
        )
    }
    out = []
    for evidence_id, n in order.items():
        if e := rows.get(evidence_id):
            out.append(
                Citation(
                    id=n,
                    evidence_id=e.id,
                    title="/".join(e.path.split("/")[-2:]),
                    platform=platforms.get(e.source_id),
                    path=e.path,
                    url=e.url or local_link(e.source_id, e.path, e.line_start, e.line_end),
                    line_start=e.line_start,
                    line_end=e.line_end,
                    quote=e.quote,
                )
            )
    return out
