"""HTTP API. Only /health exists so far; the other routes are task T26."""

import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from atlas.store.db import writer_engine

log = logging.getLogger(__name__)

app = FastAPI(title="IntegrationAtlas")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)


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
