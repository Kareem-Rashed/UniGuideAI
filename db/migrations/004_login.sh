#!/bin/sh
# Give each component role LOGIN with a password from the environment (never from the repo).
# Run by the postgres image's initdb on first start. Missing password => role stays NOLOGIN.
set -eu

for role in ingest_writer catalog_admin indexer retriever dispatch_rw advisor_rw audit_append flag_admin; do
    var=$(echo "DB_PASSWORD_${role}" | tr '[:lower:]' '[:upper:]')
    pw=$(printenv "$var" || true)
    if [ -n "$pw" ]; then
        # psql only interpolates :variables in SQL read from a script/stdin, not in -c; quoting via
        # :"..." / :'...' keeps the password out of the SQL text's syntax entirely.
        echo "ALTER ROLE :\"role\" LOGIN PASSWORD :'pw';" | \
            psql -v ON_ERROR_STOP=1 -v role="$role" -v pw="$pw" --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" -q
        echo "role $role: login enabled"
    else
        echo "role $role: no $var set, left NOLOGIN"
    fi
done
