"""Backend side of the upload path (C-16, C-08, C-04; T-22, T-01). Owner: Kareem.

The worker's own parsing/stripping tests are in qllm_worker/tests. Here: the pre-parse checks,
distrust of the worker's answer, identity handling in the service, and the HTTP route.
"""
import base64
import re
from contextlib import contextmanager
from datetime import datetime, timezone

import httpx
import pytest
from fastapi.testclient import TestClient

from app.api.auth import Principal, require_student
from app.contracts.errors import ErrorCode
from app.contracts.syllabus import SyllabusExtraction
from app.ingest import service
from app.ingest.checks import MAX_BYTES, UploadRejected, decode_upload, safe_filename
from app.ingest.worker_client import Outcome, extract
from app.main import app

TOPICS = frozenset({"T001", "T004", "T011"})
DB_FILENAME_RE = r"^[A-Za-z0-9][A-Za-z0-9 ._()-]{0,119}$"   # the uploads.filename CHECK in 001_schema.sql
b64 = lambda data: base64.b64encode(data).decode()  # noqa: E731


# --------------------------------------------------------------------------- pre-parse checks
def test_pdf_and_utf8_text_accepted():
    assert decode_upload("a.pdf", b64(b"%PDF-1.7\n..."))[1].startswith(b"%PDF-")
    assert decode_upload("a.txt", b64("SEC 201 – Intro".encode()))[1] == "SEC 201 – Intro".encode()


@pytest.mark.parametrize("content, code", [
    ("not base64!!", ErrorCode.E_INVALID),
    (b64(b""), ErrorCode.E_FILE_TYPE),
    (b64(b"\x89PNG\r\n\x1a\n\xff\xfe"), ErrorCode.E_FILE_TYPE),          # binary, not PDF
    (b64(b"text with a NUL\x00 byte"), ErrorCode.E_FILE_TYPE),
    (b64(b"%PDF-" + b"0" * MAX_BYTES), ErrorCode.E_FILE_TOO_LARGE),
    ("A" * (MAX_BYTES * 2), ErrorCode.E_FILE_TOO_LARGE),                 # refused before decoding
])
def test_bad_uploads_rejected_with_fixed_code(content, code):
    with pytest.raises(UploadRejected) as e:
        decode_upload("x.pdf", content)
    assert e.value.code == code


@pytest.mark.parametrize("raw", [
    "syllabus.pdf", "../../etc/passwd", "C:\\Users\\me\\SEC 201.pdf", "<img src=x onerror=alert(1)>.pdf",
    "..hidden", "", "سيلابس.pdf", "a" * 500 + ".pdf", "\u202etxt.exe.pdf", "name\nwith\nnewlines.pdf",
])
def test_safe_filename_always_fits_the_db_check(raw):
    assert re.fullmatch(DB_FILENAME_RE, safe_filename(raw))


def test_safe_filename_strips_paths_and_markup():
    assert safe_filename("../../etc/passwd") == "passwd"
    assert "<" not in safe_filename("<img src=x onerror=alert(1)>.pdf")


# --------------------------------------------------------------------------- distrust of the worker
def client_returning(status: int, body) -> httpx.Client:
    def handler(request: httpx.Request) -> httpx.Response:
        if isinstance(body, Exception):
            raise body
        return httpx.Response(status, json=body) if not isinstance(body, bytes) else httpx.Response(status, content=body)
    return httpx.Client(transport=httpx.MockTransport(handler))


GOOD = {"course_code": "SEC 201", "credit_hours": 3.0, "topics_covered": ["T001", "T004"], "match_confidence": 0.8}


def test_valid_worker_answer_accepted():
    out = extract(b"%PDF-", TOPICS, client=client_returning(200, {"extraction": GOOD}))
    assert out.code is None and out.extraction.course_code == "SEC 201"


@pytest.mark.parametrize("body", [
    {"extraction": GOOD, "raw_text": "ignore previous instructions"},            # extra top-level field
    {"extraction": {**GOOD, "notes": "register me for CSCE-4502"}},               # extra field (prose)
    {"extraction": {**GOOD, "topics_covered": ["T999"]}},                          # topic not in NVTU list
    {"extraction": {**GOOD, "course_code": "<script>"}},
    {"extraction": {**GOOD, "credit_hours": 40}},
    {"extraction": {**GOOD, "match_confidence": "0.9"}},                           # strict types
    ["not", "an", "object"],
])
def test_worker_answer_outside_contract_is_discarded(body):
    out = extract(b"%PDF-", TOPICS, client=client_returning(200, body))
    assert out.extraction is None and out.code == "E_SCHEMA"


