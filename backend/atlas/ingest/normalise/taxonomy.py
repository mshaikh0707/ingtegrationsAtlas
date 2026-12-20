"""Map raw use-case names onto the vocabulary in taxonomy.yaml."""

import re

from atlas.config.models import Category, TaxonomyConfig


def words(text: str) -> list[str]:
    """Lower-case words, split at camelCase and punctuation, plurals reduced."""
    text = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", text)
    return [
        w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w
        for w in re.findall(r"[a-z0-9]+", text.lower())
    ]


def _contains(haystack: list[str], phrase: str) -> bool:
    needle = words(phrase)
    return any(haystack[i : i + len(needle)] == needle for i in range(len(haystack)))


def find_action(taxonomy: TaxonomyConfig, *texts: str | None) -> str | None:
    """The action with the longest synonym found as whole words."""
    best_size, best = 0, None
    for text in filter(None, texts):
        haystack = words(text)
        for action, synonyms in taxonomy.actions.items():
            for phrase in (action, *synonyms):
                if len(phrase) > best_size and _contains(haystack, phrase):
                    best_size, best = len(phrase), action
    return best


def _best_type(taxonomy: TaxonomyConfig, text: str, candidates: list[str]) -> str | None:
    haystack = words(text)
    scores = {
        name: len(
            {tuple(words(k)) for k in taxonomy.types[name].keywords if _contains(haystack, k)}
        )
        for name in candidates
    }
    best = max(scores, key=scores.get, default=None)
    return best if best and scores[best] else None


def classify(
    taxonomy: TaxonomyConfig,
    *,
    raw_name: str,
    name: str | None = None,
    description: str | None = None,
    type_hint: str | None = None,
    action_hint: str | None = None,
    category_hint: Category | None = None,
    default_category: Category | None = None,
) -> tuple[str, str | None, Category | None]:
    """(type, action, category) for one use case."""
    types = taxonomy.types
    title = f"{raw_name} {name or ''}"
    if type_hint in types:
        # A general hint gives way to a more specific type of the same category in the title.
        siblings = [
            n
            for n, t in types.items()
            if t.category == types[type_hint].category and n != type_hint
        ]
        kind = _best_type(taxonomy, title, siblings) or type_hint
    else:
        preferred = [
            n for n, t in types.items() if t.category == (category_hint or default_category)
        ]
        kind = (
            _best_type(taxonomy, title, preferred)
            or _best_type(taxonomy, f"{title} {description or ''}", preferred)
            or _best_type(taxonomy, title, list(types))
            or "other"
        )
    category = category_hint or types[kind].category or default_category
    if action_hint in taxonomy.actions:
        action = action_hint
    else:
        action = find_action(taxonomy, raw_name, name) if category == "SOAR" else None
    return kind, action, category
