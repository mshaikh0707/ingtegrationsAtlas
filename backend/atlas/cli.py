"""The `atlas` command line."""

import logging

import typer

from atlas.config.loader import ConfigError, get_config
from atlas.settings import get_settings

app = typer.Typer(no_args_is_help=True, pretty_exceptions_show_locals=False)
config_app = typer.Typer(no_args_is_help=True, help="Config files")
db_app = typer.Typer(no_args_is_help=True, help="Database")
llm_app = typer.Typer(no_args_is_help=True, help="Models")
profile_app = typer.Typer(no_args_is_help=True, help="Source profiles")
products_app = typer.Typer(no_args_is_help=True, help="Products")
app.add_typer(config_app, name="config")
app.add_typer(db_app, name="db")
app.add_typer(llm_app, name="llm")
app.add_typer(profile_app, name="profile")
app.add_typer(products_app, name="products")
extract_app = typer.Typer(no_args_is_help=True, help="Answers for an offline extraction model")
app.add_typer(extract_app, name="extract")


@app.callback()
def main() -> None:
    """IntegrationAtlas."""
    logging.basicConfig(level=get_settings().log_level)
    for noisy in ("httpx", "LiteLLM"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


@config_app.command("check")
def config_check() -> None:
    """Validate every config file."""
    try:
        cfg = get_config()
    except ConfigError as e:
        typer.echo(str(e), err=True)
        raise typer.Exit(1) from None
    for p in cfg.profiles.values():
        if p.fetch.mode == "http_docs" and not p.fetch.urls:
            typer.echo(f"warning: {p.id} has no URLs yet")
    typer.echo(f"ok: {len(cfg.profiles)} profiles, {len(cfg.products.focus)} focus products")


@db_app.command("upgrade")
def db_upgrade() -> None:
    """Apply all migrations."""
    from alembic import command
    from alembic.config import Config

    command.upgrade(Config("alembic.ini"), "head")


@llm_app.command("smoke")
def llm_smoke(
    model: str = typer.Option(None, help="Test this model instead of the configured ones"),
    tool_mode: str = typer.Option(None, help="native or json_actions, with --model"),
) -> None:
    """Check JSON output and tool calling on the configured models."""
    from atlas.llm.smoke import smoke

    problems = smoke(get_config().models, model, tool_mode)
    for check in ("json", "tools"):
        typer.echo(f"{check}: {problems.get(check, 'ok')}")
    if problems:
        raise typer.Exit(1)


@app.command("ingest")
def ingest_command(
    source: list[str] = typer.Option(None, help="Source id; repeat for several. Default: all"),
    reextract: bool = typer.Option(False, help="Read unchanged integrations again"),
    limit: int = typer.Option(
        None, help="At most N per source: indexed ones first, then focus products"
    ),
    selected: bool = typer.Option(False, help="Only the integrations chosen for a deep read"),
    offline: bool = typer.Option(False, help="Read what was fetched before; no network"),
    unit: list[str] = typer.Option(
        None,
        help="Only this integration, as SOURCE:KEY (source id, then its folder); repeat",
    ),
    deep: bool = typer.Option(False, help="With --unit: also choose them for a deep read"),
    list_only: bool = typer.Option(
        False, help="Download and list what the sources offer, but read nothing"
    ),
) -> None:
    """Fetch the sources and store what is new or changed, then compute priorities."""
    from atlas.ingest.pipeline import IngestBusy, ingest

    try:
        summary = ingest(
            source or None,
            reextract=reextract,
            limit=limit,
            selected_only=selected,
            offline=offline,
            units=unit or None,
            deep=deep,
            list_only=list_only,
        )
    except (IngestBusy, ValueError) as e:
        typer.echo(str(e), err=True)
        raise typer.Exit(1) from None
    for name, counts in summary.sources.items():
        typer.echo(f"{name}: " + ", ".join(f"{k} {v}" for k, v in counts.items()))
    typer.echo(f"{summary.run_id}: " + ", ".join(f"{k} {v}" for k, v in summary.counts.items()))
    if summary.counts.get("failed_sources"):
        raise typer.Exit(1)


@app.command("available")
def available_command(
    source: str,
    search: str = typer.Option("", help="Only names or folders containing this"),
) -> None:
    """List the integrations in a source's saved files, as SOURCE:KEY for `ingest --unit`."""
    from atlas.ingest.available import catalogue

    profile = get_config().profiles.get(source)
    if profile is None:
        raise typer.BadParameter(f"no profile named {source}")
    listed = catalogue(profile, get_settings().data_dir)
    if listed.fetched_at is None:
        typer.echo(f"Nothing is saved. Run: atlas ingest --list-only --source {source}", err=True)
        raise typer.Exit(1)
    words = search.lower()
    for u in listed.units:
        if words in u.name.lower() or words in u.unit_key.lower():
            typer.echo(f"{source}:{u.unit_key}\t{u.name}")


@app.command("derive")
def derive_command() -> None:
    """Read the saved licence pages, then compute the priority of every product's use cases."""
    from atlas.config.loader import get_config
    from atlas.derive import priority
    from atlas.ingest.pipeline import read_licences
    from atlas.store.db import writer_engine

    cfg = get_config()
    for profile in cfg.profiles.values():
        if profile.fetch.urls_from == "licensing":
            counts = read_licences(cfg, profile)
            typer.echo("licences: " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items())))
    from atlas.ingest import licensing

    with writer_engine().begin() as c:
        typer.echo(
            f"connector docs: {licensing.from_connector_docs(c, cfg)['licence_connector_doc']}"
        )
        counts = priority.derive(c, cfg.priority)
    typer.echo("priorities: " + ", ".join(f"{k} {v}" for k, v in counts.items()))


