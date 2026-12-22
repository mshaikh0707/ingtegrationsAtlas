"""Licence editions, features and what each use case needs, from vendor pages (§6.9).

For every focus product with pages in licensing_sources.yaml, one `licence` model call reads
the saved snapshots. Every tier, feature and requirement it returns must quote the page it
comes from, or it is dropped. Then each use case whose permissions are all licensed features
gets the cheapest tier that covers them (`scope_match`), and every use case nothing was found
for gets an `unknown` requirement without evidence.
"""

import hashlib
import json
import logging
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Literal
from urllib.parse import quote as url_quote

from pydantic import BaseModel, Field
from sqlalchemy import Connection, text

from atlas.config.loader import Config
from atlas.config.models import DocUrl, SourceProfile
from atlas.ingest.fetch.base import files_dir
from atlas.ingest.fetch.http_docs import snapshot_name
from atlas.ingest.prompts import ExEv
from atlas.ingest.readers import read
from atlas.ingest.readers.base import ReadResult, squash
from atlas.ingest.readers.locate import quote_ok
from atlas.llm.gateway import LLMOutputError, LLMUnavailable, complete

log = logging.getLogger(__name__)

PROMPT_VERSION = "licence-v1"
MIN_QUOTE_CHARS = 8
DEFAULT_BUDGET = 30_000  # characters of page text per product
PAD = 3  # lines kept around a line about licences when a page is cut
SIGNAL = re.compile(
    r"licen[cs]|edition|plan\b|plans\b|tier|subscription|premium|enterprise|trial|add-on|"
    r"requires?|included|available|scope|permission|api|audit|log",
    re.I,
)
TierKind = Literal["free_trial", "nfr", "base", "licensed", "add_on", "enterprise_only"]
YesNo = Literal["yes", "no", "unknown"]


class LicTier(BaseModel):
    tier_name: str
    kind: TierKind
    rank: int = 0  # cheapest 0
    ev: ExEv


class LicFeature(BaseModel):
    feature: str
    free_trial: YesNo = "unknown"
    nfr: YesNo = "unknown"
    licensed: YesNo = "unknown"
    min_tier: str | None = None
    ev: ExEv


class LicRequirement(BaseModel):
    use_case_type: str
    action: str | None = None
    tier_name: str | None = None
    access: str = "unknown"  # a key of priority.yaml licence_access
    notes: str | None = Field(None, max_length=300)
    ev: ExEv


class LicenceOutput(BaseModel):
    tiers: list[LicTier] = []
    features: list[LicFeature] = []
    requirements: list[LicRequirement] = []


@dataclass
class Page:
    doc: DocUrl
    name: str  # the snapshot's file name, which the model cites
    read: ReadResult
    body_from: int  # first line after the snapshot header, 1-based
    fetched: str  # date the page was saved


def _page(root: Path, doc: DocUrl) -> Page | None:
    path = root / snapshot_name(doc.url)
    if not path.is_file():
        return None
    rr = read(path)
    head = next((i for i, line in enumerate(rr.lines) if line == "---"), -1)
    fetched = next(
        (
            line.split(":", 1)[1].strip()[:10]
            for line in rr.lines[:head]
            if line.startswith("FETCHED:")
        ),
        "",
    )
    return Page(doc=doc, name=path.name, read=rr, body_from=head + 2, fetched=fetched)


def _numbered(page: Page, budget: int) -> str:
    """The page's lines with their numbers; when too long, the lines about licences and
    those around them."""
    lines = page.read.lines
    keep = range(page.body_from, len(lines) + 1)
    if sum(len(lines[n - 1]) + 8 for n in keep) > budget:
        near: set[int] = set()
        for n in keep:
            if SIGNAL.search(lines[n - 1]):
                near.update(range(max(page.body_from, n - PAD), min(len(lines), n + PAD) + 1))
        keep = sorted(near)
    out, used, last = [], 0, None
    for n in keep:
        line = f"{n}: {lines[n - 1][:400]}"
        if used + len(line) > budget:
            break
        if last is not None and n != last + 1:
            out.append("...")
        out.append(line)
        used += len(line) + 1
        last = n
    return "\n".join(out)


SYSTEM = """You read a software vendor's own licence, pricing and API pages and report what they
say about editions, licensed features and what an integration's use cases need. Rules:
1. Use only the pages given. Never use what you know from elsewhere, and never guess.
2. Every item has `ev`: the page's file name as `path`, the line numbers shown, and a quote of
   1 to 3 lines copied character for character from those lines.
3. tiers: the editions, plans, licences or add-ons the vendor names. kind is one of free_trial,
   nfr, base, licensed, add_on, enterprise_only; rank orders them, the cheapest 0.
4. features: capabilities, API scopes or log types whose availability the pages state.
   free_trial, nfr and licensed are yes, no or unknown; min_tier is the cheapest tier
   that includes it, by its tier_name, when the page says.
5. requirements: only for the use cases listed, with their use_case_type and action exactly as
   listed (action null for the whole type), when a page states what plan, licence or add-on
   that data or action needs. access is one of {access}. tier_name is the tier it needs, if
   named. notes says in a few words what the page states.
6. Leave a list empty rather than guess. A pricing table that does not mention a use case
   says nothing about it.
Reply with ONE JSON object: {{"tiers": [...], "features": [...], "requirements": [...]}}."""


