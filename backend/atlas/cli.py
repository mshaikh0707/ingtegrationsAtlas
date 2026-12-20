"""The `atlas` command line."""

import logging

import typer

from atlas.config.loader import ConfigError, get_config
from atlas.settings import get_settings

app = typer.Typer(no_args_is_help=True, pretty_exceptions_show_locals=False)
config_app = typer.Typer(no_args_is_help=True, help="Config files")
db_app = typer.Typer(no_args_is_help=True, help="Database")
llm_app = typer.Typer(no_args_is_help=True, help="Models")
app.add_typer(config_app, name="config")
app.add_typer(db_app, name="db")
app.add_typer(llm_app, name="llm")


@app.callback()
def main() -> None:
    """IntegrationAtlas."""
    logging.basicConfig(level=get_settings().log_level)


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


@app.command()
def serve(port: int = 8010, host: str = "127.0.0.1") -> None:
    """Run the API."""
    import uvicorn

    uvicorn.run("atlas.api.app:app", host=host, port=port)
