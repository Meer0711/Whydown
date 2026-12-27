FROM node:22-slim AS web
WORKDIR /web
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.13-slim
WORKDIR /app
COPY backend/pyproject.toml ./
COPY backend/whydown ./whydown
RUN pip install --no-cache-dir .
COPY --from=web /web/dist ./site
RUN useradd --system --uid 10001 whydown && mkdir /data && chown whydown /data
USER 10001
ENV WHYDOWN_DATABASE_URL=sqlite+aiosqlite:////data/whydown.db WHYDOWN_SITE_DIR=/app/site
EXPOSE 8000
HEALTHCHECK CMD python -c "import urllib.request as u; u.urlopen('http://localhost:8000/healthz')"
CMD ["uvicorn", "whydown.main:app", "--host", "0.0.0.0", "--port", "8000", "--timeout-keep-alive", "75", "--timeout-graceful-shutdown", "10"]
