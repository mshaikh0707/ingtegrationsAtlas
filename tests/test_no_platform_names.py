"""Platforms and products live in config/, never in backend code (AGENTS.md rule 1)."""

import re
from pathlib import Path

from atlas.config.loader import load_all

ROOT = Path(__file__).parents[1]


def test_no_platform_or_product_names_in_backend():
    cfg = load_all(ROOT / "config")
    names = {p.platform for p in cfg.profiles.values()}
    for product in cfg.products.focus:
        names |= {product.name, *product.aliases}
    pattern = re.compile(
        r"\b(" + "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True)) + r")\b",
        re.IGNORECASE,
    )
    hits = [
        f"{path.relative_to(ROOT)}:{n}: {m[0]}"
        for path in sorted((ROOT / "backend").rglob("*.py"))
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        for m in pattern.finditer(line)
    ]
    assert not hits, "\n".join(hits)
