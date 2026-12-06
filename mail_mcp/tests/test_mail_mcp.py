"""mail-mcp tests: no network, DB and SMTP are stubbed."""

import base64
import json
import ssl

import pytest

import capability as cap
import server

KEY = b"test-key-0123456789-0123456789-abcd"   # 35 bytes, test only
NOW = 1_800_000_000
JTI = "0b8f6d0e-4c1a-4b57-9d57-1f0a2c3d4e5f"
SEC = "CSCI-1101-01"


def claims(**kw):
    c = {"template_id": "enrollment_confirmed", "reference_id": SEC, "sub": "2024001",
         "aud": "mail-mcp", "exp": NOW + 60, "jti": JTI}
    c.update(kw)
    return c


def mint(**kw):
    return cap.encode(claims(**kw), KEY)


def v(token, tpl="enrollment_confirmed", ref=SEC, store=None, now=NOW):
    return cap.verify(token, template_id=tpl, reference_id=ref, key=KEY,
                      replay=store or cap.ReplayStore(), now=now)


def reason(token, **kw):
    with pytest.raises(cap.CapabilityError) as e:
        v(token, **kw)
    return e.value.reason


# ---- shared test vector. The backend must produce these exact bytes with mcp_cap.encode():
# key (utf-8) = "test-key-0123456789-0123456789-abcd"
# token  = <VECTOR below>
# claims = {"template_id":"enrollment_confirmed","reference_id":"CSCI-1101-01","sub":"2024001",
#           "aud":"mail-mcp","exp":1800000060,"jti":"0b8f6d0e-4c1a-4b57-9d57-1f0a2c3d4e5f"}
VECTOR = ("eyJhdWQiOiJtYWlsLW1jcCIsImV4cCI6MTgwMDAwMDA2MCwianRpIjoiMGI4ZjZkMGUtNGMxYS00YjU3LTlkNTctMWYwYTJjM2Q0ZTVmIiwicmVmZXJlbmNlX2lkIjoiQ1NDSS0xMTAxLTAxIiwic3ViIjoiMjAyNDAwMSIsInRlbXBsYXRlX2lkIjoiZW5yb2xsbWVudF9jb25maXJtZWQifQ"
          ".6249d54920a18fd6ac5106fd80d58367585ead053baf4cef00c632f9840e3199")


def test_shared_vector_bytes_and_accept():
    token = mint()
    assert token == VECTOR
    assert v(token) == "2024001"


# ---- capability
def test_valid_returns_sub():
    assert v(mint()) == "2024001"


def test_forged_hmac():
    body, mac = mint().split(".")
    assert reason(body + "." + ("0" * 64)) == "hmac"
    forged = cap.encode(claims(sub="9999999"), b"another-key-0123456789-0123456789!")
    assert reason(forged) == "hmac"
    tampered = base64.urlsafe_b64encode(json.dumps(claims(sub="9999999")).encode()).rstrip(b"=").decode()
    assert reason(tampered + "." + mac) == "hmac"


def test_expired_and_overlong_ttl():
    assert reason(mint(exp=NOW)) == "expired"
    assert reason(mint(exp=NOW - 1)) == "expired"
    assert reason(mint(exp=NOW + 66)) == "ttl"
    assert v(mint(exp=NOW + 65)) == "2024001"


def test_replay_and_fail_closed_store():
    s = cap.ReplayStore()
    t = mint()
    assert v(t, store=s) == "2024001"
    assert reason(t, store=s) == "replay"
    full = cap.ReplayStore(max_entries=1)
    assert full.consume("a" * 36, NOW + 60, now=NOW)
    assert reason(mint(), store=full) == "replay"          # full of live entries: refuse
    assert full.consume("b" * 36, NOW + 100, now=NOW + 61)  # expired entry evicted


def test_failed_checks_do_not_burn_jti():
    s = cap.ReplayStore()
    t = mint()
    assert reason(t, tpl="drop_confirmed", store=s) == "binding"
    assert v(t, store=s) == "2024001"


def test_wrong_aud():
    assert reason(mint(aud="tool-dispatch")) == "aud"


def test_template_or_reference_swapped():
    assert reason(mint(), tpl="drop_confirmed") == "binding"
    assert reason(mint(), ref="CSCI-1101-02") == "binding"


@pytest.mark.parametrize("bad", ["", "abc", "a.b.c", "a" * 3000, "é.é", "!!!." + "0" * 64, "x." + "0" * 64])
def test_malformed(bad):
    assert reason(bad) in {"format", "claims_decode", "hmac"}


def test_claims_shape():
    c = claims()
    c["extra"] = 1
    assert reason(cap.encode(c, KEY)) == "claims_shape"
    c = claims()
    del c["jti"]
    assert reason(cap.encode(c, KEY)) == "claims_shape"
    assert reason(mint(sub="12")) == "claims_values"
    assert reason(mint(exp=str(NOW + 60))) == "claims_values"
    assert reason(mint(exp=True)) == "claims_values"
    assert reason(mint(jti="not-a-uuid")) == "claims_values"
    assert reason(cap.encode([1], KEY)) == "claims_shape"


def test_key_policy(monkeypatch):
    for bad in ("", "change-me", "short"):
        monkeypatch.setenv("MCP_HMAC_KEY", bad)
        with pytest.raises(cap.SecretMissing):
            cap.secret("MCP_HMAC_KEY")
    monkeypatch.setenv("MCP_HMAC_KEY", "x" * 32)
    assert cap.secret("MCP_HMAC_KEY") == b"x" * 32


# ---- server flow
@pytest.fixture
def cfg():
    return server.Config("mailpit", 1025, "postgres", "pw-pw-pw-pw", KEY, "c", "k", "ca")