def _shares(pages: list[Page], budget: int) -> list[int]:
    """Split the budget so a short page takes what it needs and leaves the rest to longer ones."""
    need = [sum(len(x) + 8 for x in p.read.lines[p.body_from - 1 :]) for p in pages]
    out = [0] * len(pages)
    left, open_ = budget, sorted(range(len(pages)), key=need.__getitem__)
    while open_:
        i = open_.pop(0)
        out[i] = min(need[i], left // (len(open_) + 1))
        left -= out[i]
    return out


def _user(
    product: str, pages: list[Page], groups: list[tuple], perms: list[str], budget: int
) -> str:
    listed = "\n".join(
        f"- use_case_type: {t}; action: {a or 'null'}; {n} use cases" for t, a, n in groups
    )
    shown = "\n\n".join(
        f"=== FILE {p.name}\nURL: {p.doc.url} ({p.doc.kind})\n{_numbered(p, b)}"
        for p, b in zip(pages, _shares(pages, budget), strict=True)
    )
    scopes = ", ".join(perms) or "none recorded"
    return (
        f"Product: {product}\n\nIts use cases in the index:\n{listed or '- none'}\n\n"
        f"API permissions its integrations ask for: {scopes}\n\nPages:\n\n{shown}"
    )


class _Check:
    def __init__(self, pages: list[Page], stats: Counter[str]) -> None:
        self.pages, self.stats = {p.name: p for p in pages}, stats

    def ev(self, ev: ExEv, *must_show: str) -> tuple[Page, int, int, str] | None:
        page = self.pages.get(ev.path.strip().split("/")[-1])
        found = None
        if page and len(squash(ev.quote)) >= MIN_QUOTE_CHARS:
            found = quote_ok(page.read.lines, ev.line_start, ev.line_end, ev.quote)
            if found and found[0] < page.body_from:
                found = None
            if found:
                shown = squash(" ".join(page.read.lines[max(0, found[0] - 3) : found[1] + 2]))
                shown = shown.lower()
                if any(v and squash(v).lower() not in shown for v in must_show):
                    found = None
        if not page or not found:
            self.stats["licence_dropped_unverified"] += 1
            return None
        a, b = found
        return page, a, b, page.read.quote(a, b, around=squash(ev.quote)[:60])


def _evidence(c: Connection, source_id: str, page: Page, a: int, b: int, quote: str) -> int:
    first = squash(quote.splitlines()[0] if quote else "")[:80].strip()
    url = f"{page.doc.url}#:~:text={url_quote(first)}" if first else page.doc.url
    return c.execute(
        text(
            "INSERT INTO evidence (source_id, path, line_start, line_end, commit_or_version, url, "
            "quote) VALUES (:s, :p, :a, :b, :v, :u, :q) RETURNING id"
        ),
        {"s": source_id, "p": page.name, "a": a, "b": b, "v": page.fetched, "u": url, "q": quote},
    ).scalar_one()


def _norm(scope: str) -> str:
    return re.sub(r"\s+", " ", scope.strip().lower())


GROUPS = """
SELECT u.type, u.action, count(*) AS n FROM use_case u
JOIN integration i ON i.id = u.integration_id AND i.status = 'ok'
JOIN integration_product ip ON ip.integration_id = i.id
WHERE ip.product_id = :pid AND u.type IS NOT NULL
GROUP BY u.type, u.action ORDER BY u.type, u.action NULLS FIRST
"""
PERMS = """
SELECT DISTINCT u.type, u.action, pe.scope_or_role FROM permission pe
JOIN integration i ON i.id = pe.integration_id AND i.status = 'ok'
JOIN integration_product ip ON ip.integration_id = i.id
LEFT JOIN use_case u ON u.id = pe.use_case_id
WHERE ip.product_id = :pid
"""


def _clear(c: Connection, pid: int) -> None:
    ids = [
        r[0]
        for r in c.execute(
            text(
                "SELECT evidence_id FROM licence_tier WHERE product_id = :p UNION "
                "SELECT evidence_id FROM licence_feature WHERE product_id = :p UNION "
                "SELECT evidence_id FROM licence_requirement WHERE product_id = :p"
            ),
            {"p": pid},
        )
        if r[0] is not None
    ]
    for table in ("licence_requirement", "licence_feature", "licence_tier"):
        c.execute(text(f"DELETE FROM {table} WHERE product_id = :p"), {"p": pid})
    if ids:
        c.execute(text("DELETE FROM evidence WHERE id = ANY(:ids)"), {"ids": ids})


def write(
    c: Connection,
    cfg: Config,
    source_id: str,
    pid: int,
    out: LicenceOutput,
    pages: list[Page],
    groups: list[tuple],
    perms: list[tuple],
) -> Counter[str]:
    """Replace the product's licence rows with the checked items, the scope matches and an
    `unknown` row for each use case left."""
    stats: Counter[str] = Counter()
    check = _Check(pages, stats)
    _clear(c, pid)

    tiers: dict[str, tuple[int, str, int]] = {}  # lower name -> (id, kind, rank)
    for t in out.tiers:
        if t.tier_name.lower() in tiers or not (found := check.ev(t.ev, t.tier_name)):
            continue
        tid = c.execute(
            text(
                "INSERT INTO licence_tier (product_id, tier_name, kind, rank, evidence_id) "
                "VALUES (:p, :n, :k, :r, :e) RETURNING id"
            ),
            {
                "p": pid,
                "n": t.tier_name,
                "k": t.kind,
                "r": t.rank,
                "e": _evidence(c, source_id, *found),
            },
        ).scalar_one()
        tiers[t.tier_name.lower()] = (tid, t.kind, t.rank)
        stats["licence_tiers"] += 1

    features: dict[str, tuple[int | None, int]] = {}  # normalised -> (tier id, evidence id)
    for f in out.features:
        key = _norm(f.feature)
        if key in features or not (found := check.ev(f.ev, f.feature)):
            continue
        tier = tiers.get((f.min_tier or "").lower())
        eid = _evidence(c, source_id, *found)
        c.execute(
            text(
                "INSERT INTO licence_feature (product_id, feature, free_trial, nfr, licensed, "
                "min_tier_id, evidence_id) VALUES (:p, :f, :t, :n, :l, :m, :e)"
            ),
            {
                "p": pid,
                "f": f.feature,
                "t": f.free_trial,
                "n": f.nfr,
                "l": f.licensed,
                "m": tier[0] if tier else None,
                "e": eid,
            },
        )
        features[key] = (tier[0] if tier else None, eid)
        stats["licence_features"] += 1

    known = {(t, a or None) for t, a, _ in groups}
    access_keys = set(cfg.priority.licence_access)
    rows: dict[tuple[str, str | None], dict] = {}
    for r in out.requirements:
        key = (r.use_case_type, r.action or None)
        if key not in known or key in rows or r.access not in access_keys:
            stats["licence_dropped_unlisted"] += 1
            continue
        if not (found := check.ev(r.ev)):
            continue
        tier = tiers.get((r.tier_name or "").lower())
        rows[key] = {
            "tier": tier[0] if tier else None,
            "access": r.access,
            "basis": "doc_statement",
            "notes": r.notes,
            "e": _evidence(c, source_id, *found),
        }

    # Scope match: every permission the use case asks for is a feature with a tier.
    by_tier = {tid: (kind, rank) for tid, kind, rank in tiers.values()}
    needs: dict[tuple[str, str | None], set[str]] = {}
    for kind, action, scope in perms:
        if kind:
            needs.setdefault((kind, action or None), set()).add(_norm(scope))
    for key, scopes in needs.items():
        hits = [features.get(s) for s in scopes]
        if key not in known or not hits or any(h is None or h[0] is None for h in hits):
            continue
        tid, eid = max(hits, key=lambda h: by_tier[h[0]][1])
        rows[key] = {
            "tier": tid,
            "access": by_tier[tid][0] if by_tier[tid][0] in access_keys else "unknown",
            "basis": "scope_match",
            "notes": f"permissions: {', '.join(sorted(scopes))}",
            "e": eid,
        }
        stats["licence_scope_match"] += 1

    for key in known:
        if key not in rows and (key[0], None) not in rows:
            rows[key] = {
                "tier": None,
                "access": "unknown",
                "basis": "unknown",
                "notes": None,
                "e": None,
            }
    for (kind, action), r in rows.items():
        c.execute(
            text(
                "INSERT INTO licence_requirement (product_id, use_case_type, action, tier_id, "
                "access, basis, notes, evidence_id) VALUES (:p, :t, :a, :tier, :access, :basis, "
                ":notes, :e)"
            ),
            {"p": pid, "t": kind, "a": action, **r},
        )
        stats[f"licence_{r['basis']}"] += 1
    return stats


def run(
    c: Connection, cfg: Config, profile: SourceProfile, data_dir: Path, role: str
) -> Counter[str]:
    """Read every product's saved pages and rewrite its licence rows. A product whose model
    has not answered keeps the rows it had."""
    stats: Counter[str] = Counter()
    root = files_dir(profile.id, data_dir)
    spec = cfg.models.roles[role]
    budget = spec.max_input_chars or DEFAULT_BUDGET
    access = ", ".join(cfg.priority.licence_access)
    for product, docs in cfg.licensing.items():
        pid = c.execute(
            text("SELECT id FROM product WHERE canonical_name = :n"), {"n": product}
        ).scalar()
        pages = [p for d in docs if (p := _page(root, d))]
        if pid is None or not pages:
            stats["licence_no_pages" if pid else "licence_no_product"] += 1
            continue
        groups = [tuple(r) for r in c.execute(text(GROUPS), {"pid": pid})]
        perms = [tuple(r) for r in c.execute(text(PERMS), {"pid": pid})]
        scopes = sorted({s for _, _, s in perms})
        messages = [
            {"role": "system", "content": SYSTEM.format(access=access)},
            {"role": "user", "content": _user(product, pages, groups, scopes, budget)},
        ]
        key = hashlib.sha256(
            "\0".join([spec.model, PROMPT_VERSION, *(m["content"] for m in messages)]).encode()
        ).hexdigest()
        try:
            result = complete(role, messages, json_schema=LicenceOutput, cache_key=key)
        except LLMUnavailable as e:
            log.info("%s: licence pages not read: %s", product, e)
            stats["licence_waiting"] += 1
            continue
        except LLMOutputError as e:
            log.warning("%s: no usable licence answer: %s", product, e)
            stats["licence_failed"] += 1
            continue
        out = LicenceOutput.model_validate(result.data or {})
        stats.update(write(c, cfg, profile.id, pid, out, pages, groups, perms))
        stats["licence_products"] += 1
    log.info("licensing: %s", json.dumps(stats))
    return stats


NOTES = """
SELECT DISTINCT ip.product_id, u.type, u.action, n.id, n.access, n.tier, n.statement,
       n.evidence_id
FROM licence_note n JOIN integration i ON i.id = n.integration_id AND i.status = 'ok'
JOIN integration_product ip ON ip.integration_id = i.id
JOIN use_case u ON u.integration_id = i.id AND (n.use_case_id IS NULL OR u.id = n.use_case_id)
WHERE u.type IS NOT NULL
"""


def from_connector_docs(c: Connection, cfg: Config) -> Counter[str]:
    """Requirements from the licence statements in integrations' own docs, for every product.

    A statement in a use case's own file is about that use case; one elsewhere is about all
    the integration's use cases. Per (product, type, action) the access most statements give
    wins, the harder one on a tie. The vendor's own pages (doc_statement) and scope matches
    come first: a connector_doc row replaces only an `unknown` one.
    """
    stats: Counter[str] = Counter()
    value = cfg.priority.licence_access
    found: dict[tuple, list] = {}
    for r in c.execute(text(NOTES)):
        found.setdefault((r.product_id, r.type, r.action), []).append(r)
    c.execute(text("DELETE FROM licence_requirement WHERE basis = 'connector_doc'"))
    strong = {
        (r.product_id, r.use_case_type, r.action)
        for r in c.execute(
            text(
                "SELECT product_id, use_case_type, action FROM licence_requirement "
                "WHERE basis IN ('doc_statement', 'scope_match')"
            )
        )
    }
    tiers = {
        (r.product_id, r.tier_name.lower()): r.id
        for r in c.execute(text("SELECT id, product_id, tier_name FROM licence_tier"))
    }
    rows = []
    for (pid, kind, action), notes in found.items():
        if (pid, kind, action) in strong or (pid, kind, None) in strong:
            continue
        votes = Counter(n.access for n in notes if n.access in value)
        if not votes:
            continue
        access = min(votes, key=lambda a: (-votes[a], value[a]))
        note = next(n for n in notes if n.access == access)
        rows.append(
            {
                "p": pid,
                "t": kind,
                "a": action,
                "tier": tiers.get((pid, (note.tier or "").lower())),
                "access": access,
                "notes": note.statement[:300],
                "e": note.evidence_id,
            }
        )
    for r in rows:
        c.execute(
            text(
                "DELETE FROM licence_requirement WHERE product_id = :p AND use_case_type = :t "
                "AND action IS NOT DISTINCT FROM :a AND basis = 'unknown'"
            ),
            r,
        )
    if rows:
        c.execute(
            text(
                "INSERT INTO licence_requirement (product_id, use_case_type, action, tier_id, "
                "access, basis, notes, evidence_id) VALUES (:p, :t, :a, :tier, :access, "
                "'connector_doc', :notes, :e)"
            ),
            rows,
        )
    stats["licence_connector_doc"] = len(rows)
    return stats
