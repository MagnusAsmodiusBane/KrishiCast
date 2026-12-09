"""FastAPI application.

The API is read-only and never loads the model or weather: ``krishicast publish``
writes forecasts to the database and the API serves them, so responses are fast
and the server fits in a small free-tier container.

Run: ``krishicast serve`` (docs at http://127.0.0.1:8000/docs).
"""

from __future__ import annotations

from collections.abc import Iterator

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session, sessionmaker

from krishicast import __version__
from krishicast.config import get_settings


def create_app(engine: Engine | None = None) -> FastAPI:
    from krishicast.api.routes import router
    from krishicast.db.session import make_engine

    app = FastAPI(
        title="KrishiCast API",
        version=__version__,
        description=(
            "District-level crop yield forecasts for India, updated through the season, "
            "with calibrated 80% ranges and the reasons behind each forecast."
        ),
    )
    app.state.engine = engine or make_engine()
    app.state.sessions = sessionmaker(bind=app.state.engine, expire_on_commit=False)
    app.add_middleware(GZipMiddleware, minimum_size=1000)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=get_settings().api_cors_origins,
        allow_methods=["GET"],
        allow_headers=["*"],
    )
    app.include_router(router)

    @app.get("/health", tags=["meta"])
    def health(request: Request) -> dict:
        try:
            with request.app.state.engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            ok = True
        except Exception:  # report, don't crash: health checks must always answer
            ok = False
        return {"status": "ok" if ok else "degraded", "database": ok}

    return app


def get_session(request: Request) -> Iterator[Session]:
    with request.app.state.sessions() as session:
        yield session


SessionDep = Depends(get_session)


def __getattr__(name: str):
    # `uvicorn krishicast.api.app:app` builds the app on first access, so importing
    # this module (e.g. in tests) does not connect to the configured database.
    if name == "app":
        globals()["app"] = create_app()
        return globals()["app"]
    raise AttributeError(name)
