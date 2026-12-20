"""Database engines: one that writes, and a read-only one for the agent."""

from functools import lru_cache

from sqlalchemy import Engine, create_engine

from atlas.settings import get_settings


@lru_cache
def writer_engine() -> Engine:
    return create_engine(get_settings().database_url, pool_pre_ping=True)


@lru_cache
def agent_engine() -> Engine:
    return create_engine(get_settings().agent_database_url, pool_pre_ping=True)
