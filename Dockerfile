FROM node:22-alpine AS ui
WORKDIR /ui
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-fund --no-audit
COPY frontend/ ./
RUN npm run build

FROM python:3.13-slim
WORKDIR /app
COPY backend/ backend/
RUN pip install --no-cache-dir -e backend && useradd --uid 10001 falcon && mkdir data && chown falcon data
COPY --from=ui /ui/dist frontend/dist
USER falcon
ENV FALCON_HOST=0.0.0.0 PYTHONUNBUFFERED=1
HEALTHCHECK --interval=30s --timeout=5s CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:8787/api/health', timeout=4)"]
CMD ["falcon", "serve"]
