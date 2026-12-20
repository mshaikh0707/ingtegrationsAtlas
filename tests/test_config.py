import shutil
from pathlib import Path

import pytest
import yaml
from atlas.cli import app
from atlas.config.loader import ConfigError, load_all, profile_hash
from typer.testing import CliRunner

CONFIG = Path(__file__).parents[1] / "config"


@pytest.fixture
def config_copy(tmp_path):
    shutil.copytree(CONFIG, tmp_path / "config")
    return tmp_path / "config"


def edit(path: Path, change) -> None:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    change(data)
    path.write_text(yaml.safe_dump(data), encoding="utf-8")


def test_real_config_loads():
    cfg = load_all(CONFIG)
    assert len(cfg.profiles) == 7
    assert len(cfg.products.focus) == 20
    assert cfg.models.embeddings.dim == 384


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda d: d["fetch"].pop("mode"), "fetch.mode: Field required"),
        (lambda d: d["fetch"].pop("repo"), "mode git needs 'repo'"),
        (lambda d: d["rules"]["use_cases"][0].update(type="nope"), "taxonomy type 'nope'"),
        (lambda d: d["rules"]["name"][0].update(role="nope"), "role 'nope' is not defined"),
        (lambda d: d["rules"]["name"][0].update(jmespath="a[["), "bad jmespath"),
        (lambda d: d["rules"]["name"][0].update(regex="x"), "exactly one of"),
        (lambda d: d["rules"]["name"][0].update(kql=True, regex="x"), "exactly one of"),
        (lambda d: d.update(field_noise="("), "field_noise: bad regex"),
        (lambda d: d["rules"].update(colour=[]), "rules.colour: unknown field"),
        (lambda d: d.update(id="other"), "must match the file name"),
        (lambda d: d.update(typo=1), "typo: Extra inputs"),
    ],
)
def test_invalid_profile_is_rejected(config_copy, change, message):
    edit(config_copy / "sources" / "elastic.yaml", change)
    with pytest.raises(ConfigError, match=r"sources/elastic\.yaml") as e:
        load_all(config_copy)
    assert message in str(e.value)


def test_schema_field_lists(config_copy):
    schemas = load_all(config_copy).schemas
    assert {"user.id", "@timestamp"} <= schemas["ECS"] and "okta.actor.id" not in schemas["ECS"]
    assert "ActorUserId" in schemas["ASIM"] and not any("#" in f for f in schemas["ASIM"])
    (config_copy / "schemas" / "Nope.txt").write_text("a\n")
    with pytest.raises(ConfigError, match="'Nope' is not in the taxonomy's schemas"):
        load_all(config_copy)


def test_every_problem_is_reported_at_once(config_copy):
    edit(config_copy / "priority.yaml", lambda d: d["weights"].update(depth=0.9))
    edit(config_copy / "sources" / "elastic.yaml", lambda d: d.update(typo=1))
    with pytest.raises(ConfigError) as e:
        load_all(config_copy)
    assert "priority.yaml" in str(e.value) and "elastic.yaml" in str(e.value)


def test_profile_hash_follows_content():
    p = load_all(CONFIG).profiles["elastic"]
    assert profile_hash(p) == profile_hash(p.model_copy(deep=True))
    assert profile_hash(p) != profile_hash(p.model_copy(update={"platform": "X"}))


def test_config_check_command():
    result = CliRunner().invoke(app, ["config", "check"])
    assert result.exit_code == 0, result.output
