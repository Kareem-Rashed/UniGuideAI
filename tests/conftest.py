"""Test-only key material: random per run, never a real secret (rule 1)."""

import os
import secrets

for _name in ("CAPABILITY_SIGNING_KEY", "MCP_HMAC_KEY", "SESSION_SECRET"):
    os.environ.setdefault(_name, secrets.token_hex(24))
os.environ.setdefault("UNIGUIDE_ENV", "test")
os.environ.setdefault("LLM_MODE", "stub")
