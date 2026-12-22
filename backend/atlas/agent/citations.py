"""Check that each claim in an answer is backed by a tool result, and number the sources."""

import re
from typing import Literal
from urllib.parse import quote

from pydantic import BaseModel
from sqlalchemy import Connection, text

from atlas.agent.tools import FIELD_NAME, ToolResult

MARKER = re.compile(r"\[([EQ]\d+)\]")
MARKER_GROUP = re.compile(r"[\[(]\s*([EQ]\d+(?:\s*[,;]?\s*(?:and\s+)?[EQ]\d+)*)\s*[\])]")
NUMBER = re.compile(r"(?<![\w.])v?(\d+(?:[.,]\d+)*)(?![\w])")

NONE_FOUND = re.compile(r"(none|no|0|zero|there (is|are) (no|none|0|zero))\b", re.IGNORECASE)

ABOUT_IDS = re.compile(r"\b(evidence|query)[ _]ids?\b", re.IGNORECASE)  # talk about the markers

MAX_SOURCES = 8  # for one claim; more than that points at nothing in particular
MAX_ROWS = 4  # a claim that repeats more rows than this is too general to cite for the model


class Citation(BaseModel):
    kind: Literal["source", "query"] = "source"
    id: int
    evidence_id: int | None = None
    title: str
    platform: str | None = None
    path: str
    url: str
    line_start: int | None = None
    line_end: int | None = None
    quote: str


# Values that together identify a row: a claim holding all of them is about that row.
IDENTIFYING = (
    ("source_field", "target_field"),
    ("field", "target_field"),  # the field as the product names it, in compare_mappings rows
    ("path",),
    ("name", "version"),
)


class Backing(BaseModel):
    """What the tools returned in this run."""

    question: str
    results: list[ToolResult] = []
    texts: list[str] = []  # the results exactly as the model saw them

    def markers(self) -> set[str]:
        # Only from the lists of ids: a value in a row could look like one.
        lists = [x for t in self.texts for x in re.findall(r'"evidence_ids":\[([^\]]*)\]', t)]
        seen = {m for x in lists for m in re.findall(r'"(E\d+)"', x)}
        return seen | {r.query_id for r in self.results if r.query_id and not r.error}

    def fields(self) -> set[str]:
        """Field names in the question or in what the tools returned: `actor.id`, `src_ip`."""
        return {f for t in (self.question, *self.texts) for f in FIELD_NAME.findall(t)}

    def numbers(self) -> set[str]:
        return {_plain(n) for t in (self.question, *self.texts) for n in NUMBER.findall(t)}

    def names(self) -> set[str]:
        """Products, platforms and integrations that a claim could be about."""
        return set().union(*(_names_in(row) for r in self.results for row in r.rows))

    def row_for(self, claim: str) -> list[int]:
        """Evidence of the few rows whose identifying values the claim repeats exactly."""
        found: dict[tuple, list[int]] = {}
        for row in (row for r in self.results for row in r.rows):
            for keys in IDENTIFYING:
                values = [row.get(k) for k in keys]
                if all(v and v != "unknown" for v in values) and all(
                    re.search(rf"(?<![\w./]){re.escape(v)}(?![\w/]|\.\w)", claim) for v in values
                ):
                    ids = row["evidence_ids"]
                    # A chain of mappings has a line per step; other rows, the main lines first.
                    found[tuple(ids)] = ids if row.get("via") else ids[:2]
        if len(found) > MAX_ROWS:
            return []
        return list(dict.fromkeys(e for ids in found.values() for e in ids))[:MAX_SOURCES]

    def has_integration(self, args: dict) -> bool:
        """Whether the requested integration appeared in a result: models invent ids."""
        wanted = str(args.get("integration_id"))
        return any(str(row.get("integration_id")) == wanted for r in self.results for row in r.rows)

    def about(self, evidence_id: int) -> set[str]:
        """Names in the rows that carry this evidence."""
        out: set[str] = set()
        for r in self.results:
            for row in r.rows:
                if evidence_id in row["evidence_ids"]:
                    # Rows about one part of an integration carry no name; the first row does.
                    out |= _names_in(row) or _names_in(r.rows[0])
        return out

    def label(self, evidence_id: int) -> str | None:
        for r in self.results:
            for row in r.rows:
                if evidence_id in row["evidence_ids"]:
                    for x in (row, r.rows[0]):
                        if label := x.get("name") or x.get("integration") or x.get("product"):
                            return label
        return None


def _names_in(row: dict) -> set[str]:
    out: set[str] = set()
    for key in ("name", "integration", "product", "platform", "products", "examples"):
        value = row.get(key) or []
        out |= {value} if isinstance(value, str) else set(value)
    return {n for n in out if len(n) > 2}


