"""Compares the index with the labelled integrations, field by field."""

import re
from collections import defaultdict
from collections.abc import Callable, Hashable, Sequence
from pathlib import Path

from pydantic import BaseModel
from sqlalchemy import Connection, text

from atlas.eval.gold import GoldIntegration, GoldMapping, GoldNames
from atlas.ingest.fetch.base import stored_file
from atlas.ingest.normalise.endpoints import normalise_endpoint
from atlas.ingest.readers.base import json_escaped, squash


class Score(BaseModel):
    """`right` of the `found` items are in the labels; `matched` of the `expected` were found."""

    right: int = 0
    found: int = 0
    matched: int = 0
    expected: int = 0

    @property
    def precision(self) -> float | None:
        return self.right / self.found if self.found else None

    @property
    def recall(self) -> float | None:
        return self.matched / self.expected if self.expected else None

    def __add__(self, other: "Score") -> "Score":
        return Score(**{k: getattr(self, k) + getattr(other, k) for k in Score.model_fields})


class Miss(BaseModel):
    integration: str
    field: str
    kind: str  # "missed", "wrong" or "not indexed"
    item: str
    at: str = ""


class ExtractionResult(BaseModel):
    scores: dict[str, Score] = {}
    by_platform: dict[str, Score] = {}
    misses: list[Miss] = []
    integrations: int = 0
    checked: int = 0  # labels a second person has confirmed


def key(text_: str) -> str:
    return re.sub(r"[\W_]+", "", text_).lower()


def match[G, F](
    gold: Sequence[G], optional: Sequence[G], found: Sequence[F], same: Callable[[G, F], bool]
) -> tuple[Score, list[tuple[G, F]], list[G], list[F]]:
    """One-to-one matches, then what was missed and what was wrong. Optional items never count."""
    left, pairs, missed = list(found), [], []
    for g in gold:
        hit = next((f for f in left if same(g, f)), None)
        if hit is None:
            missed.append(g)
        else:
            left.remove(hit)
            pairs.append((g, hit))
    wrong = [f for f in left if not any(same(o, f) for o in optional)]
    n = len(pairs)
    score = Score(right=n, found=n + len(wrong), matched=n, expected=len(gold))
    return score, pairs, missed, wrong


def _same_path(gold: str, base: str, found: str) -> bool:
    full = normalise_endpoint(None, gold)[2].lower()
    short = normalise_endpoint(None, gold.removeprefix(base))[2].lower()
    return found.lower() in (full, short)


def _mappings(g: GoldIntegration, rows: Sequence) -> tuple[Score, list[GoldMapping], list]:
    """A target filled from several fields is found once, whichever of them were stored."""

    def same(m: GoldMapping, source: str, target: str) -> bool:
        return target.lower() == m.target.lower() and source.lower() in {
            s.lower() for s in m.source
        }

    found = {(r.source_field, r.target_field) for r in rows if r.source_field != r.target_field}
    wrong, right, hit = [], 0, set()
    for source, target in sorted(found):
        hits = [i for i, m in enumerate(g.mappings) if same(m, source, target)]
        if hits:
            right += 1
            hit.update(hits)
        elif not any(same(m, source, target) for m in g.optional_mappings):
            wrong.append((source, target))
    score = Score(right=right, found=right + len(wrong), matched=len(hit), expected=len(g.mappings))
    return score, [m for i, m in enumerate(g.mappings) if i not in hit], wrong


