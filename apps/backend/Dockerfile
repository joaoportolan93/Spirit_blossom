FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

WORKDIR /app

# Dependências do sistema para compilar psycopg e healthcheck HTTP
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    libpq-dev \
    curl \
  && rm -rf /var/lib/apt/lists/*

# Copiar dependências antes do código para aproveitar cache de camadas
# INSTALL_EMBEDDINGS=true apenas no worker-feed (camada separada antes de requirements.txt)
ARG INSTALL_EMBEDDINGS=false
COPY requirements-embeddings.txt ./
RUN if [ "$INSTALL_EMBEDDINGS" = "true" ]; then pip install --no-cache-dir -r requirements-embeddings.txt; fi
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Copiar e preparar entrypoint (normaliza CRLF -> LF para builds no Windows)
COPY entrypoint.sh /entrypoint.sh
RUN sed -i 's/\r$//' /entrypoint.sh && chmod +x /entrypoint.sh

EXPOSE 8000

ENTRYPOINT ["/entrypoint.sh"]