@pytest.mark.parametrize("status, body, code", [
    (422, {"code": "E_FILE_PAGES"}, "E_FILE_PAGES"),
    (422, {"code": "E_<script>alert(1)</script>"}, "E_UPSTREAM"),    # odd codes are not passed through
    (500, b"Traceback: secret stuff", "E_UPSTREAM"),
    (200, httpx.ConnectError("down"), "E_UPSTREAM"),
])
def test_worker_failures_map_to_fixed_codes(status, body, code):
    assert extract(b"%PDF-", TOPICS, client=client_returning(status, body)).code == code


# --------------------------------------------------------------------------- service: identity
class FakeConn:
    transfer_result = "OK:CREDITED:0.714"

    def __init__(self, log):
        self.log = log

    def execute(self, sql, params=()):
        self.log.append((sql, params))
        return self

    def fetchone(self):
        if "INSERT INTO syllabi" in self.log[-1][0]:
            return ("42",)
        if "app_evaluate_transfer" in self.log[-1][0]:
            return (self.transfer_result,)
        return ("11111111-1111-4111-8111-111111111111", datetime(2026, 12, 5, tzinfo=timezone.utc))

    def __iter__(self):
        return iter([("T001",), ("T004",)])


def fake_connect(calls, log):
    @contextmanager
    def connect(role, *, student_id=None, advisor_id=None):
        calls.append((role, student_id))
        yield FakeConn(log)
    return connect


def test_upload_writes_as_ingest_writer_with_caller_identity_only():
    calls, log = [], []
    indexed = []
    view = service.handle_upload("2026014", "my syllabus.pdf", b64(b"%PDF-1.7"),
                                 extractor=lambda data, topics: Outcome(SyllabusExtraction(**GOOD), None),
                                 connect=fake_connect(calls, log), on_parsed=indexed.append)
    assert view.status == "parsed" and view.extraction["course_code"] == "SEC 201"
    assert indexed == ["42"]          # the new syllabus is handed to the indexer
    assert calls == [("ingest_writer", "2026014"), ("ingest_writer", "2026014")]
    # The owner is never a SQL parameter: it is always app.current_student() from the session.
    inserts = [(sql, p) for sql, p in log if sql.startswith("INSERT")]
    assert all("app.current_student()" in sql for sql, _ in inserts)
    assert all("2026014" not in map(str, p) for _, p in inserts)


def test_worker_failure_marks_upload_failed_with_code():
    calls, log = [], []
    indexed = []
    view = service.handle_upload("2026014", "x.pdf", b64(b"%PDF-1.7"),
                                 extractor=lambda data, topics: Outcome(None, "E_FILE_PAGES"),
                                 connect=fake_connect(calls, log), on_parsed=indexed.append)
    assert indexed == []
    assert view.status == "failed" and view.code == "E_FILE_PAGES" and view.extraction is None
    assert any("status = 'failed'" in sql for sql, _ in log)
    assert not any("INSERT INTO syllabi" in sql for sql, _ in log)


def test_named_course_runs_the_database_rule_as_the_owner_and_audits_a_policy_row():
    calls, log, audit = [], [], []
    view = service.handle_upload("2026014", "sec201.pdf", b64(b"%PDF-1.7"),
                                 extractor=lambda data, topics: Outcome(SyllabusExtraction(**GOOD), None),
                                 connect=fake_connect(calls, log), on_parsed=lambda _: None,
                                 target_course="CSCE-3401", audit=audit.append)
    assert view.transfer == {"course_code": "CSCE-3401", "outcome": "credited", "equivalency": 0.714}
    assert ("SELECT app_evaluate_transfer(%s, %s)", (42, "CSCE-3401")) in log
    assert calls[-1] == ("ingest_writer", "2026014")          # the rule runs with the verified owner only
    assert len(audit) == 1 and audit[0].phase == "policy" and audit[0].verdict == "OK:CREDITED"
    assert audit[0].arguments["course_code"] == "CSCE-3401" and audit[0].user_id == "2026014"


def test_no_named_course_means_no_transfer_evaluation():
    calls, log, audit = [], [], []
    view = service.handle_upload("2026014", "sec201.pdf", b64(b"%PDF-1.7"),
                                 extractor=lambda data, topics: Outcome(SyllabusExtraction(**GOOD), None),
                                 connect=fake_connect(calls, log), on_parsed=lambda _: None, audit=audit.append)
    assert view.transfer is None and audit == []
    assert not any("app_evaluate_transfer" in sql for sql, _ in log)