def compare(c: Connection, gold: list[GoldIntegration]) -> ExtractionResult:
    out = ExtractionResult(integrations=len(gold), checked=sum(g.status == "checked" for g in gold))
    scores: dict[str, Score] = defaultdict(Score)
    platforms: dict[str, Score] = defaultdict(Score)
    for g in gold:
        name = f"{g.source_id}:{g.unit_key}"
        unit = c.execute(
            text(
                "SELECT i.id, i.version, s.platform FROM integration i "
                "JOIN source s ON s.id = i.source_id WHERE i.source_id = :s AND i.unit_key = :u"
            ),
            {"s": g.source_id, "u": g.unit_key},
        ).one_or_none()
        if unit is None:
            out.misses.append(
                Miss(integration=name, field="integration", kind="not indexed", item=name)
            )
            continue

        def rows(sql: str, **values: object) -> Sequence:
            return c.execute(text(sql), {"i": unit.id, **values}).all()  # noqa: B023

        def add(field: str, score: Score, missed: list, wrong: list) -> None:
            scores[field] += score
            platforms[unit.platform] += score  # noqa: B023
            for kind, items in (("missed", missed), ("wrong", wrong)):
                for item, at in items:
                    out.misses.append(
                        Miss(integration=name, field=field, kind=kind, item=item, at=at)  # noqa: B023
                    )

        # --- version
        ok = unit.version == g.version.value
        add(
            "version",
            Score(right=ok, found=unit.version is not None, matched=ok, expected=1),
            [] if ok else [(g.version.value, g.version.at)],
            [] if ok or unit.version is None else [(unit.version, "")],
        )
        # --- use cases, then the type and action of those that were found
        found = rows("SELECT raw_name, name, type, action FROM use_case WHERE integration_id = :i")
        score, pairs, missed, wrong = match(
            g.use_cases,
            g.optional_use_cases,
            found,
            lambda u, r: bool(
                {key(u.raw_name), *map(key, u.aliases)} & {key(r.raw_name), key(r.name or "")}
            ),
        )
        add("use case", score, [(u.raw_name, u.at) for u in missed], [(r[0], "") for r in wrong])
        for field in ("type", "action"):
            bad = [(u, r) for u, r in pairs if getattr(r, field) not in getattr(u, field)]
            n = len(pairs)
            add(
                f"use-case {field}",
                Score(right=n - len(bad), found=n, matched=n - len(bad), expected=n),
                [],
                [
                    (f"{u.raw_name}: {getattr(r, field)}, not {getattr(u, field)}", u.at)
                    for u, r in bad
                ],
            )
        # --- endpoints; a row with its own method is matched before one without
        found = rows(
            "SELECT method, path_template FROM api_endpoint WHERE integration_id = :i "
            "ORDER BY method NULLS LAST, path_template"
        )
        score, pairs, missed, wrong = match(
            g.endpoints,
            g.optional_endpoints,
            found,
            lambda e, r: (
                r.method in (None, e.method) and _same_path(e.path, e.base, r.path_template)
            ),
        )
        add(
            "endpoint",
            score,
            [(f"{e.method} {e.path}", e.at) for e in missed],
            [(f"{r.method or '?'} {r.path_template}", "") for r in wrong],
        )
        # --- field mappings, only of the files that were labelled completely
        files = [f"{g.unit_key}/{p}" for p in g.mapping_files]
        found = rows(
            "SELECT m.source_field, m.target_field FROM field_mapping m "
            "JOIN evidence e ON e.id = m.evidence_id "
            "WHERE m.integration_id = :i AND e.path = ANY(:files)",
            files=files,
        )
        score, missed, wrong = _mappings(g, found)
        add(
            "field mapping",
            score,
            [(f"{' or '.join(m.source)} -> {m.target}", m.at) for m in missed],
            [(f"{s} -> {t}", "") for s, t in wrong],
        )
        # --- error handling: only what the files settle
        stored = c.execute(
            text("SELECT has_retry, handles_429 FROM error_handling WHERE integration_id = :i"),
            {"i": unit.id},
        ).one_or_none()
        for field in ("has_retry", "handles_429"):
            want = getattr(g.error_handling, field)
            got = getattr(stored, field) if stored else None
            if want is None:
                continue
            ok = got == want
            add(
                "error handling",
                Score(right=ok, found=got is not None, matched=ok, expected=1),
                [] if ok else [(f"{field}: {want}", g.error_handling.at)],
                [] if ok or got is None else [(f"{field}: {got}", "")],
            )
        # --- permissions
        found = rows(
            "SELECT DISTINCT scope_or_role FROM permission WHERE integration_id = :i "
            "ORDER BY scope_or_role"
        )
        score, _, missed, wrong = match(
            g.permissions,
            g.optional_permissions,
            found,
            lambda p, r: key(r[0]) in {key(p.scope_or_role), *map(key, p.aliases)},
        )
        add(
            "permission",
            score,
            [(p.scope_or_role, p.at) for p in missed],
            [(r[0], "") for r in wrong],
        )
    out.scores, out.by_platform = dict(scores), dict(platforms)
    return out


