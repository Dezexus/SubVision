FROM node:24-alpine AS frontend-builder
WORKDIR /frontend
COPY frontend/package.json frontend/package-lock.json* ./
RUN --mount=type=cache,target=/root/.npm npm install --silent
COPY frontend .
ENV VITE_API_URL=""
RUN npm run build

FROM python:3.12-slim-bookworm AS python-base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
# eatmydata skips the fsync after every package. A layer does not need it, and on
# a hard disk it makes this step several times slower.
# Debian's ffmpeg has NVENC; procps provides pgrep for the worker healthcheck.
RUN apt-get update && apt-get install -y --no-install-recommends eatmydata \
    && eatmydata apt-get install -y --no-install-recommends \
    ffmpeg \
    libgl1 \
    libglib2.0-0 \
    libgomp1 \
    procps \
    tzdata \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir uv==0.13.13
ENV UV_PROJECT_ENVIRONMENT=/opt/venv UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never UV_HTTP_TIMEOUT=600
ENV PATH="/opt/venv/bin:$PATH"
WORKDIR /app/backend
COPY backend/pyproject.toml backend/uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv eatmydata uv sync --frozen --no-dev

FROM python-base AS api
COPY backend .
RUN mkdir -p uploads
EXPOSE 8000
CMD ["uvicorn", "subvision.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]

# The API environment plus Paddle. Every CUDA library comes from PyPI as a Paddle
# dependency; the driver libraries are mounted by the NVIDIA runtime.
FROM python-base AS worker
RUN --mount=type=cache,target=/root/.cache/uv eatmydata uv sync --frozen --no-dev --extra worker \
    && ls -d /opt/venv/lib/python3.12/site-packages/nvidia/*/lib > /etc/ld.so.conf.d/nvidia-pip.conf \
    && ldconfig
COPY backend .
RUN mkdir -p uploads
# Fails the build if the CUDA libraries do not fit an RTX 50xx (sm_120).
RUN python docker_check.py
CMD ["arq", "subvision.worker.WorkerSettings"]

FROM nginx:alpine AS web
COPY nginx.conf /etc/nginx/nginx.conf
COPY --from=frontend-builder /frontend/dist /app/frontend_dist
RUN mkdir -p /app/backend/uploads
EXPOSE 7860
