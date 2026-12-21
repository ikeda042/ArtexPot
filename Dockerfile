FROM ghcr.io/astral-sh/uv:0.14.0@sha256:63f073253f2826c7776cfd6072c08003422c4ada0ed87c7edc734ad2358f2c7f AS uv
FROM python:3.14-slim-bookworm@sha256:b295aff0442bf828c71e01c8e6f4eab2076635fd84acc31099132efda6baffb7 AS base
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PATH="/app/.venv/bin:$PATH"

FROM base AS deps
COPY --from=uv /uv /bin/uv
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project --no-cache

FROM deps AS test
RUN uv sync --locked --no-install-project --no-cache
COPY artexpot/ artexpot/
COPY tests/ tests/
USER 10001:10001
CMD ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider"]

FROM base AS runtime
LABEL org.opencontainers.image.source="https://github.com/ikeda042/ArtexPot" \
      org.opencontainers.image.licenses="MIT"
COPY --from=deps /app/.venv /app/.venv
COPY artexpot/ artexpot/
USER 10001:10001
EXPOSE 8000
CMD ["uvicorn", "artexpot.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", \
     "--workers", "1", "--no-access-log", "--log-level", "error", "--no-server-header", \
     "--no-proxy-headers", "--ws", "none", "--limit-concurrency", "128", "--timeout-keep-alive", "5"]
