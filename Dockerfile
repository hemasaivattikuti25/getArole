# ==============================================================================
# getArole AI — Production Multi-Stage Hardened Dockerfile
# ==============================================================================
# Stage 1: Frontend static export builder (Node 20 Alpine)
# Stage 2: Python dependency wheel builder (Python 3.11 Slim Bookworm)
# Stage 3: Minimal non-root runtime container (UID 10001)
# ==============================================================================

# ── Stage 1: Frontend Build ───────────────────────────────────────────────────
FROM node:20-alpine AS frontend-builder

WORKDIR /frontend
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# ── Stage 2: Backend Dependencies Compiler ────────────────────────────────────
FROM python:3.11-slim-bookworm AS backend-builder

WORKDIR /build

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    curl \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .

RUN python -m pip install --upgrade pip && \
    pip install --prefix=/install -r requirements.txt

# ── Stage 3: Hardened Runtime Container ────────────────────────────────────────
FROM python:3.11-slim-bookworm AS runtime

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8000 \
    APP_ENV=production \
    PYTHONPATH="/app/backend:/app"

RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

COPY --from=backend-builder /install /usr/local

RUN groupadd -g 10001 appgroup && \
    useradd -u 10001 -g appgroup -s /sbin/nologin -M appuser

COPY --chown=appuser:appgroup backend/ ./backend/
COPY --chown=appuser:appgroup main.py .
COPY --from=frontend-builder --chown=appuser:appgroup /frontend/out ./frontend/out
COPY --chown=appuser:appgroup frontend/public ./frontend/public
RUN mkdir -p /app/data && chown -R appuser:appgroup /app/data

USER 10001:10001
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD curl -f http://localhost:8000/healthz || exit 1

CMD ["uvicorn", "app:app", "--app-dir", "/app/backend", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--proxy-headers", "--forwarded-allow-ips", "127.0.0.1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16"]
