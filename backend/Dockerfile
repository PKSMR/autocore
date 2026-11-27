FROM node:22-alpine AS frontend-builder

WORKDIR /frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend ./
RUN npm run build

FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    AUTOCORE_HOST=0.0.0.0 \
    AUTOCORE_PORT=8000 \
    AUTOCORE_DATABASE_URL=sqlite:////app/data/autocore.db \
    AUTOCORE_STT_CACHE_DIR=/app/models/whisper \
    AUTOCORE_LLM_MODEL_PATH=/app/models/llm/LFM3-1.7B-Q4_K_M.gguf

WORKDIR /app

RUN groupadd --system autocore && useradd --system --gid autocore --create-home autocore

COPY backend/requirements.txt /app/backend/requirements.txt
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir -r /app/backend/requirements.txt

COPY backend /app/backend
COPY --from=frontend-builder /frontend/dist /app/frontend/dist

RUN mkdir -p /app/data /app/models/whisper /app/models/llm && \
    chown -R autocore:autocore /app

USER autocore
WORKDIR /app/backend

EXPOSE 8000

HEALTHCHECK --interval=15s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/v1/ready', timeout=3)"

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