def caveats(answer: str, backing: Backing) -> list[str]:
    """What the answer must not leave out, whatever the model wrote."""
    cited = set(MARKER.findall(answer))
    out = []
    for r in backing.results:
        used = r.query_id in cited or any(
            f"E{e}" in cited for row in r.rows for e in row["evidence_ids"]
        )
        # "None" must not hide that the data was never indexed.
        if r.query_id in cited and not r.total and r.note and r.note not in answer:
            out.append(f"{r.note} [{r.query_id}]")
        elif r.tool == "compare_mappings" and used and r.note:
            # Which platforms are missing from the comparison, and why; what was left out.
            missing = [s for s in re.split(r"(?<=\.)\s+", r.note) if s not in answer]
            if missing:
                out.append(f"{' '.join(missing)} [{r.query_id}]")
        elif r.tool == "chronology" and used and r.rows:
            out.append(
                "Dates are the latest a use case can have been added, so the real order may "
                f"differ. [{r.query_id}]"
            )
        if r.tool != "get_integration":
            continue
        for kind, n in r.counts.items():
            listed = [row for row in r.rows if row.get("kind") == kind]
            by_row = {f"E{e}" for row in listed for e in row["evidence_ids"]} & cited
            by_query = r.query_id in cited and any(_mentions(answer, row) for row in listed)
            # A later query can have read the rest.
            rest = any(o.tool == "sql" and not o.error and o.total >= n for o in backing.results)
            if n > len(listed) and (by_row or by_query) and not rest:
                what = kind.replace("_", " ")
                out.append(f"Only the first {len(listed)} of {n} {what}s were read. [{r.query_id}]")
    return list(dict.fromkeys(out))


def _mentions(answer: str, row: dict) -> bool:
    values = (row.get(k) for k in ("raw_name", "path", "source_field", "scope_or_role"))
    return any(v and v in answer for v in values)


def _plain(number: str) -> str:
    return re.sub(r"(?<=\d),(?=\d{3}\b)", "", number)


def tidy(answer: str) -> str:
    """One marker per pair of brackets: "[E1, E2]" and "(E1)" become "[E1][E2]" and "[E1]"."""
    answer = re.sub(r"\[[EQ]\d+[EQ\d,;\s]*$", "", answer)  # cut off at the length limit
    return MARKER_GROUP.sub(
        lambda m: "".join(f"[{x}]" for x in re.findall(r"[EQ]\d+", m[1])), answer
    )


def _attach_loose_markers(answer: str) -> str:
    """Markers on a line of their own back the text above: the line that introduces the list."""
    lines = answer.split("\n")
    for i, line in enumerate(lines):
        if not MARKER.search(line) or MARKER.sub("", line).strip(" .,;"):
            continue
        lines[i] = ""
        for j in range(i - 1, -1, -1):
            if lines[j].strip() and not re.match(r"\s*([-*|#]|\d+[.)]\s)", lines[j]):
                lines[j] += " " + "".join(f"[{m}]" for m in MARKER.findall(line))
                break
    return "\n".join(lines)


def _claims(answer: str) -> list[list[str]]:
    """Lines, each split into sentences. Markers after a full stop stay with their sentence."""
    out = []
    for line in answer.split("\n"):
        if line.lstrip().startswith("|"):
            out.append([line])
        else:
            out.append(re.split(r"(?<=[.!?])\s+(?=[^\s\[])|(?<=[.!?]\])\s+(?=[A-Z])", line))
    return out


def _problem(
    claim: str, backing: Backing, names: re.Pattern | None, numbers: set[str], fields: set[str]
):
    """Why this claim cannot stand, or None."""
    plain = MARKER.sub("", claim).strip()
    bare = re.sub(r"^([-*#>|\s]|\d+[.)]\s)+", "", plain)
    if not bare or re.fullmatch(r"[|:\-\s]+", plain) or plain.startswith("#"):
        return None
    if len(MARKER.findall(claim)) > MAX_SOURCES:
        return "cites too many sources; give the one that shows it"
    without_names = names.sub("", bare) if names else bare
    wrong = [n for n in NUMBER.findall(without_names) if _plain(n) not in numbers]
    if wrong:
        return f"{', '.join(wrong)} is not in any tool result"
    unseen = [f for f in FIELD_NAME.findall(without_names) if f not in fields]
    if unseen:  # a field name the model made up
        return f"{', '.join(dict.fromkeys(unseen))} is not in any tool result"
    factual = (
        re.search(r"\d", without_names)
        or FIELD_NAME.search(without_names)
        or (names and names.search(bare))
    )
    if factual and not MARKER.search(claim):
        # "The integrations are:" introduces claims without being one.
        if bare.endswith(":") and not re.search(r"\d", without_names):
            return None
        return "no citation"
    cited = MARKER.findall(claim)
    if NONE_FOUND.match(bare):
        for r in backing.results:
            if r.query_id in cited and r.tool == "find_integrations" and r.total:
                return f"{r.query_id} found {r.total}, not none"
    named = set(names.findall(bare)) if names else set()
    for marker in cited:
        about = backing.about(int(marker[1:])) if marker[0] == "E" else set()
        if named and about and not named & about:
            return f"{marker} is about {', '.join(sorted(about))}"
    return None


