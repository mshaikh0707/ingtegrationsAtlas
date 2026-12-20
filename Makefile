.PHONY: setup up migrate check test-all serve web

setup:
	uv sync
	npm ci --prefix frontend

up:
	docker compose up -d --wait db

migrate:
	uv run alembic upgrade head

check:
	uv run ruff check .
	uv run ruff format --check .
	uv run pytest -m "not network and not llm"

test-all:
	uv run pytest

serve:
	uv run atlas serve

web:
	npm run dev --prefix frontend
