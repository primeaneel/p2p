FROM python:3.15-slim

COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

WORKDIR /app

COPY pyproject.toml uv.lock .python-version ./
COPY _packages ./_packages
COPY _apps/api/pyproject.toml ./_apps/api/pyproject.toml

RUN uv sync --frozen --package api --no-dev --no-install-workspace

COPY _apps/api ./_apps/api

RUN uv sync --frozen --package api --no-dev

WORKDIR /app/_apps/api

EXPOSE 8000

CMD ["uv", "run", "--no-sync", "uvicorn", "p2p_api.main:app", "--host", "0.0.0.0", "--port", "8000"]
