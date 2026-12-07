# Build context is the repo root: docker compose -f deploy/compose.yml build
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONPATH=/app/src \
    DATA_DIR=/data

# Pillow wheels bundle freetype/zlib/png; tzdata so TZ=America/Sao_Paulo works.
RUN apt-get update && apt-get install -y --no-install-recommends tzdata \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt ./
RUN pip install -r requirements.txt
COPY src/ ./src/

RUN useradd --system --uid 10001 hlss && mkdir -p /data && chown hlss /data
USER hlss
VOLUME /data
EXPOSE 8000
# exec: uvicorn becomes PID 1 and gets SIGTERM on `docker stop`
CMD ["sh", "-c", "exec uvicorn hass_hlss.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
