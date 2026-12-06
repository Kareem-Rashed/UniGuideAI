#!/bin/sh
# LOGIN for the roles created in 006_ops.sql (same rules as 004_login.sh: password from the
# environment only; a missing password leaves the role NOLOGIN).
set -eu

for role in audit_reader spend_ledger mail_reader; do
    var=$(echo "DB_PASSWORD_${role}" | tr '[:lower:]' '[:upper:]')
    pw=$(printenv "$var" || true)
    if [ -n "$pw" ]; then
        echo "ALTER ROLE :\"role\" LOGIN PASSWORD :'pw';" | \
            psql -v ON_ERROR_STOP=1 -v role="$role" -v pw="$pw" --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" -q
        echo "role $role: login enabled"
    else
        echo "role $role: no $var set, left NOLOGIN"
    fi
done
