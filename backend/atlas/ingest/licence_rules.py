"""Licence statements in an integration's own docs, read by rules (plan.md section 6.9).

A statement is a sentence that both requires something ("requires", "must have", "only
available") and names a licence, subscription, plan, edition or tier: "Requires Acme Cloud
P1 or P2 license". Sentences about open-source licences, cloud-account
subscriptions and the like are noise; a profile adds its own with `licence_noise`.
"""

import re

from atlas.config.models import SourceProfile
from atlas.ingest.discover import Unit
from atlas.ingest.readers.base import ReadResult, squash
from atlas.ingest.records import Ev, IntegrationRecord, LicenceNoteRec

MAX_NOTES = 20  # per integration
MAX_CHARS = 300  # a longer "sentence" is a run of text, not a statement
REQUIRE = re.compile(
    r"\b(requires?|required|must (have|be|include)|needs? (a|an|to have)|"
    r"only available|available only|is needed|needed)\b",
    re.I,
)
NOUN = re.compile(r"\b(licen[cs]es?|subscriptions?|plans?|editions?|tiers?)\b", re.I)
NOISE = re.compile(
    r"licensed under|apache|\bmit\b|\bgnu\b|\bgpl\b|copyright|spdx|license (file|text)|eula|"
    r"open[- ]source|license key|subscription id|same subscription|subscriptions? scope|"
    r"subscription for the topic|pub/?sub|resource group|_id\b|\bdata plan|consumption plan|"
    r"hosting plan|service plan|\bplan (to|for) (deploy|migrat|upgrad)|test plan|"
    r"subscri(be|ption) to (the |a |an )?(topic|event|webhook|notification|feed|channel)|"
    # Parameter tables and JSON settings: "account_license_type required", "required": true
    r"\b[a-z]+_[a-z_]+\b\s+(required|optional)\b|\"required\"|\"name\"\s*:|"
    r"required role|correct subscription|az account|tiers or services|must be verified|"
    # Cloud set-up and errors, not licences: "create a new subscription", "Plan type", "403"
    r"new subscription|more subscriptions|plan type|function apps?\b|redistribut|"
    r"\b40[13]\b|forbidden",
    re.I,
)
SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z*])")
TAG = re.compile(r"</?[a-zA-Z][^<>]{0,40}>")
JSON_KEY = re.compile(r'^\s*"[\w.$ -]+"\s*:\s*')
MARKUP = re.compile(r"\\n|\\t|[*`#>|]+|^\s*[-+]\s+|^\s*\d+\.\s+")
LINK = re.compile(r"\[([^\]]+)\]\([^)]*\)")
TIER = re.compile(
    r"((?:(?:[A-Z0-9][\w+&/.-]*,?|or|and|for|,)\s+){1,8})(?:\((?:or higher|or above)\)\s+)?"
    r"(?i:licen[cs]e|subscription|plan|edition|tier)\b"
)
LEADING = {
    "a",
    "an",
    "the",
    "requires",
    "require",
    "required",
    "this",
    "valid",
    "active",
    "any",
}
JOINERS = ("or", "and", "for", ",")
TEXT_SUFFIXES = (".md", ".txt", ".rst", ".json", ".yml", ".yaml", ".html", ".htm", ".xml")
LOWER_TIERS = re.compile(
    r"\b(pro|professional|team|business|standard|premium|p1|p2|basic|starter|growth|paid|"
    r"or higher|or above)\b"
)


def access(statement: str) -> str:
    """How hard the licence is to get, as a key of priority.yaml licence_access."""
    s = statement.lower()
    if re.search(r"\bno licen[cs]e (is )?(requirement|required|needed)", s):
        return "free_trial"
    if re.search(r"\badd[- ]?on\b", s):
        return "add_on"
    if re.search(r"\b(free|trial)\b", s) and not re.search(r"\bpremium\b", s):
        return "free_trial"
    t = s.replace("enterprise plus", "enterprise")
    if re.search(r"\benterprise\b", t) and not LOWER_TIERS.search(t):
        return "enterprise_only"
    return "licensed"


def tier(statement: str) -> str | None:
    """The plan or licence named, as written: "Acme Cloud P1 or P2"."""
    for found in TIER.finditer(statement):
        words = found.group(1).split()
        while words and (words[0].lower() in LEADING or words[0] in JOINERS):
            words.pop(0)
        while words and words[-1] in JOINERS:
            words.pop()
        if words:
            return re.sub(r"\s+,", ",", " ".join(words)).strip(", ")
    return None


def statements(line: str) -> list[str]:
    """The licence statements in one line of a doc, a manifest or a JSON string."""
    text = LINK.sub(r"\1", TAG.sub("", JSON_KEY.sub("", line)))
    text = squash(MARKUP.sub(" ", text)).strip(' ",')
    found = []
    for part in SENTENCE.split(text):
        part = part.strip(' ",')
        if len(part) <= MAX_CHARS and REQUIRE.search(part) and NOUN.search(part):
            found.append(part)
    return found


def apply(profile: SourceProfile, unit: Unit, reads: dict[str, ReadResult], rec: IntegrationRecord):
    """Add the licence statements in the unit's docs to `rec`, with their line as evidence."""
    noise = re.compile(profile.licence_noise, re.I) if profile.licence_noise else None
    own = {}  # use cases whose evidence is the file: a statement there is about them
    for u in rec.use_cases:
        own.setdefault(u.ev.path, []).append(u.raw_name)
    seen: set[str] = set()
    paths = [p for role in profile.licence_roles for p in unit.files.get(role, [])]
    for path in dict.fromkeys(paths):
        rr = reads.get(path)
        if rr is None or not path.lower().endswith(TEXT_SUFFIXES):
            continue
        for n, line in enumerate(rr.lines, 1):
            if not NOUN.search(line) or not REQUIRE.search(line):
                continue
            for s in statements(line):
                key = s.lower()
                if key in seen or NOISE.search(s) or (noise and noise.search(s)):
                    continue
                seen.add(key)
                names = own.get(unit.source_path(path), [])
                rec.licence_notes.append(
                    LicenceNoteRec(
                        statement=s,
                        tier=tier(s),
                        access=access(s),
                        use_case_raw_name=names[0] if len(names) == 1 else None,
                        ev=Ev(
                            path=unit.source_path(path),
                            line_start=n,
                            line_end=n,
                            quote=rr.quote(n, n, around=squash(s)[:60]),
                        ),
                        via="rule",
                    )
                )
                if len(rec.licence_notes) >= MAX_NOTES:
                    return
