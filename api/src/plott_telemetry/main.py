import json
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from time import perf_counter
from typing import Annotated, Any

import uvicorn
from fastapi import Depends, FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, TimeoutError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from starlette.middleware.base import RequestResponseEndpoint
from starlette.routing import Route

from plott_telemetry.auth import SessionLogin
from plott_telemetry.auth import router as auth_router
from plott_telemetry.config import Settings
from plott_telemetry.db.engine import create_engine, get_session
from plott_telemetry.ingest.router import router as ingest_router
from plott_telemetry.mcp.server import AdminMcpTransport, build_mcp
from plott_telemetry.stats.router import router as stats_router

logger = logging.getLogger("plott_telemetry.request")
HTTP_METHODS = frozenset(
    {"GET", "HEAD", "POST", "PUT", "DELETE", "CONNECT", "OPTIONS", "TRACE", "PATCH"}
)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings if settings is not None else Settings()
    # Request logs must not depend on the MCP SDK configuring the root logger.
    logging.basicConfig(level=settings.log_level, format="%(message)s")

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        engine = create_engine(settings)
        app.state.engine = engine
        app.state.sessions = async_sessionmaker(engine, expire_on_commit=False)
        try:
            async with mcp.session_manager.run():
                yield
        finally:
            await engine.dispose()

    app = FastAPI(lifespan=lifespan, openapi_url=None)
    app.state.settings = settings
    app.include_router(ingest_router)
    app.include_router(auth_router)
    app.include_router(stats_router)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
    )

    mcp = build_mcp(app, settings)
    mcp_transport = AdminMcpTransport(mcp.streamable_http_app(), settings)
    app.router.routes.extend(
        [
            Route("/mcp", mcp_transport, name="mcp", include_in_schema=False),
            Route("/mcp/", mcp_transport, name="mcp_slash", include_in_schema=False),
        ]
    )

    @app.middleware("http")
    async def log_request(request: Request, call_next: RequestResponseEndpoint) -> Response:
        started = perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            return response
        finally:
            route = getattr(request.scope.get("route"), "path", "unmatched")
            # Unlike FastAPI routes, Starlette's plain Route does not record itself in the scope.
            if request.scope.get("endpoint") is mcp_transport:
                route = "/mcp"
            logger.info(
                json.dumps(
                    {
                        "event": "request",
                        "method": request.method if request.method in HTTP_METHODS else "OTHER",
                        "route": route,
                        "status": status,
                        "duration_ms": round((perf_counter() - started) * 1000, 2),
                    }
                )
            )

    @app.get("/healthz", operation_id="get_healthz")
    async def healthz(
        response: Response, session: Annotated[AsyncSession, Depends(get_session)]
    ) -> dict[str, str]:
        try:
            await session.execute(text("SELECT 1"))
        except (DBAPIError, TimeoutError):
            response.status_code = 503
            return {"status": "unavailable"}
        return {"status": "ok"}

    generate_openapi = app.openapi

    def openapi() -> dict[str, Any]:
        schema = generate_openapi()
        # FastAPI cannot infer the request schema from the streamed login body.
        schema["components"]["schemas"]["SessionLogin"] = SessionLogin.model_json_schema()
        return schema

    app.openapi = openapi
    return app


app = create_app()

if __name__ == "__main__":
    uvicorn.run(app, port=app.state.settings.port, access_log=False, ws="none")
