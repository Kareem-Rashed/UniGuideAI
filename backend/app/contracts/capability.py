"""Capability token claims (contract 3, owner: Mikhael). Frozen at end of Phase 0.

4.3 Policy guard mints one per approved call; 5 Tool dispatch verifies signature, audience, expiry,
single-use jti and the argument hash before running the tool, then sets app.current_student_id
from `sub` (invariant 3). Signing/verification lives in backend/app/security/.
"""

from __future__ import annotations

import hashlib
import json
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, StringConstraints

from .tools import TemplateId

AGENT_IDENTITY = "svc-uniguide-agent"
DISPATCH_AUDIENCE = "tool-dispatch"
MCP_AUDIENCE = "mail-mcp"
CAPABILITY_TTL_SECONDS = 60

StudentId = Annotated[str, StringConstraints(pattern=r"^[0-9]{7}$")]
Hex64 = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
Jti = Annotated[str, StringConstraints(pattern=r"^[0-9a-f-]{36}$")]


def canonical_json(obj: Any) -> bytes:
    """One canonical encoding for hashing arguments, used by both guard and dispatch."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def args_sha256(args: BaseModel | dict[str, Any]) -> str:
    data = args.model_dump(mode="json") if isinstance(args, BaseModel) else args
    return hashlib.sha256(canonical_json(data)).hexdigest()


class CapabilityClaims(BaseModel):
    """Per-call capability token (JWT claims)."""
    model_config = ConfigDict(extra="forbid", frozen=True)

    sub: StudentId                         # the student the call acts for
    act: Literal["svc-uniguide-agent"]     # the agent identity acting on their behalf
    tool: str                              # must be a key of contracts.tools.TOOLS
    args_sha256: Hex64                     # hash of canonical_json(validated args)
    aud: Literal["tool-dispatch"]
    iat: int
    exp: int                               # iat + 60
    jti: Jti                               # single use; dispatch keeps a replay store
    session: Annotated[str, StringConstraints(pattern=r"^[0-9a-f-]{36}$")]  # agent session, for audit


class McpCapability(BaseModel):
    """HMAC capability Tool dispatch attaches to each mail-mcp call (flow 15)."""
    model_config = ConfigDict(extra="forbid", frozen=True)

    template_id: TemplateId
    reference_id: str
    sub: StudentId                         # mail-mcp reads the recipient for this student from D4
    aud: Literal["mail-mcp"]
    exp: int                               # 60 s
    jti: Jti
