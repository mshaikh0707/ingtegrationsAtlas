from alembic import context
from atlas.settings import get_settings
from sqlalchemy import create_engine, pool

# Tests pass their own URL; everything else uses DATABASE_URL.
url = context.config.attributes.get("url") or get_settings().database_url

if context.is_offline_mode():
    context.configure(url=url, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    engine = create_engine(url, poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(connection=connection)
        with context.begin_transaction():
            context.run_migrations()
