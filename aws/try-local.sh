#!/usr/bin/env bash
# Run the Lambda image on this laptop and invoke its migrate handler, as Lambda would.
#
# The AWS base image includes the Runtime Interface Emulator: `docker run` starts the same
# runtime Lambda uses, listening on port 8080, and a POST to its invocations URL calls the
# handler. The handler migrates a throwaway database, techjobradar_lambda_try, next to yours
# in the local PostgreSQL; it is dropped at the end, so your data is never touched.
#
# Run it with `make lambda-try`, which loads .env (POSTGRES_USER, DATABASE_URL).
set -euo pipefail

IMAGE=techjobradar-lambda:local
DB=techjobradar_lambda_try
PG=$(docker compose ps -q postgres)
# From inside a container, the laptop's localhost is host.docker.internal.
URL=$(python -c "
import os, sys
from psycopg.conninfo import make_conninfo
url = make_conninfo(os.environ['DATABASE_URL'], dbname='$DB')
print(url.replace('host=localhost', 'host=host.docker.internal'))
")

cleanup() {
    docker stop tjr-lambda-try >/dev/null 2>&1 || true
    docker exec "$PG" dropdb -U "$POSTGRES_USER" --if-exists --force "$DB"
}
trap cleanup EXIT

docker exec "$PG" dropdb -U "$POSTGRES_USER" --if-exists --force "$DB"
docker exec "$PG" createdb -U "$POSTGRES_USER" "$DB"
docker run --rm -d --name tjr-lambda-try -p 9000:8080 -e DATABASE_URL="$URL" \
    "$IMAGE" techjobradar.aws.handlers.migrate >/dev/null
sleep 2  # let the emulator start

echo "Invoking migrate in the Lambda image ..."
curl -s -X POST http://localhost:9000/2015-03-31/functions/function/invocations -d '{}'
echo
echo "Tables the handler created in $DB:"
docker exec "$PG" psql -U "$POSTGRES_USER" -d "$DB" -Atc \
    "SELECT schemaname || '.' || tablename FROM pg_tables WHERE schemaname IN ('core', 'ops') ORDER BY 1"
