FROM python:3.11-slim

# curl: lo usa el healthcheck del compose.
RUN apt-get update \
    && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/*

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /srv

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app/ ./app/

# No corre como root. /data se monta desde el host.
RUN useradd --create-home --uid 10005 journal \
    && mkdir -p /data \
    && chown -R journal:journal /data /srv
USER journal

EXPOSE 8091

# Un solo worker: APScheduler vive dentro del proceso.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8091", "--workers", "1"]
