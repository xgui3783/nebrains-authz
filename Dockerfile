# syntax=docker/dockerfile:1

FROM ghcr.io/astral-sh/uv:python3.13-bookworm-slim AS builder

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=0

WORKDIR /app

# Install dependencies first (cached unless the lockfile changes).
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    uv sync --locked --no-install-project --no-dev --extra otel

# Then install the project itself.
COPY . /app
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --extra otel


FROM python:3.13-slim-bookworm

# Run as a non-root user.
RUN useradd --create-home --uid 10001 app
WORKDIR /app

COPY --from=builder --chown=app:app /app /app
ENV PATH="/app/.venv/bin:$PATH"

USER app
EXPOSE 8000

# OpenTelemetry defaults. Point the exporter at a collector by setting
# OTEL_EXPORTER_OTLP_ENDPOINT at runtime (e.g. http://otel-collector:4317).
# Set OTEL_SDK_DISABLED=true to turn instrumentation off entirely.
ENV OTEL_SERVICE_NAME=nebrains-authz \
    OTEL_TRACES_EXPORTER=otlp \
    OTEL_METRICS_EXPORTER=otlp \
    OTEL_LOGS_EXPORTER=otlp \
    OTEL_EXPORTER_OTLP_PROTOCOL=grpc

HEALTHCHECK --interval=30s --timeout=3s --start-period=5s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/healthz').status==200 else 1)"

# `opentelemetry-instrument` auto-instruments FastAPI and httpx, then execs uvicorn.
CMD ["opentelemetry-instrument", "uvicorn", "nebrains_authz.main:app", "--host", "0.0.0.0", "--port", "8000"]
