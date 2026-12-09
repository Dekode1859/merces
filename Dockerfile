FROM node:24.12.0-slim AS frontend

WORKDIR /build
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/index.html frontend/vite.config.ts frontend/development-auth.ts frontend/tsconfig*.json ./
COPY frontend/public ./public
COPY frontend/src ./src
RUN APP_MODE=local npm run build

FROM python:3.13-slim

RUN pip install --no-cache-dir uv==0.12.5
WORKDIR /app
ENV UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    APP_MODE=local \
    LOCAL_DATABASE_PATH=/data/merces.sqlite3

COPY backend/pyproject.toml backend/uv.lock backend/.python-version ./
RUN uv sync --locked --no-dev
COPY backend/app ./app
COPY --from=frontend /build/dist ./web
COPY LICENSE ./

RUN useradd --uid 10001 --no-create-home app && install -d -o app -g app /data
USER app
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=5s --start-period=10s \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/v1/me', timeout=3)"
CMD ["python", "-m", "uvicorn", "app.local_web:create_local_web", "--factory", "--host", "0.0.0.0", "--port", "8000", "--no-proxy-headers", "--no-server-header"]
