#!/usr/bin/env bash
# Spin up a throwaway pgvector container (pinned by digest), apply migrations, run one SQL test file.
#   run_smoke.sh                       schema smoke test on an empty database (smoke.sql)
#   run_smoke.sh rls.sql --seed        load the verified seed (db/seed/out) first, then run rls.sql
set -euo pipefail
cd "$(dirname "$0")/../.."
SQL="${1:-smoke.sql}"
SEED_MOUNT=()
[ "${2:-}" = "--seed" ] && SEED_MOUNT=(-v "$PWD/db/seed/out:/seed:ro")
IMAGE="pgvector/pgvector:0.7.4-pg16@sha256:7bbb2558b9b73d23c4a7795d7a016cbb531ef5fb1e231115fa1aeac5129caf10"
NAME="uniguide-db-smoke-$$"

docker run -d --rm --name "$NAME" --network none \
    -e POSTGRES_PASSWORD=smoke-only -e POSTGRES_DB=uniguide \
    -v "$PWD/db/migrations:/docker-entrypoint-initdb.d:ro" \
    -v "$PWD/db/tests:/tests:ro" ${SEED_MOUNT[@]+"${SEED_MOUNT[@]}"} "$IMAGE" >/dev/null
trap 'docker rm -f "$NAME" >/dev/null 2>&1 || true' EXIT

# initdb restarts the server once after running the init scripts; wait for the final one.
i=0
until docker logs "$NAME" 2>&1 | grep -q "PostgreSQL init process complete"; do
    i=$((i+1)); [ $i -gt 120 ] && { docker logs "$NAME"; echo "db did not start"; exit 1; }; sleep 1
done
until docker exec "$NAME" pg_isready -U postgres -d uniguide >/dev/null 2>&1; do sleep 1; done

docker exec "$NAME" psql -q -At -o /dev/null -U postgres -d uniguide -f "/tests/$SQL" 2>&1 | sed "s/^psql:[^ ]* NOTICE:  //"