class Rig:
    def __init__(self, email="student@nvtu.test", lookup_exc=None, send_exc=None):
        self.sent, self.looked = [], []
        self.email, self.lookup_exc, self.send_exc = email, lookup_exc, send_exc
        self.replay = cap.ReplayStore()

    def lookup(self, cfg, sub):
        self.looked.append(sub)
        if self.lookup_exc:
            raise self.lookup_exc
        return self.email

    def send(self, cfg, to, subject, body):
        if self.send_exc:
            raise self.send_exc
        self.sent.append((to, subject, body))

    def call(self, cfg, **args):
        a = {"template_id": "enrollment_confirmed", "reference_id": SEC, "capability": mint()}
        a.update(args)
        return server.handle_send(a, cfg, replay=self.replay, lookup=self.lookup, send=self.send, now=NOW)


def test_sent_uses_db_recipient_and_fixed_text(cfg):
    r = Rig()
    assert r.call(cfg) == {"status": "sent", "template_id": "enrollment_confirmed"}
    assert r.looked == ["2024001"]                       # sub from the capability, not from args
    to, subject, body = r.sent[0]
    assert to == "student@nvtu.test" and SEC in subject and SEC in body


def test_recipient_cannot_be_injected_via_args(cfg):
    r = Rig()
    out = r.call(cfg, to="evil@evil.test")
    assert out == {"status": "rejected", "code": "E_INVALID"} and not r.sent
    out = r.call(cfg, reference_id="CSCI-1101-01\nBcc: evil@evil.test")
    assert out["code"] == "E_INVALID" and not r.sent


def test_error_codes(cfg):
    assert Rig().call(cfg, capability="junk") == {"status": "rejected", "code": "E_TOKEN"}
    assert Rig().call(cfg, template_id="nope")["code"] == "E_INVALID"
    assert Rig(email=None).call(cfg)["code"] == "E_NOT_FOUND"
    assert Rig(lookup_exc=RuntimeError("db down")).call(cfg)["code"] == "E_UPSTREAM"
    assert Rig(send_exc=OSError("smtp")).call(cfg)["code"] == "E_UPSTREAM"
    r = Rig()
    assert r.call(cfg)["status"] == "sent"
    assert r.call(cfg)["code"] == "E_TOKEN"              # replay of the same capability


def test_template_kind_mismatch(cfg):
    r = Rig()
    tok = mint(template_id="petition_submitted", reference_id=SEC)
    assert r.call(cfg, template_id="petition_submitted", capability=tok)["code"] == "E_INVALID"
    tok = mint(template_id="drop_confirmed", reference_id="P12")
    assert r.call(cfg, template_id="drop_confirmed", reference_id="P12", capability=tok)["code"] == "E_INVALID"
    tok = mint(template_id="petition_decided", reference_id="P12")
    out = r.call(cfg, template_id="petition_decided", reference_id="P12", capability=tok)
    assert out["status"] == "sent" and "P12" in r.sent[0][1]
    assert not r.sent[0][2].count("{")


def test_logs_never_contain_addresses(cfg, caplog):
    caplog.set_level("INFO")
    Rig().call(cfg)
    assert "@" not in caplog.text and JTI in caplog.text


# ---- config / SMTP allow-list / TLS
def env(tmp_path, **kw):
    f = tmp_path / "f"
    f.write_text("x")
    e = {"SMTP_HOST": "mailpit", "MCP_HMAC_KEY": "k" * 40, "DB_PASSWORD_MAIL_READER": "pw-pw-pw-pw",
         "MAIL_MCP_TLS_CERT": str(f), "MAIL_MCP_TLS_KEY": str(f), "MAIL_MCP_TLS_CA": str(f)}
    e.update(kw)
    return e


@pytest.mark.parametrize("host", ["mailpit", "127.0.0.1", "localhost"])
def test_smtp_allowlist_ok(tmp_path, host):
    assert server.load_config(env(tmp_path, SMTP_HOST=host)).smtp_host == host


@pytest.mark.parametrize("host", ["smtp.gmail.com", "", "mailpit.evil.test", "10.0.0.5"])
def test_smtp_allowlist_refuses(tmp_path, host):
    with pytest.raises(server.ConfigError):
        server.load_config(env(tmp_path, SMTP_HOST=host))


def test_config_refuses_weak_or_missing(tmp_path):
    for kw in ({"MCP_HMAC_KEY": "change-me"}, {"MCP_HMAC_KEY": "short"}, {"DB_PASSWORD_MAIL_READER": ""},
               {"MAIL_MCP_TLS_CA": str(tmp_path / "missing")}):
        with pytest.raises(server.ConfigError):
            server.load_config(env(tmp_path, **kw))


def test_main_requires_client_certs():
    import inspect
    assert "CERT_REQUIRED" in inspect.getsource(server.main) and ssl.CERT_REQUIRED == 2


# ---- frozen definition
def test_frozen_hash_stable():
    assert server.frozen_definition_sha256() == FROZEN_SHA256


def test_advertised_definition_matches_frozen(cfg):
    import asyncio
    from fastmcp import Client

    async def go():
        async with Client(server.build_server(cfg)) as c:
            return await c.list_tools()
    tools = asyncio.run(go())
    assert [t.name for t in tools] == [server.TOOL_NAME]
    t = tools[0]
    advertised = {"name": t.name, "description": t.description, "inputSchema": t.inputSchema}
    assert advertised == server.TOOL_DEFINITION
    assert cap.canonical_json(advertised) == cap.canonical_json(server.TOOL_DEFINITION)


FROZEN_SHA256 = "207cd2a9685451dc256041684a84073cc5c992e52a010b65c7d5da255d96700c"
