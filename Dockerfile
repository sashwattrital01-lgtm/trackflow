FROM node:24-bookworm-slim AS frontend
WORKDIR /client
COPY package*.json ./
RUN npm ci --ignore-scripts --no-fund --no-audit
COPY tsconfig.json vite.config.ts index.html ./
COPY web ./web
RUN npm run build

FROM python:3.11-slim
COPY --from=ghcr.io/astral-sh/uv:0.13.7 /uv /usr/local/bin/uv
WORKDIR /app
ENV PATH="/app/.venv/bin:$PATH" PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=2
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 && apt-get clean && useradd --create-home --uid 10001 analyst
COPY pyproject.toml uv.lock README.md CONTEXT.md ./
RUN uv sync --no-dev --no-cache --frozen --no-install-project
COPY src ./src
RUN uv sync --frozen --no-dev --no-cache
COPY data/catalog.parquet ./data/catalog.parquet
COPY data/genres.parquet ./data/genres.parquet
COPY data/manifest.json ./data/manifest.json
COPY data/evidence.json ./data/evidence.json
COPY serve.py ./
COPY --from=frontend /client/dist ./dist
USER analyst
EXPOSE 8000
HEALTHCHECK --interval=5s --timeout=5s --retries=20 CMD ["python","-c","from urllib.request import urlopen; urlopen('http://127.0.0.1:8000/health', timeout=4)"]
CMD ["uvicorn","serve:app","--host","0.0.0.0","--port","8000"]
