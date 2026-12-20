"""Resolve the many names of a product to one canonical row (plan.md section 6.5)."""

import re
from typing import Literal

from pydantic import BaseModel
from rapidfuzz import fuzz, process
from sqlalchemy import Connection, text

from atlas.config.models import ProductsConfig

PROVISIONAL = 0.5  # confidence of a new product that may turn out to be a known one


def squeeze(raw: str) -> str:
    return re.sub(r"[^a-z0-9.]+", " ", raw.lower()).strip(" .")


def norm_name(raw: str, strip_words: list[str]) -> str:
    """Lower case, without packaging words or version numbers."""
    plain = squeeze(raw)
    for phrase in sorted(strip_words, key=len, reverse=True):
        plain = re.sub(rf"(?<!\S){re.escape(squeeze(phrase))}(?!\S)", " ", plain)
    kept = [w for w in plain.split() if not re.fullmatch(r"v\d+|\d+(\.\d+)+", w)]
    return " ".join(kept) or squeeze(raw)


def joined(name: str) -> str:
    """Without spaces and dots, so "Acme Guard" equals "AcmeGuard"."""
    return re.sub(r"[ .]", "", name)


class ProductMatch(BaseModel):
    product_id: int
    canonical: str
    method: Literal["config", "exact", "fuzzy", "llm", "new", "pending"]
    score: float


def seed(c: Connection, config: ProductsConfig) -> None:
    """Make products.yaml the truth for focus products and their aliases."""
    c.execute(text("UPDATE product SET is_focus = false WHERE is_focus"))
    c.execute(text("DELETE FROM product_alias WHERE method = 'config'"))
    for p in config.focus:
        pid = c.execute(
            text(
                "INSERT INTO product (canonical_name, vendor, is_focus) VALUES (:n, :v, true) "
                "ON CONFLICT (canonical_name) DO UPDATE SET vendor = :v, is_focus = true "
                "RETURNING id"
            ),
            {"n": p.name, "v": p.vendor},
        ).scalar_one()
        for alias in dict.fromkeys(squeeze(a) for a in (p.name, *p.aliases)):
            c.execute(
                text(
                    "INSERT INTO product_alias (alias_norm, product_id, method, confidence) "
                    "VALUES (:a, :p, 'config', 1) ON CONFLICT (alias_norm) DO UPDATE "
                    "SET product_id = :p, method = 'config', confidence = 1"
                ),
                {"a": alias, "p": pid},
            )


class Products:
    """The alias table, held in memory for one run. Set `conn` before resolving."""

    def __init__(self, conn: Connection, config: ProductsConfig) -> None:
        self.conn = conn
        self.config = config
        rows = conn.execute(
            text(
                "SELECT a.alias_norm, a.product_id, p.canonical_name, a.method "
                "FROM product_alias a JOIN product p ON p.id = a.product_id"
            )
        )
        self.aliases = {r.alias_norm: (r.product_id, r.canonical_name, r.method) for r in rows}
        self.by_joined = {joined(a): a for a in self.aliases}

    def lookup(self, raw: str) -> ProductMatch | None:
        # The full name comes first: stripping a platform word could leave only "one".
        for key in (squeeze(raw), norm_name(raw, self.config.strip_words)):
            if hit := self.aliases.get(key):
                method = "config" if hit[2] == "config" else "exact"
                return ProductMatch(product_id=hit[0], canonical=hit[1], method=method, score=100)
        return None

    def candidates(self, raw: str, limit: int = 3) -> list[tuple[str, float]]:
        """Known products this name might be, best first, as (canonical name, score)."""
        key = norm_name(raw, self.config.strip_words)
        ask, merge = self.config.fuzzy.ask_llm_from, self.config.fuzzy.merge_at
        names = list(self.aliases)
        close = process.extract(
            key, names, scorer=fuzz.token_sort_ratio, score_cutoff=ask, limit=None
        )
        # One name containing the other says "related", not "the same".
        inside = process.extract(
            key, names, scorer=fuzz.token_set_ratio, score_cutoff=merge, limit=None
        )
        best: dict[str, float] = {}
        for alias, score in [(a, s) for a, s, _ in close] + [(a, ask) for a, _, _ in inside]:
            if alias != key:
                canonical = self.aliases[alias][1]
                best[canonical] = max(score, best.get(canonical, 0))
        return sorted(best.items(), key=lambda x: (-x[1], x[0]))[:limit]

    def _remember(self, key: str, pid: int, canonical: str, method: str, confidence: float) -> None:
        self.conn.execute(
            text(
                "INSERT INTO product_alias (alias_norm, product_id, method, confidence) "
                "VALUES (:a, :p, :m, :c)"
            ),
            {"a": key, "p": pid, "m": method, "c": confidence},
        )
        self.aliases[key] = (pid, canonical, method)
        self.by_joined.setdefault(joined(key), key)

    def _one(self, raw: str) -> ProductMatch:
        if hit := self.lookup(raw):
            return hit
        key = norm_name(raw, self.config.strip_words)
        # Merge without asking only when spacing is the sole difference. Closer looks at spelling
        # are unsafe: "containerd" is not "container", and "iOS" is not "IIS".
        if hit := self.by_joined.get(joined(key)):
            pid, canonical, _ = self.aliases[hit]
            score = fuzz.token_sort_ratio(key, hit)
            self._remember(key, pid, canonical, "fuzzy", score / 100)
            return ProductMatch(product_id=pid, canonical=canonical, method="fuzzy", score=score)

        maybe = self.candidates(raw, 1)
        canonical = " ".join(raw.split())
        pid = self.conn.execute(
            text(
                "INSERT INTO product (canonical_name) VALUES (:n) "
                "ON CONFLICT (canonical_name) DO UPDATE SET canonical_name = :n RETURNING id"
            ),
            {"n": canonical},
        ).scalar_one()
        self._remember(key, pid, canonical, "new", PROVISIONAL if maybe else 1.0)
        return ProductMatch(
            product_id=pid,
            canonical=canonical,
            method="pending" if maybe else "new",
            score=maybe[0][1] if maybe else 0,
        )

    def _parts(self, raw: str) -> list[str]:
        """Split "A and B" only when B is itself a product we have heard of."""
        if self.lookup(raw):
            return [raw]
        parts = [p.strip() for p in re.split(r"\s+and\s+|\s*&\s*|\s*,\s*", raw) if p.strip()]
        known = all(self.lookup(p) or self.candidates(p, 1) for p in parts[1:])
        return parts if len(parts) > 1 and known else [raw]

    def resolve(self, raw_names: list[str]) -> list[ProductMatch]:
        """Products of one integration; the first is the primary one."""
        out: dict[int, ProductMatch] = {}
        for raw in raw_names:
            for part in self._parts(raw):
                match = self._one(part)
                out.setdefault(match.product_id, match)
        return list(out.values())


