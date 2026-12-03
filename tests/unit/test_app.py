from fastapi.testclient import TestClient

from app.main import app


def test_healthz():
    r = TestClient(app).get("/healthz")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_errors_do_not_leak_internals():
    @app.get("/_boom")
    def boom():
        raise RuntimeError("SELECT * FROM app.students -- secret detail")

    r = TestClient(app, raise_server_exceptions=False).get("/_boom")
    assert r.status_code == 500
    assert r.json() == {"code": "E_INTERNAL"}
    assert "SELECT" not in r.text
