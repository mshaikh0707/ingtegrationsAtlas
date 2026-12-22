"""Asks the questions in `eval/questions.yaml` and scores the answers by rules, without a model."""

import logging
import re
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel

from atlas.agent.citations import Citation
from atlas.agent.loop import ask
from atlas.eval.extraction import quote_at
from atlas.eval.gold import Expect, Question
from atlas.ingest.fetch.base import stored_file
from atlas.llm.gateway import LLMUnavailable

log = logging.getLogger(__name__)

MARKER = re.compile(r"\[\d+\]")
NEGATION = re.compile(r"\b(no|not|none|never|without|cannot|lacks?|unknown|nothing)\b|n't\b", re.I)
NO_ANSWER = re.compile(r"does not answer this question|does(?: not|n't) cover|not covered", re.I)
NOTHING_FOUND = re.compile(
    r"\b(no|not|none)\b[^.\n]*\b(found|index(?:ed)?|match(?:es|ing)?|integrations?)\b", re.I
)
WORDS = "zero one two three four five six seven eight nine ten eleven twelve".split()
NUMBER = re.compile(r"(?<![\w./-])(\d+|" + "|".join(WORDS) + r")(?![\w/-]|\.\d)", re.I)


class Answered(BaseModel):
    id: str
    question: str
    answer: str = ""
    citations: list[Citation] = []
    run_id: str = ""
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    latency_ms: int = 0
    error: str | None = None


class AnswerSet(BaseModel):
    """The saved answers, so that a change to the scoring does not need the model again."""

    model: str
    started_at: datetime
    answers: list[Answered] = []


class Verdict(BaseModel):
    id: str
    group: str
    basis: str
    question: str
    ok: bool
    why: str = ""


def _sentences(answer: str) -> list[str]:
    """Sentences and list items, without markers or the line that describes the index."""
    out = []
    for line in MARKER.sub("", answer).splitlines():
        if line.strip() and not line.startswith("Indexed: "):
            out += re.split(r"(?<=[.!?;])\s+", line.strip())
    return out


def _says_no(sentence: str) -> bool:
    """Whether the words say no; a quoted expression such as `x == "unknown"` does not."""
    return NEGATION.search(re.sub(r"`[^`]*`", "", sentence)) is not None


def _has(sentence: str, term: str) -> bool:
    start = r"(?<!\w)" if term[0].isalnum() else ""
    end = r"(?:e?s)?(?!\w)" if term[-1].isalnum() else ""
    return re.search(start + re.escape(term) + end, sentence, re.I) is not None


def score(answer: str, expect: Expect) -> str:
    """Why the answer is wrong, or an empty string when it is right."""
    sentences = _sentences(answer)
    text = " ".join(sentences)
    gave_up = NO_ANSWER.search(text) is not None
    if expect.not_covered:
        ok = gave_up or NOTHING_FOUND.search(text) is not None
        return "" if ok else "does not say that the data has no answer"
    if not text:
        return "empty answer"
    if gave_up:
        return "says the data has no answer"
    if expect.count is not None:
        found = next((m[1].lower() for s in sentences if (m := NUMBER.search(s))), None)
        value = WORDS.index(found) if found in WORDS else int(found) if found else None
        if value != expect.count:
            return f"says {'no number' if value is None else value}, expected {expect.count}"
    entries = [[e] if isinstance(e, str) else e for e in expect.all]
    # A name in "X has none" does not count as naming X, unless saying so is the right answer.
    wants_no = any(NEGATION.search(t) for e in entries for t in e)
    for terms in entries:
        said = [s for s in sentences if any(_has(s, t) for t in terms)]
        if not said:
            return f"does not mention {' or '.join(terms)}"
        if not wants_no and all(_says_no(s) for s in said):
            return f"mentions {' or '.join(terms)} only to say no"
    for term in expect.none:
        if any(_has(s, term) and not _says_no(s) for s in sentences):
            return f"wrongly includes {term}"
    return ""


def judge(questions: list[Question], given: AnswerSet) -> list[Verdict]:
    """Every question counts: one that was not answered, or failed, is wrong."""
    answers = {a.id: a for a in given.answers}
    out = []
    for q in questions:
        a = answers.get(q.id)
        if a is None or a.question != q.question:
            why = "not asked"
        else:
            why = f"failed: {a.error}" if a.error else score(a.answer, q.expect)
        out.append(
            Verdict(
                **q.model_dump(include={"id", "group", "basis", "question"}), ok=not why, why=why
            )
        )
    return out


class CitationResult(BaseModel):
    sources: int = 0
    valid: int = 0
    queries: int = 0  # citations of a search in the run trace, which have no file to check
    uncited: int = 0  # answers without any citation
    bad: list[str] = []


def citation_validity(
    given: AnswerSet, source_of: Callable[[int], str | None], data_dir: Path
) -> CitationResult:
    """Read each cited file again and look for the quote at the cited lines."""
    out = CitationResult(uncited=sum(not a.citations for a in given.answers))
    for a in given.answers:
        for c in a.citations:
            if c.kind == "query":
                out.queries += 1
                continue
            out.sources += 1
            source = source_of(c.evidence_id) if c.evidence_id else None
            path = stored_file(source, c.path, data_dir) if source else None
            lines = (
                path.read_text(encoding="utf-8-sig", errors="replace").splitlines() if path else []
            )
            start, end = c.line_start or 1, c.line_end or c.line_start or 1
            if lines and quote_at(lines, start, end, c.quote):
                out.valid += 1
            else:
                out.bad.append(f"{a.id} [{c.id}]: {c.path}:{c.line_start}")
    return out


def run(questions: list[Question], model: str, save_to: Path) -> AnswerSet:
    """Ask every question in its own session, saving after each one."""
    given = AnswerSet(model=model, started_at=datetime.now(UTC))
    for i, q in enumerate(questions, 1):
        try:
            r = ask(q.question)
            a = Answered(
                id=q.id,
                question=q.question,
                answer=r.answer,
                citations=r.citations,
                run_id=r.run_id,
                **r.usage.model_dump(),
            )
        except LLMUnavailable as e:
            a = Answered(id=q.id, question=q.question, run_id=e.run_id or "", error=str(e))
        given.answers.append(a)
        save_to.write_text(given.model_dump_json(indent=1) + "\n", encoding="utf-8")
        log.info("%d/%d %s: %.1f s", i, len(questions), q.id, a.latency_ms / 1000)
    return given
