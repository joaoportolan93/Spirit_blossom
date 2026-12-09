#!/bin/bash
set -e

echo "=========================================="
echo "  Backend - Entrypoint"
echo "=========================================="

# -----------------------------------------------
# 1. Esperar Postgres ficar disponível
# -----------------------------------------------
if [ -n "${POSTGRES_HOST:-}" ]; then
    echo "Aguardando Postgres em ${POSTGRES_HOST}:${POSTGRES_PORT:-5432}..."
    until python -c "
import os, sys, psycopg
try:
    with psycopg.connect(
        host=os.environ.get('POSTGRES_HOST', 'db'),
        port=int(os.environ.get('POSTGRES_PORT', '5432')),
        dbname=os.environ.get('POSTGRES_DB', 'app_db'),
        user=os.environ.get('POSTGRES_USER', 'app_user'),
        password=os.environ.get('POSTGRES_PASSWORD', ''),
        connect_timeout=3,
    ):
        sys.exit(0)
except Exception:
    sys.exit(1)
" 2>/dev/null; do
        echo "   Postgres não disponível ainda, tentando em 2s..."
        sleep 2
    done
    echo "Postgres disponível!"
fi

# -----------------------------------------------
# 2. Esperar Redis ficar disponível
# -----------------------------------------------
if [ -n "${REDIS_HOST:-}" ]; then
    echo "Aguardando Redis em ${REDIS_HOST}:${REDIS_PORT:-6379}..."
    until python -c "
import os, sys, redis
try:
    client = redis.Redis(
        host=os.environ.get('REDIS_HOST', 'redis'),
        port=int(os.environ.get('REDIS_PORT', '6379')),
        password=os.environ.get('REDIS_PASSWORD') or None,
        socket_connect_timeout=3,
    )
    sys.exit(0 if client.ping() else 1)
except Exception:
    sys.exit(1)
" 2>/dev/null; do
        echo "   Redis não disponível ainda, tentando em 2s..."
        sleep 2
    done
    echo "Redis disponível!"
fi

# -----------------------------------------------
# 3. Migrações, estáticos e backfill — APENAS no backend principal ($# == 0)
# -----------------------------------------------
if [ $# -eq 0 ] && [ "${RUN_MIGRATIONS:-false}" = "true" ]; then
    echo "Aplicando migrações..."
    python manage.py migrate --noinput

    echo "Coletando arquivos estáticos..."
    python manage.py collectstatic --noinput

    if [ "${RUN_EMBEDDINGS_BACKFILL:-false}" = "true" ]; then
        echo "Enfileirando backfill de embeddings..."
        python manage.py backfill_post_embeddings --async --batch-size 100 || echo "Backfill falhou (não-crítico)"
    fi
else
    echo "Migrações ignoradas (RUN_MIGRATIONS=${RUN_MIGRATIONS:-false} / comando explícito)."
fi

# -----------------------------------------------
# 4. Iniciar serviço (Gunicorn ou comando passado ao container)
# -----------------------------------------------
if [ $# -eq 0 ]; then
    echo "Iniciando Gunicorn na porta 8000..."
    exec gunicorn config.wsgi:application \
        --bind 0.0.0.0:8000 \
        --workers "${GUNICORN_WORKERS:-4}" \
        --worker-class gthread \
        --threads "${GUNICORN_THREADS:-2}" \
        --timeout 60 \
        --access-logfile -
else
    echo "Executando: $*"
    exec "$@"
fi