def check(answer: str, backing: Backing) -> tuple[str, list[str]]:
    """The answer without invented markers, and a line per claim that cannot stand."""
    kept, problems = _review(answer, backing, drop=False)
    return kept, problems


def drop_unsupported(answer: str, backing: Backing) -> str:
    return _review(answer, backing, drop=True)[0]


def _add(line: str, markers: str) -> str:
    """Markers at the end of a line; in a table row, inside its last cell."""
    end = line.rstrip()
    if markers and end.startswith("|") and end.endswith("|") and len(end) > 1:
        return f"{end[:-1].rstrip()}{markers} |"
    return line + markers


def _review(answer: str, backing: Backing, *, drop: bool) -> tuple[str, list[str]]:
    valid = backing.markers()
    answer = MARKER.sub(lambda m: m[0] if m[1] in valid else "", tidy(answer))
    answer = _attach_loose_markers(answer)
    known = sorted(backing.names(), key=len, reverse=True)
    names = re.compile(rf"(?<!\w)(?:{'|'.join(map(re.escape, known))})(?!\w)") if known else None
    numbers, fields = backing.numbers(), backing.fields()
    lines, problems = [], []
    source = _claims(answer)
    for i, sentences in enumerate(source):
        is_header = (
            sentences[0].lstrip().startswith("|")
            and i + 1 < len(source)
            and re.fullmatch(r"[|:\-\s]+", source[i + 1][0] or "x") is not None
        )
        kept = []
        for sentence in sentences:
            if ABOUT_IDS.search(sentence):
                continue
            if not is_header and not MARKER.search(sentence):
                # The model forgot the citation, but the claim matches rows word for word.
                sentence = _add(sentence, "".join(f" [E{e}]" for e in backing.row_for(sentence)))
            reason = None if is_header else _problem(sentence, backing, names, numbers, fields)
            if reason:
                problems.append(f'- "{sentence.strip()}": {reason}')
            if not (reason and drop):
                kept.append(sentence)
        if kept:
            lines.append(" ".join(kept))
    text_ = re.sub(r"[ \t]+([.,;:])", r"\1", "\n".join(lines))
    text_ = re.sub(r"\n{3,}", "\n\n", text_).strip()
    text_ = re.sub(r"(\n+[^\n]*:)+$", "", text_)  # introductions left with nothing to introduce
    if text_ and not problems and not MARKER.search(text_):
        problems.append("- the whole answer: no citation")
    return text_, problems


def number(
    c: Connection, answer: str, backing: Backing, run_id: str, platforms: dict[str, str]
) -> tuple[str, list[Citation]]:
    """Replace markers by [1], [2]… in order of first use, and describe each source.

    `platforms` gives the platform of each source id.
    """
    order = list(dict.fromkeys(MARKER.findall(answer)))
    ids = [int(m[1:]) for m in order if m[0] == "E"]
    rows = c.execute(text("SELECT * FROM evidence WHERE id = ANY(:ids)"), {"ids": ids})
    evidence = {r.id: r for r in rows}
    queries = {r.query_id: r for r in backing.results}
    citations: list[Citation] = []
    position: dict[str, int] = {}
    for marker in order:
        n = len(citations) + 1
        if marker[0] == "Q":
            r = queries[marker]
            citations.append(
                Citation(
                    kind="query",
                    id=n,
                    title=f"Index query {marker}",
                    path="",
                    url=f"/runs/{run_id}",
                    quote=_query_summary(r),
                )
            )
        elif e := evidence.get(int(marker[1:])):
            tail = "/".join(e.path.split("/")[-2:])
            label = backing.label(e.id)
            citations.append(
                Citation(
                    id=n,
                    evidence_id=e.id,
                    title=f"{label}: {tail}" if label else tail,
                    platform=platforms.get(e.source_id),
                    path=e.path,
                    url=e.url or local_link(e.source_id, e.path, e.line_start, e.line_end),
                    line_start=e.line_start,
                    line_end=e.line_end,
                    quote=e.quote,
                )
            )
        else:
            continue
        position[marker] = n
    numbered = MARKER.sub(lambda m: f"[{position[m[1]]}]" if m[1] in position else "", answer)
    return numbered, citations


def local_link(source_id: str, path: str, start: int, end: int) -> str:
    """The API route that shows a stored file, for evidence without a public URL."""
    return f"/files/{source_id}/{quote(path)}#L{start}-L{end}"


def _query_summary(r: ToolResult) -> str:
    parts = [f"{r.total} found"]
    if r.counts:
        parts.append(", ".join(f"{k}: {v}" for k, v in r.counts.items()))
    if r.note:
        parts.append(r.note)
    return ". ".join(parts)
