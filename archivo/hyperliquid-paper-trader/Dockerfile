FROM python:3.11-slim

# curl: lo usa el healthcheck del compose. Sin esto el contenedor queda
# "unhealthy" para siempre aunque la app ande perfecto.
RUN apt-get update \
    && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/*

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /srv

# Las dependencias primero y en su propia capa: cambiar código de la app no
# invalida la capa de pip, que es la lenta de reconstruir.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app/ ./app/

# No corre como root. El volumen de /data se monta desde el host, así que el
# uid tiene que poder escribirlo (mismo patrón que hyperliquid-monitor).
RUN useradd --create-home --uid 10002 hlpt \
    && mkdir -p /data \
    && chown -R hlpt:hlpt /data /srv
USER hlpt

# Documentación del puerto: con network_mode host (ver docker-compose.yml)
# esto no publica nada por sí solo, el bind real lo hace uvicorn más abajo.
EXPOSE 8089

# --host 127.0.0.1 explícito y a propósito: bajo network_mode host, 0.0.0.0
# expondría el dashboard en toda la LAN de la VM. Un solo worker porque
# APScheduler vive dentro del proceso (dos workers duplicarían el scheduler).
CMD ["uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8089", "--workers", "1"]
