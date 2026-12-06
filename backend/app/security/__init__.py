"""JWT verification, OBO upload tokens, capability tokens + jti replay store, MCP HMAC capability (C-04, C-10, C-15).

Owner: Mikhael. See IMPLEMENTATION.md §6.7.

`verify_request(request) -> Principal` is the only way a route learns who is calling: the subject
comes from a verified RS256 JWT in the Authorization header (set by the Next.js BFF, decision 10),
never from the request body or from model output (invariant 3).
"""

from __future__ import annotations

from fastapi import Request

from .sso import InvalidToken, verifier


def verify_request(request: Request):
    from ..api.auth import Principal     # late import: api.auth imports this module lazily too
    from ..api.errors import ApiError
    from ..contracts.errors import ErrorCode

    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token or len(token) > 4096:
        raise ApiError(401, ErrorCode.E_AUTH)
    try:
        ident = verifier().verify(token.strip())
    except InvalidToken:
        raise ApiError(401, ErrorCode.E_AUTH) from None
    return Principal(subject=ident.subject, role=ident.role, session=ident.session, amr=ident.amr)


__all__ = ["verify_request"]
