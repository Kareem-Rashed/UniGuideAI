#!/bin/sh
# Load the synthetic seed (db/seed/out, mounted at /seed) on first start. Owner: Kareem.
# The SQL is checked against SHA256SUMS first; on any mismatch nothing is loaded and initdb fails
# (IMPLEMENTATION.md §6.1: "verify the manifest before seeding").
# With no /seed mounted (the schema smoke test) this does nothing.
set -eu

if [ ! -f /seed/SHA256SUMS ]; then
    echo "005_seed: /seed not mounted, no seed loaded"
    exit 0
fi
if ! (cd /seed && sha256sum --check --strict --quiet SHA256SUMS); then
    echo "005_seed: seed files do not match SHA256SUMS, refusing to load" >&2
    exit 1
fi
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" -q -f /seed/seed.sql
echo "005_seed: seed loaded and verified"