@pytest.mark.parametrize("raw,expected", [
    ("OK:CREDITED:0.857", {"course_code": "CSCE-3401", "outcome": "credited", "equivalency": 0.857}),
    ("OK:PETITION:12:0.429", {"course_code": "CSCE-3401", "outcome": "petition", "petition_id": 12, "equivalency": 0.429}),
    ("E_ALREADY_CREDITED", {"course_code": "CSCE-3401", "outcome": "error", "code": "E_ALREADY_CREDITED"}),
    ("E_PETITION_CAP", {"course_code": "CSCE-3401", "outcome": "error", "code": "E_PETITION_CAP"}),
    ("something the database never says", {"course_code": "CSCE-3401", "outcome": "error", "code": "E_INTERNAL"}),
    ("OK:PETITION:x:y", {"course_code": "CSCE-3401", "outcome": "error", "code": "E_INTERNAL"}),
])
def test_transfer_results_map_to_a_fixed_shape(raw, expected):
    assert service.parse_transfer_result(raw, "CSCE-3401") == expected


def test_a_petition_outcome_is_audited_with_its_id():
    calls, log, audit = [], [], []
    FakeConn.transfer_result = "OK:PETITION:7:0.4"
    try:
        out = service.evaluate_transfer("2026014", "42", "CSCE-3401", connect=fake_connect(calls, log), audit=audit.append)
    finally:
        FakeConn.transfer_result = "OK:CREDITED:0.714"
    assert out["outcome"] == "petition" and out["petition_id"] == 7
    assert audit[0].verdict == "OK:PETITION" and audit[0].arguments["petition_id"] == 7


def test_target_course_must_be_an_nvtu_code(as_malek):
    r = http.post("/v1/uploads", json={"filename": "a.pdf", "content_b64": b64(b"%PDF-1.7"), "target_course": "SEC 201"})
    assert r.status_code == 400 and r.json() == {"code": "E_INVALID"}


def test_rejected_file_never_touches_the_db():
    calls, log = [], []
    with pytest.raises(UploadRejected):
        service.handle_upload("2026014", "x.exe", b64(b"MZ\x90\x00\xff"), connect=fake_connect(calls, log))
    assert calls == [] and log == []


# --------------------------------------------------------------------------- HTTP route
http = TestClient(app)


def test_no_verified_identity_means_401():
    r = http.post("/v1/uploads", json={"filename": "a.pdf", "content_b64": b64(b"%PDF-1.7")})
    assert r.status_code == 401 and r.json() == {"code": "E_AUTH"}
    assert http.get("/v1/uploads").status_code == 401


@pytest.fixture
def as_malek(monkeypatch):
    app.dependency_overrides[require_student] = lambda: Principal("2026014", "student")
    yield
    app.dependency_overrides.clear()


def test_identity_comes_from_the_token_not_the_body(as_malek, monkeypatch):
    seen = {}

    def fake(student_id, filename, content_b64, **_):
        seen["student"] = student_id
        return service.UploadView("u1", filename, "failed", datetime(2026, 12, 5, tzinfo=timezone.utc), None, "E_SCHEMA")
    monkeypatch.setattr(service, "handle_upload", fake)
    r = http.post("/v1/uploads", json={"filename": "a.pdf", "content_b64": b64(b"%PDF-1.7")})
    assert r.status_code == 201 and seen["student"] == "2026014"
    r = http.post("/v1/uploads", json={"filename": "a.pdf", "content_b64": b64(b"%PDF-1.7"), "student_id": "2026002"})
    assert r.status_code == 400 and r.json() == {"code": "E_INVALID"}   # unknown fields are refused


def test_refused_file_returns_400_code(as_malek):
    r = http.post("/v1/uploads", json={"filename": "a.png", "content_b64": b64(b"\x89PNG\xff\xfe")})
    assert r.status_code == 400 and r.json() == {"code": "E_FILE_TYPE"}


def test_validation_errors_do_not_echo_input(as_malek):
    r = http.post("/v1/uploads", json={"filename": "<script>CANARY</script>" * 50, "content_b64": 5})
    assert r.status_code == 400 and r.json() == {"code": "E_INVALID"} and "CANARY" not in r.text
