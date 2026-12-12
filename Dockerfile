# NEB Tutor API for Cloudflare Containers
FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PORT=8080

WORKDIR /app

# System libs for pymupdf / numpy wheels
RUN apt-get update && apt-get install -y --no-install-recommends \
    libglib2.0-0 \
    libgomp1 \
    && rm -rf /var/lib/apt/lists/*

COPY backend/requirements.txt /app/backend/requirements.txt
RUN pip install --upgrade pip && pip install -r /app/backend/requirements.txt

COPY backend /app/backend
COPY curriculum /app/curriculum

WORKDIR /app/backend
RUN mkdir -p data/uploads data/backups data/faiss

# Cloudflare Containers expect the process on 10.0.0.1:8080
EXPOSE 8080
CMD ["uvicorn", "app.main:app", "--host", "10.0.0.1", "--port", "8080"]
