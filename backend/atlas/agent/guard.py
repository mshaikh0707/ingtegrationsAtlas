"""Keep the chat on its subject (plan.md section 7.4).

Before any model call, a question is sorted by rules, at no token cost:
- a definition: "what is X?" for a term of config/glossary.yaml, answered word for word;
- on topic: it names an indexed product, platform, category or action, uses the words of
  integrations, or is a short follow-up in a conversation about them;
- off topic: anything else, answered with a fixed reply that says what the chat covers.

A question that passes the rules but is not about integrations (a poem about a product, say)
is caught by the model, which replies with OUT_OF_SCOPE (prompts.SYSTEM).
"""

import re
from dataclasses import dataclass
from typing import Literal

from atlas.config.models import GlossaryEntry, TaxonomyConfig

OUT_OF_SCOPE = "OUT_OF_SCOPE"

# Words that only questions about integrations use.
DOMAIN = re.compile(
    r"\b(integrations?|connectors?|add-?ons?|apps?|packages?|solutions?|plugins?|playbooks?|"
    r"apis?|endpoints?|rest|graphql|webhooks?|fields?|mappings?|maps?|mapped|schemas?|parsers?|"
    r"normali[sz]\w*|licen[cs]\w*|editions?|tiers?|trials?|nfr|plans?|pricing|subscriptions?|"
    r"use[- ]cases?|siem|soar|observability|logs?|alerts?|events?|ingest\w*|incidents?|"
    r"indicators?|iocs?|threat\w*|vulnerabilit\w*|assets?|metrics?|enrich\w*|"
    r"retr(y|ies)|backoff|rate[- ]limit\w*|pagination|paging|auth\w*|oauth\w*|tokens?|"
    r"scopes?|permissions?|roles?|versions?|changelogs?|release\w*|chronolog\w*|timeline|"
    r"priorit\w*|p[123]|coverage|gaps?|platforms?|vendors?|products?|briefs?|evidence|"
    r"citations?|sources?|index\w*|catalog|deep[- ]pars\w*|cim|ecs|asim|ocsf|cef|"
    r"isolat\w*|quarantin\w*|block\w*|contain\w*|disable\w*|detections?|siem|xdr|edr|"
    r"identity|sso|mfa)\b",
    re.IGNORECASE,
)
ASKS_DEFINITION = re.compile(
    r"^\s*(?:what(?:'s|\s+is|\s+are|\s+does)|define|definition\s+of|meaning\s+of|"
    r"explain|tell\s+me\s+about)\s+(?:an?\s+|the\s+)?(?P<term>.+?)"
    r"(?:\s+(?:mean|stand\s+for|in\s+integration\s*atlas))?\s*[?.!]*\s*$",
    re.IGNORECASE,
)
FOLLOW_UP_WORDS = 10  # a shorter question in a running conversation is taken as a follow-up


@dataclass
class Verdict:
    kind: Literal["on_topic", "definition", "off_topic"]
    term: str | None = None  # the glossary term, for a definition


def _key(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def _terms(glossary: dict[str, GlossaryEntry]) -> dict[str, str]:
    """Every spelling of a glossary term, normalised, to the term."""
    out: dict[str, str] = {}
    for term, entry in glossary.items():
        for spelling in (term, *entry.aliases):
            out.setdefault(_key(spelling), term)
            out.setdefault(_key(spelling).removesuffix("s"), term)
    return out


def classify(
    question: str,
    mentioned: dict[str, list[str]],
    taxonomy: TaxonomyConfig,
    glossary: dict[str, GlossaryEntry],
    in_conversation: bool = False,
) -> Verdict:
    """`mentioned`: the names the question uses, as tools.Names.mentioned finds them."""
    named = any(v for k, v in mentioned.items() if k != "source_field")
    # "What is SOAR?" names a category, yet asks for the word; a product or platform asks for data.
    about_data = any(mentioned.get(k) for k in ("product", "platform"))
    if not about_data and (m := ASKS_DEFINITION.match(question)):
        term = _terms(glossary).get(_key(m["term"])) or _terms(glossary).get(
            _key(m["term"]).removesuffix("s")
        )
        if term:
            return Verdict("definition", term)
    if named or DOMAIN.search(question):
        return Verdict("on_topic")
    words = _key(question)
    actions = {_key(a) for a in taxonomy.actions}
    actions |= {_key(s) for spellings in taxonomy.actions.values() for s in spellings}
    actions |= {_key(t) for t in taxonomy.types}
    if any(re.search(rf"\b{re.escape(a)}\b", words) for a in actions if a):
        return Verdict("on_topic")
    if in_conversation and len(words.split()) <= FOLLOW_UP_WORDS:
        return Verdict("on_topic")
    return Verdict("off_topic")


def is_on_subject(question: str, mentioned: dict[str, list[str]]) -> bool:
    """Whether the question both names a product or platform and asks as integrations do."""
    named = any(mentioned.get(k) for k in ("product", "platform"))
    return named and DOMAIN.search(question) is not None


def is_out_of_scope(draft: str) -> bool:
    """The model's reply for a question the rules let through but that is off the subject."""
    return draft.strip().strip("`*.").upper().startswith(OUT_OF_SCOPE)
