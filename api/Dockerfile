FROM ghcr.io/astral-sh/uv:0.12.5 AS uv

FROM python:3.13-slim AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_PYTHON_DOWNLOADS=never
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY src ./src
RUN uv sync --frozen --no-dev

FROM python:3.13-slim
WORKDIR /app
ENV PATH="/app/.venv/bin:$PATH"

RUN useradd --create-home app
COPY --from=build /app/.venv ./.venv
COPY --from=build /app/src ./src
COPY alembic.ini ./
COPY migrations ./migrations

USER app
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=4s --start-period=10s \
    CMD python -c 'import sys, urllib.request; sys.exit(urllib.request.urlopen("http://127.0.0.1:" + sys.argv[1] + "/healthz", timeout=3).status != 200)' "${PORT:-8000}"
CMD exec uvicorn plott_telemetry.main:app --host 0.0.0.0 --port "${PORT:-8000}" --no-access-log --ws none