@profile_app.command("test")
def profile_test(
    source: str,
    sample: int = typer.Option(3, help="How many integrations to read"),
    unit: str = typer.Option(None, help="Read only this integration (its unit key)"),
) -> None:
    """Show what a profile extracts, with evidence. Stores nothing."""
    from atlas.ingest.discover import discover
    from atlas.ingest.fetch import fetch
    from atlas.ingest.pipeline import extract

    profile = get_config().profiles.get(source)
    if profile is None:
        raise typer.BadParameter(f"no profile named {source}")
    units = discover(profile, fetch(profile, get_settings().data_dir))
    typer.echo(f"{len(units)} integrations found")
    step = max(1, len(units) // sample)
    chosen = [u for u in units if u.unit_key == unit] if unit else units[::step][:sample]
    for u in chosen:
        rec = extract(profile, u)
        typer.echo(f"\n== {u.unit_key}")
        for field, s in rec.scalars.items():
            typer.echo(f"  {field}: {str(s.value)[:90]}  [{s.via} {s.ev.path}:{s.ev.line_start}]")
        typer.echo(f"  product hints: {rec.product_hints}")
        for title, items in (
            ("use cases", [(x.raw_name, x.ev) for x in rec.use_cases]),
            ("endpoints", [(f"{x.method} {x.url_or_path}", x.ev) for x in rec.endpoints]),
            (
                "field mappings",
                [(f"{x.source_field} -> {x.target_field}", x.ev) for x in rec.field_mappings],
            ),
            ("changelog", [(f"{x.version} {x.date or ''}", x.ev) for x in rec.changelog]),
        ):
            typer.echo(f"  {title}: {len(items)}")
            for label, ev in items[:5]:
                typer.echo(f"    {label[:80]}  [{ev.path}:{ev.line_start}-{ev.line_end}]")


@products_app.command("review")
def products_review(
    method: str = typer.Option(None, help="fuzzy, llm or pending"),
) -> None:
    """List product merges and undecided names."""
    from atlas.ingest.normalise.products import review
    from atlas.store.db import writer_engine

    with writer_engine().connect() as c:
        for r in review(c, get_config().products, method):
            maybe = f"  maybe: {', '.join(r['maybe'])}" if r["maybe"] else ""
            typer.echo(f"{r['method']:8} {r['alias']} -> {r['product']}{maybe}")


@extract_app.command("pending")
def extract_pending() -> None:
    """List requests in the outbox that have no answer yet."""
    from atlas.llm import outbox

    waiting = outbox.pending()
    for r in waiting:
        user = next((m["content"] for m in r["messages"] if m["role"] == "user"), "")
        about = next((x for x in user.splitlines() if x.startswith("INTEGRATION:")), "")
        typer.echo(f"{r['id']}  {r['role']}  {about.removeprefix('INTEGRATION: ')}")
    typer.echo(f"{len(waiting)} waiting in {outbox.folder()}")


@extract_app.command("answers")
def extract_answers() -> None:
    """Check the written answers against their schema and store them for the next ingest."""
    from atlas.ingest.licensing import LicenceOutput
    from atlas.ingest.prompts import ExtractionOutput
    from atlas.llm import outbox

    stored, problems = outbox.store(
        {"ExtractionOutput": ExtractionOutput, "LicenceOutput": LicenceOutput}
    )
    for p in problems:
        typer.echo(p, err=True)
    typer.echo(f"{len(stored)} answers stored; run `atlas ingest --selected` to use them")
    if problems:
        raise typer.Exit(1)


@app.command("ask")
def ask_command(question: str) -> None:
    """Answer a question from the indexed integrations, with sources."""
    from atlas.agent.loop import ask
    from atlas.llm.gateway import LLMUnavailable

    try:
        result = ask(question)
    except LLMUnavailable as e:
        typer.echo(f"{e} Details: run {e.run_id}, and the log above.", err=True)
        raise typer.Exit(1) from None
    typer.echo(f"\n{result.answer}\n")
    for c in result.citations:
        if c.kind == "query":
            typer.echo(f"[{c.id}] {c.title}: {c.quote}")
        else:
            typer.echo(f"[{c.id}] {c.title} ({c.platform})\n    {c.url}")
    u = result.usage
    typer.echo(
        f"\n{result.run_id}: {u.input_tokens} in, {u.output_tokens} out, "
        f"${u.cost_usd:.4f}, {u.latency_ms / 1000:.1f} s"
    )


@app.command("eval")
def eval_command(
    extraction: bool = typer.Option(False, help="Show extraction and product grouping scores"),
    answers: bool = typer.Option(False, help="Ask every question again (calls the model)"),
    cost: bool = typer.Option(False, help="Show model calls, tokens and cost"),
) -> None:
    """Compare the index and the answers with the labels in eval/, and write eval/report.md.

    With no option, runs everything. Without --answers, the last saved answers are scored.
    """
    from atlas.eval import report
    from atlas.eval.gold import GoldError

    everything = not (extraction or answers or cost)
    try:
        e = report.evaluate(ask_questions=answers or everything)
    except GoldError as err:
        typer.echo(str(err), err=True)
        raise typer.Exit(1) from None
    if extraction or everything:
        typer.echo(report.extraction_table(e.extraction) + "\n")
        typer.echo(f"Products grouped as labelled: {e.grouping.exact}/{e.grouping.names}")
        typer.echo(f"Evidence quotes found: {e.evidence.valid}/{e.evidence.checked}\n")
    if e.given and e.citations and (answers or everything):
        typer.echo(report.answers_table(e.verdicts) + "\n")
        typer.echo(f"Citations valid: {e.citations.valid}/{e.citations.sources}")
        typer.echo("Median {:.1f} s, 95th percentile {:.1f} s\n".format(*report.latency(e.given)))
    if cost or everything:
        typer.echo(report.cost_table(e.costs) + "\n")
    path = report.EVAL_DIR / "report.md"
    path.write_text(report.render(e), encoding="utf-8")
    typer.echo(f"Wrote {path.as_posix()}")


@app.command()
def serve(port: int = 8010, host: str = "127.0.0.1") -> None:
    """Run the API."""
    import uvicorn

    uvicorn.run("atlas.api.app:app", host=host, port=port)