# --- product grouping -----------------------------------------------------------------------


class GroupingResult(BaseModel):
    names: int = 0
    exact: int = 0  # grouped with exactly the same integrations as in the labels
    unsure: int = 0
    not_indexed: int = 0
    products: int = 0
    expected_products: int = 0
    wrong: list[str] = []


def grouping(c: Connection, gold: GoldNames) -> GroupingResult:
    stored: dict[tuple[str, str], str] = {
        (r.source_id, r.unit_key): r.product
        for r in c.execute(
            text(
                "SELECT i.source_id, i.unit_key, string_agg(p.canonical_name, ' + ' "
                "ORDER BY p.canonical_name) "
                "AS product FROM integration i JOIN integration_product ip "
                "ON ip.integration_id = i.id JOIN product p ON p.id = ip.product_id GROUP BY 1, 2"
            )
        )
    }
    out = GroupingResult(unsure=sum(n.unsure is not None for n in gold.names))
    sure = [n for n in gold.names if n.unsure is None]
    out.not_indexed = sum((n.source_id, n.unit_key) not in stored for n in sure)
    sure = [n for n in sure if (n.source_id, n.unit_key) in stored]

    def groups(label: Callable) -> dict[Hashable, frozenset]:
        found = defaultdict(set)
        for n in sure:
            found[label(n)].add((n.source_id, n.unit_key))
        return {k: frozenset(v) for k, v in found.items()}

    want = groups(lambda n: n.product)
    got = groups(lambda n: stored[n.source_id, n.unit_key])
    out.names, out.products, out.expected_products = len(sure), len(got), len(want)
    for n in sure:
        product = stored[n.source_id, n.unit_key]
        if got[product] == want[n.product]:
            out.exact += 1
        else:
            out.wrong.append(f"{n.source_id}:{n.unit_key}: '{product}', labelled '{n.product}'")
    return out


# --- stored evidence ------------------------------------------------------------------------


class EvidenceResult(BaseModel):
    checked: int = 0
    valid: int = 0
    no_file: int = 0
    bad: list[int] = []


def quote_at(lines: list[str], start: int, end: int, quote: str) -> bool:
    """Whether the cited lines, and no others, contain the quote."""
    shown = squash(" ".join(lines[start - 1 : end]))
    return squash(quote) in shown or squash(json_escaped(quote)) in shown


def evidence_validity(c: Connection, data_dir: Path) -> EvidenceResult:
    """Read every stored piece of evidence again in the saved file it cites."""
    out = EvidenceResult()
    last: tuple[str, str] | None = None
    lines: list[str] | None = None
    for r in c.execute(
        text(
            "SELECT id, source_id, path, line_start, line_end, quote FROM evidence "
            "ORDER BY source_id, path"
        )
    ):
        if (r.source_id, r.path) != last:
            last = (r.source_id, r.path)
            path = stored_file(r.source_id, r.path, data_dir)
            lines = (
                path.read_text(encoding="utf-8-sig", errors="replace").splitlines()
                if path
                else None
            )
        if lines is None:
            out.no_file += 1
            continue
        out.checked += 1
        if quote_at(lines, r.line_start, r.line_end, r.quote):
            out.valid += 1
        else:
            out.bad.append(r.id)
    return out
