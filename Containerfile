# syntax=docker/dockerfile:1
# Compatible con Apple `container` en macOS (arm64), Docker y Podman.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy \
    PATH="/app/.venv/bin:$PATH"

COPY --from=ghcr.io/astral-sh/uv:0.7.12 /uv /usr/local/bin/uv

WORKDIR /app

COPY pyproject.toml uv.lock README.md ./
COPY src ./src
COPY ejemplos ./ejemplos

RUN uv sync --frozen --no-dev && \
    useradd --create-home --uid 10001 rata && \
    mkdir -p /datos /salida /cache && \
    chown -R rata:rata /app /datos /salida /cache

USER rata

ENTRYPOINT ["rata-electrica"]
CMD ["--help"]
