#!/usr/bin/env bash
# Ejecuta las pruebas de BD contra un PostgreSQL 16 efímero y exclusivo (contenedores
# gym_qa_db + python:3.12-slim en la red gym_qa_net). Todo se elimina al terminar.
#
# Uso (desde cualquier carpeta):  bash tests/ejecutar_efimero.sh [argumentos de pytest]
# Ejemplos:                       bash tests/ejecutar_efimero.sh -m "not api"
#                                 bash tests/ejecutar_efimero.sh -k reservar -x
set -euo pipefail

REPO="$(cd "$(dirname "$0")/.." && pwd)"
# En Git Bash (Windows) docker necesita la ruta C:/... y sin conversión de rutas POSIX.
if pwd -W >/dev/null 2>&1; then REPO="$(cd "$REPO" && pwd -W)"; export MSYS_NO_PATHCONV=1; fi

NET=gym_qa_net
DB=gym_qa_db
API_PWD="${GYM_API_PASSWORD:-qa_api_pwd_efimera}"

limpiar() { docker rm -f "$DB" >/dev/null 2>&1 || true; docker network rm "$NET" >/dev/null 2>&1 || true; }
trap limpiar EXIT
limpiar

docker network create "$NET" >/dev/null
docker run -d --rm --name "$DB" --network "$NET" -e POSTGRES_PASSWORD=postgres postgres:16-alpine >/dev/null

echo "Esperando a PostgreSQL..."
for _ in $(seq 1 60); do
  if docker exec "$DB" pg_isready -q -U postgres -h 127.0.0.1; then break; fi
  sleep 1
done

docker run --rm --network "$NET" \
  -v "$REPO":/repo:ro \
  -e TEST_DB_ADMIN_DSN="host=$DB port=5432 user=postgres password=postgres dbname=postgres" \
  -e GYM_API_PASSWORD="$API_PWD" \
  -e GYM_SQL_EXCLUDE="${GYM_SQL_EXCLUDE:-}" \
  -e PYTHONDONTWRITEBYTECODE=1 \
  -w /repo/tests \
  python:3.12-slim sh -c '
    set -e
    apt-get update -qq >/dev/null && apt-get install -y -qq --no-install-recommends postgresql-client >/dev/null
    pip install -q --disable-pip-version-check --root-user-action=ignore -r requirements.txt
    python -m pytest -p no:cacheprovider "$@"
  ' sh "$@"
