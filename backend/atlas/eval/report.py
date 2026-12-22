"""Runs the parts of the evaluation and writes `eval/report.md`."""

import math
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from statistics import mean, median

from pydantic import BaseModel
from sqlalchemy import Connection, text

from atlas.config.loader import get_config
from atlas.eval import answers, extraction, gold
from atlas.settings import get_settings
from atlas.store.db import writer_engine

EVAL_DIR = Path("eval")
MISSES_SHOWN = 6  # per integration and field; the rest are counted


class RoleCost(BaseModel):
    role: str
    model: str
    calls: int
    requests: int  # different prompts; the others repeat a cached answer
    input_tokens: int
    output_tokens: int
    cost_usd: float
    counted: bool  # False when the model reports no tokens, so they are estimated
    tokens_per_request: int


class Evaluation(BaseModel):
    integrations: int
    extraction: extraction.ExtractionResult
    grouping: extraction.GroupingResult
    evidence: extraction.EvidenceResult
    costs: list[RoleCost]
    aliases: list[tuple[str, str, str, float]] = []  # name, product, method, confidence
    names_status: str
    questions_status: str
    given: answers.AnswerSet | None = None
    verdicts: list[answers.Verdict] = []
    citations: answers.CitationResult | None = None


def costs(c: Connection) -> list[RoleCost]:
    rows = c.execute(
        text(
            "SELECT role, model, count(*) AS calls, count(DISTINCT prompt) AS requests, "
            "COALESCE(sum(input_tokens), 0) AS input_tokens, "
            "COALESCE(sum(output_tokens), 0) AS output_tokens, "
            "COALESCE(sum(cost_usd), 0) AS cost_usd, "
            "sum(length(prompt::text) + COALESCE(length(response::text), 0)) AS chars "
            "FROM llm_call GROUP BY role, model ORDER BY role, model"
        )
    ).all()
    # Characters per token, measured on the calls that did report tokens.
    known = [r for r in rows if r.input_tokens]
    tokens = sum(r.input_tokens + r.output_tokens for r in known)
    ratio = float(sum(r.chars for r in known)) / tokens if tokens else 4.0
    return [
        RoleCost(
            role=r.role,
            model=r.model,
            calls=r.calls,
            requests=r.requests,
            input_tokens=r.input_tokens,
            output_tokens=r.output_tokens,
            cost_usd=float(r.cost_usd),
            counted=r.input_tokens > 0,
            tokens_per_request=round(
                (r.input_tokens + r.output_tokens if r.input_tokens else float(r.chars) / ratio)
                / r.calls
            ),
        )
        for r in rows
    ]


def evaluate(ask_questions: bool, folder: Path = EVAL_DIR) -> Evaluation:
    """Score the index and the saved answers. With `ask_questions`, ask them all again first."""
    cfg, settings = get_config(), get_settings()
    labels = gold.load_integrations(folder, cfg)
    names, questions = gold.load_names(folder), gold.load_questions(folder)
    saved = folder / "answers.json"
    given = None
    if ask_questions:
        model = cfg.models.roles[settings.agent_role].model
        given = answers.run(questions.questions, model, saved)
    elif saved.is_file():
        given = answers.AnswerSet.model_validate_json(saved.read_text(encoding="utf-8"))
    with writer_engine().connect() as c:
        out = Evaluation(
            integrations=c.execute(text("SELECT count(*) FROM integration")).scalar_one(),
            extraction=extraction.compare(c, labels),
            grouping=extraction.grouping(c, names),
            evidence=extraction.evidence_validity(c, settings.data_dir),
            costs=costs(c),
            aliases=[
                tuple(r)
                for r in c.execute(
                    text(
                        "SELECT a.alias_norm, p.canonical_name, a.method, a.confidence "
                        "FROM product_alias a JOIN product p ON p.id = a.product_id "
                        "WHERE a.method <> 'config' ORDER BY a.method, a.alias_norm"
                    )
                )
            ],
            names_status=names.status,
            questions_status=questions.status,
        )
        if given:

            def source_of(evidence_id: int) -> str | None:
                return c.execute(
                    text("SELECT source_id FROM evidence WHERE id = :id"), {"id": evidence_id}
                ).scalar_one_or_none()

            out.given = given
            out.verdicts = answers.judge(questions.questions, given)
            out.citations = answers.citation_validity(given, source_of, settings.data_dir)
    return out


