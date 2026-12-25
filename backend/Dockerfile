# Build from the repo root: docker build -f backend/Dockerfile .
FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.11.28 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never PYTHONUNBUFFERED=1 PATH="/srv/backend/.venv/bin:$PATH"

WORKDIR /srv/backend
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev

COPY backend/ ./
COPY data/ /srv/data/

RUN useradd --system --no-create-home twiggy
USER twiggy

# Migrate on start: Render's free plan has no pre-deploy step, and there is only one instance.
# One worker: live order updates use an in-process hub.
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn app.asgi:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1 --timeout-graceful-shutdown 10 --proxy-headers --forwarded-allow-ips='*'"]
