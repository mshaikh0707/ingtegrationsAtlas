FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/*
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY backend ./backend
COPY migrations ./migrations
COPY config ./config
COPY alembic.ini ./
RUN uv sync --frozen --no-dev
CMD ["sh", "-c", "uv run --no-sync alembic upgrade head && uv run --no-sync atlas serve --host 0.0.0.0"]
