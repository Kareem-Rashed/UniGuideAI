#!/usr/bin/env bash
# Records each demo scenario on a freshly reset, seeded stack (one clean database per video).
#   bash scripts/demo_video/record_all.sh [scenario ...]     default: r8 approval xss
# Destroys the LOCAL database volume between videos (synthetic seed only; `docker compose down -v`).
set -euo pipefail
cd "$(dirname "$0")/../.."

SCENARIOS=("$@")
[ $# -eq 0 ] && SCENARIOS=(r8 approval xss)

reset_stack() {
    docker compose down -v >/dev/null 2>&1
    docker compose up -d >/dev/null 2>&1
    for _ in $(seq 1 60); do
        [[ "$(docker compose ps backend --format '{{.Status}}')" == *"(healthy)"* ]] && break; sleep 5
    done
    MSYS_NO_PATHCONV=1 docker compose exec -T backend python -m app.indexer | tail -1
    for _ in $(seq 1 90); do
        docker compose logs qllm-worker 2>&1 | grep -q "hash-verified" && break; sleep 5
    done
}

for s in "${SCENARIOS[@]}"; do
    echo "== reset for $s"; reset_stack
    echo "== record $s"; node scripts/demo_video/record.mjs --scenario "$s"
done
