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
RUN useradd --create-home --uid 10004 hlwt \
    && mkdir -p /data \
    && chown -R hlwt:hlwt /data /srv
USER hlwt

EXPOSE 8090

# Un solo worker: APScheduler vive dentro del proceso.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8090", "--workers", "1"]