# --- text -----------------------------------------------------------------------------------


def pct(part: float | None, whole: float | None = None) -> str:
    if whole is not None:
        part = part / whole if whole and part is not None else None
    return "n/a" if part is None else f"{100 * part:.1f}%"


def table(head: list[str], rows: list[list[object]]) -> str:
    def line(cells: list[object]) -> str:
        return "| " + " | ".join(str(x).replace("|", "\\|") for x in cells) + " |"

    return "\n".join([line(head), "|" + "---|" * len(head), *map(line, rows)])


def _score_row(name: str, s: extraction.Score) -> list[object]:
    return [
        name,
        f"{pct(s.precision)} ({s.right}/{s.found})",
        f"{pct(s.recall)} ({s.matched}/{s.expected})",
    ]


def extraction_table(x: extraction.ExtractionResult) -> str:
    # The type and action of a use case are judged on the ones found, so they are not pooled.
    main = {k: s for k, s in x.scores.items() if not k.startswith("use-case")}
    rows = [_score_row(k, s) for k, s in x.scores.items()]
    rows.append(_score_row("**All facts pooled**", sum(main.values(), extraction.Score())))
    precisions = [s.precision for s in main.values() if s.precision is not None]
    recalls = [s.recall for s in main.values() if s.recall is not None]
    rows.append(
        [
            "**Mean of the kinds of fact**",
            pct(mean(precisions)) if precisions else "n/a",
            pct(mean(recalls)) if recalls else "n/a",
        ]
    )
    return table(["Fact", "Precision", "Recall"], rows)


def cost_table(rows: list[RoleCost]) -> str:
    return table(
        ["Role", "Model", "Calls", "Requests", "Tokens in", "Tokens out", "Per call", "Cost"],
        [
            [
                r.role,
                r.model,
                r.calls,
                r.requests,
                r.input_tokens if r.counted else "not reported",
                r.output_tokens if r.counted else "not reported",
                r.tokens_per_request if r.counted else f"about {r.tokens_per_request}",
                f"${r.cost_usd:.4f}" if r.counted else "not reported",
            ]
            for r in rows
        ],
    )


def answers_table(verdicts: list[answers.Verdict]) -> str:
    groups: dict[str, list[bool]] = defaultdict(list)
    for v in verdicts:
        groups[v.group.replace("_", " ")].append(v.ok)
    for basis in ("source", "index"):
        groups[f"*expected answer from the {basis}*"] = [v.ok for v in verdicts if v.basis == basis]
    groups["**All**"] = [v.ok for v in verdicts]
    return table(
        ["Group", "Right", "Share"],
        [[k, f"{sum(v)}/{len(v)}", pct(sum(v), len(v))] for k, v in groups.items()],
    )


def latency(given: answers.AnswerSet) -> tuple[float, float]:
    """Median and 95th percentile (nearest rank), in seconds."""
    times = sorted(a.latency_ms / 1000 for a in given.answers if not a.error)
    if not times:
        return 0.0, 0.0
    return median(times), times[math.ceil(0.95 * len(times)) - 1]


def _status(what: str, status: str) -> str:
    return (
        f"{what}: checked by a person."
        if status == "checked"
        else f"{what}: **draft, not yet checked by a person**."
    )


