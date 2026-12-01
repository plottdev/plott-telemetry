import json
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from time import perf_counter
from typing import Annotated

import uvicorn
from fastapi import Depends, FastAPI, Request, Response
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, TimeoutError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from starlette.middleware.base import RequestResponseEndpoint

from plott_telemetry.config import Settings
from plott_telemetry.db.engine import create_engine, get_session
from plott_telemetry.ingest.router import router as ingest_router

logger = logging.getLogger("plott_telemetry.request")
HTTP_METHODS = frozenset(
    {"GET", "HEAD", "POST", "PUT", "DELETE", "CONNECT", "OPTIONS", "TRACE", "PATCH"}
)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings if settings is not None else Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        engine = create_engine(settings)
        app.state.engine = engine
        app.state.sessions = async_sessionmaker(engine, expire_on_commit=False)
        try:
            yield
        finally:
            await engine.dispose()

    app = FastAPI(lifespan=lifespan, openapi_url=None)
    app.state.settings = settings
    app.include_router(ingest_router)

    @app.middleware("http")
    async def log_request(request: Request, call_next: RequestResponseEndpoint) -> Response:
        started = perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            return response
        finally:
            logger.info(
                json.dumps(
                    {
                        "event": "request",
                        "method": request.method if request.method in HTTP_METHODS else "OTHER",
                        "route": getattr(request.scope.get("route"), "path", "unmatched"),
                        "status": status,
                        "duration_ms": round((perf_counter() - started) * 1000, 2),
                    }
                )
            )

    @app.get("/healthz")
    async def healthz(
        response: Response, session: Annotated[AsyncSession, Depends(get_session)]
    ) -> dict[str, str]:
        try:
            await session.execute(text("SELECT 1"))
        except (DBAPIError, TimeoutError):
            response.status_code = 503
            return {"status": "unavailable"}
        return {"status": "ok"}

    return app


app = create_app()

if __name__ == "__main__":
    logging.basicConfig(level=app.state.settings.log_level, format="%(message)s")
    uvicorn.run(app, port=app.state.settings.port, access_log=False, ws="none")
