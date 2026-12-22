"""Process settings from the environment and `.env`."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from pydantic import Field
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    database_url: str = "postgresql+psycopg://atlas:atlas@localhost:5433/atlas"
    agent_database_url: str = Field(
        "postgresql+psycopg://atlas_agent:atlas_agent@localhost:5433/atlas",
        validation_alias="ATLAS_AGENT_DATABASE_URL",
    )
    config_dir: Path = Field(Path("config"), validation_alias="ATLAS_CONFIG_DIR")
    data_dir: Path = Field(Path("data"), validation_alias="ATLAS_DATA_DIR")
    agent_role: Literal["agent", "agent_local"] = Field(
        "agent", validation_alias="ATLAS_AGENT_ROLE"
    )
    extract_role: Literal["extract", "extract_local", "extract_session"] = Field(
        "extract", validation_alias="ATLAS_EXTRACT_ROLE"
    )
    licence_role: Literal["licence", "licence_session"] = Field(
        "licence", validation_alias="ATLAS_LICENCE_ROLE"
    )
    log_level: str = "INFO"


@lru_cache
def get_settings() -> Settings:
    # Provider keys must reach os.environ too, because the LLM library reads them there.
    load_dotenv(".env")
    return Settings()