def relink(c: Connection, config: ProductsConfig) -> int:
    """Rebuild every integration's product links from its stored name hints.

    Starting over each run means a correction in products.yaml reaches integrations whose files
    did not change. Model decisions are kept. Returns how many integrations changed product.
    """
    c.execute(text("DELETE FROM product_alias WHERE method NOT IN ('llm')"))
    seed(c, config)
    products = Products(c, config)
    rows = c.execute(
        text("SELECT id, product_hints FROM integration WHERE status <> 'failed' ORDER BY id")
    ).all()
    current: dict[int, list[int]] = {}
    for link in c.execute(
        text("SELECT integration_id, product_id FROM integration_product ORDER BY role, product_id")
    ):
        current.setdefault(link.integration_id, []).append(link.product_id)
    changed = 0

    # Short names first, so a product is named "X" and not after its longest variant; between
    # "CatoNetworks" and "Cato Networks", the readable one.
    def order(row) -> tuple:
        text_ = " ".join(row.product_hints)
        return len(joined(text_)), -len(text_), text_, row.id

    for row in sorted(rows, key=order):
        ids = [m.product_id for m in products.resolve(row.product_hints)]
        ordered = ids[:1] + sorted(ids[1:])
        if ordered == current.get(row.id, []):
            continue
        changed += 1
        c.execute(text("DELETE FROM integration_product WHERE integration_id = :i"), {"i": row.id})
        for n, pid in enumerate(ordered):
            c.execute(
                text(
                    "INSERT INTO integration_product (integration_id, product_id, role) "
                    "VALUES (:i, :p, :r)"
                ),
                {"i": row.id, "p": pid, "r": "secondary" if n else "primary"},
            )
    c.execute(
        text(
            "DELETE FROM product p WHERE NOT is_focus AND NOT EXISTS "
            "(SELECT 1 FROM integration_product WHERE product_id = p.id) AND NOT EXISTS "
            "(SELECT 1 FROM product_alias WHERE product_id = p.id)"
        )
    )
    return changed


def review(conn: Connection, config: ProductsConfig, method: str | None = None) -> list[dict]:
    """Decisions worth a look: fuzzy and model merges, and provisional new products."""
    products = Products(conn, config)
    rows = conn.execute(
        text(
            "SELECT a.alias_norm, p.canonical_name, a.method, a.confidence FROM product_alias a "
            "JOIN product p ON p.id = a.product_id WHERE a.method IN ('fuzzy', 'llm') "
            "OR (a.method = 'new' AND a.confidence < 1) ORDER BY a.method, a.alias_norm"
        )
    )
    out = []
    for r in rows:
        kind = "pending" if r.method == "new" else r.method
        if method and kind != method:
            continue
        maybe = [c for c, _ in products.candidates(r.canonical_name) if c != r.canonical_name]
        out.append(
            {"alias": r.alias_norm, "product": r.canonical_name, "method": kind, "maybe": maybe}
        )
    return out
