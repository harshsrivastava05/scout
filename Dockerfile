# One image serves the API and the web UI (Render, deploy/compose.yaml, or `docker run`).

# 1. Build the React app. The output is plain files, so this stage runs natively even
#    when building for another CPU (docker buildx build --platform linux/arm64).
FROM --platform=$BUILDPLATFORM node:22-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

# 2. The Python app, with the built UI next to it (scout/api.py serves web/dist).
FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:$PATH" \
    PYTHONUNBUFFERED=1
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY scout/ scout/
COPY --from=web /web/dist web/dist
RUN useradd --create-home scout
USER scout
EXPOSE 8000
# Render sets PORT; locally it defaults to 8000.
CMD ["sh", "-c", "uvicorn scout.api:app --host 0.0.0.0 --port ${PORT:-8000}"]