def render(e: Evaluation) -> str:
    x, g, ev = e.extraction, e.grouping, e.evidence
    parts = [
        "# Evaluation report",
        f"Generated by `atlas eval` on {datetime.now(UTC):%Y-%m-%d %H:%M} UTC, on an index of "
        f"{e.integrations} integrations.",
        "## How far to trust these numbers",
        "\n".join(
            [
                f"- Extraction labels: {x.checked} of {x.integrations} integrations checked by a "
                "person. The others are **drafts written by a coding assistant from the source "
                "files**, before any score was computed.",
                "- Field mapping labels were listed from the parser files by a separate script, "
                "and only their exceptions were read by eye, so perfect agreement there shows "
                "that two readers of the same structure agree.",
                f"- {_status('Product labels', e.names_status)}",
                f"- {_status('Expected answers', e.questions_status)}",
                "- Answers are scored by fixed text rules, with no model as judge. A rule can "
                "pass an answer that also holds a wrong detail, or fail a right one in other "
                "words.",
                "- Questions marked `index` take the expected answer from the index, so they test "
                "the agent and not whether the index itself is right.",
            ]
        ),
        "## Extraction",
        extraction_table(x),
        "Precision is the share of stored facts that are in the labels; recall is the share of "
        "labelled facts that are stored. A labelled fact the index holds as unknown counts as "
        "missed. Field mappings are compared only in the files that were labelled in full. They "
        "outnumber everything else, so read the mean of the kinds next to the pooled figure.",
        table(
            ["Platform", "Precision", "Recall"],
            [_score_row(k, s) for k, s in sorted(x.by_platform.items())],
        ),
        "### What was missed or wrong",
        _misses(x.misses),
        "## Product grouping",
        f"{g.exact} of {g.names} integrations ({pct(g.exact, g.names)}) are grouped with exactly "
        f"the same integrations as in the labels ({g.products} products stored, "
        f"{g.expected_products} labelled). Left out: {g.unsure} the labeller was unsure of and "
        f"{g.not_indexed} no longer indexed.",
        "\n".join(f"- {w}" for w in g.wrong),
        "Names joined to a product by a rule rather than by `config/products.yaml`:",
        table(
            ["Name", "Product", "How", "Confidence"],
            [[a, p, m, f"{c:.2f}"] for a, p, m, c in e.aliases],
        )
        if e.aliases
        else "None.",
        "## Stored evidence",
        f"{ev.valid} of {ev.checked} quotes ({pct(ev.valid, ev.checked)}) were found at the cited "
        f"lines of the saved file. {ev.no_file} more could not be checked, because the file is "
        "not kept.",
        "## Answers",
        _answers(e),
        "## Cost",
        cost_table(e.costs),
        "All calls recorded so far, including development. A role on the session outbox reports "
        "no tokens or cost; its tokens per call are estimated from the length of the text, at the "
        "characters per token measured on the other calls.",
    ]
    return "\n\n".join(p for p in parts if p) + "\n"


def _misses(misses: list[extraction.Miss]) -> str:
    groups: dict[tuple[str, str, str], list[extraction.Miss]] = defaultdict(list)
    for m in misses:
        groups[m.integration, m.field, m.kind].append(m)
    rows = []
    for (integration, field, kind), found in groups.items():
        items = [f"{m.item} ({m.at})" if m.at else m.item for m in found[:MISSES_SHOWN]]
        if len(found) > MISSES_SHOWN:
            items.append(f"and {len(found) - MISSES_SHOWN} more")
        rows.append([integration, field, kind, "; ".join(items)])
    return table(["Integration", "Fact", "Result", "Items"], rows) if rows else "Nothing."


def _answers(e: Evaluation) -> str:
    if not e.given or not e.citations:
        return "Not run yet. Run `atlas eval --answers`."
    c = e.citations
    mid, p95 = latency(e.given)
    wrong = [[v.id, v.question, v.why] for v in e.verdicts if not v.ok]
    return "\n\n".join(
        [
            f"Asked on {e.given.started_at:%Y-%m-%d %H:%M} UTC with `{e.given.model}`, each "
            "question in a new session. The answers are in `eval/answers.json`.",
            answers_table(e.verdicts),
            f"Citations: {c.valid} of {c.sources} source citations ({pct(c.valid, c.sources)}) "
            f"have their quote at the cited lines. Another {c.queries} cite a search in the run "
            f"trace, which has no file to check. {c.uncited} answers have no citation.",
            f"Time per answer: median {mid:.1f} s, 95th percentile {p95:.1f} s, on the machine "
            "that ran the evaluation.",
            "### Wrong answers",
            table(["Id", "Question", "Why"], wrong) if wrong else "None.",
        ]
    )
