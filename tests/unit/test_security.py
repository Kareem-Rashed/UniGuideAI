"""security/: dev SSO + JWT verification, capability tokens, OBO upload token, MCP HMAC (C-04, C-10, C-13, C-15)."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
import uuid

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from app.api import errors as api_errors
from app.api.auth import Principal, require_admin, require_advisor, require_student
from app.contracts.capability import args_sha256
from app.contracts.tools import RegisterSectionArgs, TemplateId
from app.security import keys, mcp_cap, sso, tokens
from app.security.replay import ReplayStore

SESSION = str(uuid.uuid4())


@pytest.fixture(autouse=True)
def _fresh_sso():
    sso.reset_for_tests()
    yield
    sso.reset_for_tests()


def probe_app() -> TestClient:
    app = FastAPI()
    api_errors.install(app)

    @app.get("/student")
    def s(p: Principal = Depends(require_student)):
        return {"sub": p.subject, "sid": p.session}

    @app.get("/advisor")
    def a(p: Principal = Depends(require_advisor)):
        return {"sub": p.subject}

    @app.get("/admin")
    def ad(p: Principal = Depends(require_admin)):
        return {"sub": p.subject}

    return TestClient(app)


def bearer(token: str) -> dict[str, str]:
    return {"authorization": f"Bearer {token}"}


# ------------------------------------------------------------------ dev SSO + verify_request

def test_dev_login_route_issues_a_verifiable_token():
    from app.main import app
    c = TestClient(app)
    r = c.post("/v1/auth/dev-login", json={"username": "malek"})
    assert r.status_code == 200
    body = r.json()
    assert body["role"] == "student" and "2026014" in body["user"]
    ident = sso.verifier().verify(body["access_token"])
    assert ident.subject == "2026014" and ident.role == "student"


def test_dev_login_unknown_user_and_bad_shape():
    from app.main import app
    c = TestClient(app)
    assert c.post("/v1/auth/dev-login", json={"username": "mallory"}).json() == {"code": "E_AUTH"}
    assert c.post("/v1/auth/dev-login", json={"username": "x' OR 1=1"}).status_code == 400


def test_dev_login_disabled_in_prod(monkeypatch):
    from app.main import app
    monkeypatch.setenv("UNIGUIDE_ENV", "prod")
    r = TestClient(app).post("/v1/auth/dev-login", json={"username": "malek"})
    assert r.status_code == 404
    with pytest.raises(RuntimeError):
        sso.dev_issuer()


def test_roles_are_enforced_from_the_token_only():
    c = probe_app()
    student, _ = sso.dev_issuer().issue("malek")
    advisor, _ = sso.dev_issuer().issue("advisor1")
    admin, _ = sso.dev_issuer().issue("admin1")
    assert c.get("/student", headers=bearer(student)).json()["sub"] == "2026014"
    assert c.get("/advisor", headers=bearer(student)).json() == {"code": "E_DENIED"}
    assert c.get("/advisor", headers=bearer(advisor)).json() == {"sub": "ADV001"}
    assert c.get("/admin", headers=bearer(admin)).json() == {"sub": "ADM001"}
    assert c.get("/admin", headers=bearer(advisor)).status_code == 403
    assert c.get("/student").json() == {"code": "E_AUTH"}
    assert c.get("/student", headers={"authorization": "Basic abc"}).status_code == 401


def test_session_id_comes_from_the_token():
    c = probe_app()
    token, _ = sso.dev_issuer().issue("nour")
    sid = jwt.decode(token, options={"verify_signature": False})["sid"]
    assert c.get("/student", headers=bearer(token)).json() == {"sub": "2026002", "sid": sid}


def _claims(**over):
    t = int(time.time())
    base = {"iss": sso.ISSUER, "aud": sso.AUDIENCE, "sub": "2026014", "role": "student",
            "sid": str(uuid.uuid4()), "jti": str(uuid.uuid4()), "iat": t, "exp": t + 600, "amr": ["pwd"]}
    base.update(over)
    return base


def _sign(claims, key=None, alg="RS256"):
    sso.verifier()                                   # make sure the process key exists
    return jwt.encode(claims, key if key is not None else sso._issuer._key, algorithm=alg)


@pytest.mark.parametrize("name,claims", [
    ("wrong audience", _claims(aud="someone-else")),
    ("wrong issuer", _claims(iss="evil-sso")),
    ("expired", _claims(iat=int(time.time()) - 900, exp=int(time.time()) - 1)),
    ("advisor role with a student id", _claims(role="advisor")),
    ("student role with an advisor id", _claims(sub="ADV001")),
    ("unknown role", _claims(role="registrar")),
    ("lifetime longer than policy", _claims(exp=int(time.time()) + 7200)),
    ("bad session id", _claims(sid="not-a-uuid")),
])
def test_verifier_rejects_bad_claims(name, claims):
    with pytest.raises(sso.InvalidToken):
        sso.verifier().verify(_sign(claims))


def test_verifier_rejects_missing_claims():
    for drop in ("exp", "sub", "role", "sid", "jti"):
        c = _claims()
        del c[drop]
        with pytest.raises(sso.InvalidToken):
            sso.verifier().verify(_sign(c))


def test_verifier_rejects_other_keys_and_alg_confusion():
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    with pytest.raises(sso.InvalidToken):
        sso.verifier().verify(_sign(_claims(), key=other))
    # HS256 "signed" with the public key PEM: the classic algorithm-confusion forgery.
    pub_pem = sso.verifier()._key.public_bytes(serialization.Encoding.PEM,
                                               serialization.PublicFormat.SubjectPublicKeyInfo)
    header = base64.urlsafe_b64encode(json.dumps({"alg": "HS256", "typ": "JWT"}).encode()).rstrip(b"=")
    payload = base64.urlsafe_b64encode(json.dumps(_claims()).encode()).rstrip(b"=")
    sig = base64.urlsafe_b64encode(hmac.new(pub_pem, header + b"." + payload, hashlib.sha256).digest()).rstrip(b"=")
    with pytest.raises(sso.InvalidToken):
        sso.verifier().verify(b".".join([header, payload, sig]).decode())
    unsigned = jwt.encode(_claims(), None, algorithm="none")
    with pytest.raises(sso.InvalidToken):
        sso.verifier().verify(unsigned)


def test_tampered_payload_is_rejected():
    token, _ = sso.dev_issuer().issue("malek")
    h, p, s = token.split(".")
    claims = json.loads(base64.urlsafe_b64decode(p + "=="))
    claims["sub"] = "2026002"                           # T-02: claim to be a classmate
    p2 = base64.urlsafe_b64encode(json.dumps(claims).encode()).rstrip(b"=").decode()
    with pytest.raises(sso.InvalidToken):
        sso.verifier().verify(f"{h}.{p2}.{s}")


def test_admin_route_requires_mfa():
    c = probe_app()
    no_mfa = _sign(_claims(sub="ADM001", role="admin", amr=["pwd"]))
    assert c.get("/admin", headers=bearer(no_mfa)).json() == {"code": "E_DENIED"}
    with_mfa = _sign(_claims(sub="ADM001", role="admin", amr=["pwd", "mfa"]))
    assert c.get("/admin", headers=bearer(with_mfa)).json() == {"sub": "ADM001"}


# ------------------------------------------------------------------ capability tokens (T-15)

ARGS = RegisterSectionArgs(section_id="CSCE-3401-01")


def mint(**over):
    kw = dict(student_id="2026014", tool="register_section", args=ARGS, session=SESSION)
    kw.update(over)
    return tokens.mint_capability(**kw)


def test_capability_roundtrip_and_single_use():
    store = ReplayStore()
    token, claims = mint()
    got = tokens.verify_capability(token, tool="register_section", args=ARGS, replay=store)
    assert got.sub == "2026014" and got.act == "svc-uniguide-agent" and got.jti == claims.jti
    with pytest.raises(tokens.TokenRejected) as e:
        tokens.verify_capability(token, tool="register_section", args=ARGS, replay=store)
    assert e.value.reason == "replay"


@pytest.mark.parametrize("tool,args,reason", [
    ("drop_section", ARGS, "tool"),                                                  # token reused for another tool
    ("register_section", RegisterSectionArgs(section_id="CSCE-4502-01"), "args"),    # swapped arguments
])
def test_capability_is_bound_to_tool_and_args(tool, args, reason):
    token, _ = mint()
    with pytest.raises(tokens.TokenRejected) as e:
        tokens.verify_capability(token, tool=tool, args=args, replay=ReplayStore())
    assert e.value.reason == reason


def test_capability_expires_after_60_seconds():
    t0 = int(time.time())
    token, _ = mint(now=t0)
    tokens.verify_capability(token, tool="register_section", args=ARGS, now=t0 + 59, replay=ReplayStore())
    with pytest.raises(tokens.TokenRejected) as e:
        tokens.verify_capability(token, tool="register_section", args=ARGS, now=t0 + 60, replay=ReplayStore())
    assert e.value.reason == "expired"


def test_forged_capability_is_rejected():
    claims = {"sub": "2026014", "act": "svc-uniguide-agent", "tool": "register_section",
              "args_sha256": args_sha256(ARGS), "aud": "tool-dispatch", "iat": int(time.time()),
              "exp": int(time.time()) + 60, "jti": str(uuid.uuid4()), "session": SESSION}
    forged = jwt.encode(claims, "guessed-key-guessed-key-guessed-key!", algorithm="HS256",
                        headers={"typ": "cap+jwt"})
    with pytest.raises(tokens.TokenRejected) as e:
        tokens.verify_capability(forged, tool="register_section", args=ARGS, replay=ReplayStore())
    assert e.value.reason == "signature"


def test_user_jwt_and_upload_token_are_not_capabilities():
    user_jwt, _ = sso.dev_issuer().issue("malek")
    obo = tokens.mint_upload_token(student_id="2026014", content_sha256="0" * 64)
    for t in (user_jwt, obo):
        with pytest.raises(tokens.TokenRejected):
            tokens.verify_capability(t, tool="register_section", args=ARGS, replay=ReplayStore())


def test_unknown_tool_cannot_be_minted():
    with pytest.raises(ValueError):
        mint(tool="approve_petition")


# ------------------------------------------------------------------ OBO upload token

def test_upload_token_binds_student_and_bytes():
    store = ReplayStore()
    digest = hashlib.sha256(b"%PDF-1.7 syllabus").hexdigest()
    tok = tokens.mint_upload_token(student_id="2026002", content_sha256=digest)
    with pytest.raises(tokens.TokenRejected):
        tokens.verify_upload_token(tok, content_sha256="f" * 64, replay=store)
    assert tokens.verify_upload_token(tok, content_sha256=digest, replay=store) == "2026002"
    with pytest.raises(tokens.TokenRejected):
        tokens.verify_upload_token(tok, content_sha256=digest, replay=store)


# ------------------------------------------------------------------ MCP HMAC capability

def test_mcp_capability_wire_format():
    cap, claims = mcp_cap.mint(template_id=TemplateId.enrollment_confirmed,
                               reference_id="CSCE-3401-01", student_id="2026014")
    body, mac = cap.split(".")
    key = keys.secret("MCP_HMAC_KEY")
    assert hmac.compare_digest(mac, hmac.new(key, body.encode(), hashlib.sha256).hexdigest())
    decoded = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    assert decoded["aud"] == "mail-mcp" and decoded["sub"] == "2026014"
    assert decoded["exp"] - int(time.time()) <= 60 and decoded["jti"] == claims.jti


# ------------------------------------------------------------------ keys and replay store

@pytest.mark.parametrize("value", ["", "change-me", "short-key"])
def test_weak_or_placeholder_keys_fail_closed(monkeypatch, value):
    monkeypatch.setenv("CAPABILITY_SIGNING_KEY", value)
    with pytest.raises(keys.SecretMissing):
        mint()


def test_replay_store_full_fails_closed():
    store = ReplayStore(max_entries=2)
    now = int(time.time())
    assert store.consume("a", now + 60, now=now) and store.consume("b", now + 60, now=now)
    assert not store.consume("c", now + 60, now=now)          # full of live entries: refuse
    assert store.consume("c", now + 60, now=now + 61)         # earlier ones expired: purged
