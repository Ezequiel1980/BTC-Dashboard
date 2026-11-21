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
# uid tiene que poder escribirlo (ver README: el compose lo crea con el uid
# correcto la primera vez).
RUN useradd --create-home --uid 10001 hlm \
    && mkdir -p /data \
    && chown -R hlm:hlm /data /srv
USER hlm

EXPOSE 8088

# Un solo worker a propósito: APScheduler vive dentro del proceso, y con dos
# workers habría dos schedulers haciendo el mismo polling y escribiendo la
# misma tabla.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8088", "--workers", "1"]
