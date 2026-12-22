"""HTTP API (plan.md §7.5). `atlas serve` runs it on 127.0.0.1:8010."""

import logging
from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from atlas.api import (
    routes_ask,
    routes_brief,
    routes_data,
    routes_graph,
    routes_integrations,
    routes_products,
    routes_runs,
    routes_selection,
    routes_settings,
    routes_sources,
)
from atlas.llm.gateway import LLMUnavailable
from atlas.store.db import writer_engine

log = logging.getLogger(__name__)

app = FastAPI(title="IntegrationAtlas")


@app.middleware("http")
async def unexpected_errors(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    """A readable 500 that still passes through CORS, so the browser can show it."""
    try:
        return await call_next(request)
    except Exception:
        log.exception("%s %s failed", request.method, request.url.path)
        return JSONResponse(status_code=500, content={"detail": "Internal error; see the log."})


# Added last, so it is the outermost layer and every response gets its headers.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(LLMUnavailable)
def model_unavailable(request: Request, e: LLMUnavailable) -> JSONResponse:
    return JSONResponse(status_code=503, content={"detail": str(e), "run_id": e.run_id})


app.include_router(routes_ask.router)
app.include_router(routes_brief.router)
app.include_router(routes_data.router)
app.include_router(routes_graph.router)
app.include_router(routes_integrations.router)
app.include_router(routes_products.router)
app.include_router(routes_runs.router)
app.include_router(routes_selection.router)
app.include_router(routes_settings.router)
app.include_router(routes_sources.router)


@app.get("/health")
def health() -> dict:
    try:
        with writer_engine().connect() as c:
            c.execute(text("SELECT 1"))
        db = True
    except SQLAlchemyError:
        log.exception("database health check failed")
        db = False
    return {"status": "ok", "db": db}
