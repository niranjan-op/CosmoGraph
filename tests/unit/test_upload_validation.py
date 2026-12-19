import hashlib
from contextlib import asynccontextmanager

import pytest
from fastapi.testclient import TestClient

import main
from main import app
from src.kc.core.auth import get_current_user
from src.kc.core.cache import project_tag, read_response_cache
from src.kc.core.db import get_session
from src.kc.modules.ingestion.parsers.types import MAX_FILE_SIZE
from src.kc.modules.usage import budget


class FakeUploadSession:
    def __init__(self):
        self.calls: list[tuple[str, dict]] = []
        self.existing_doc_uuid: str | None = None
        self.usage_rows: dict[tuple[str, str, str], int] = {}
        self.commit_count: int = 0

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        pass

    @asynccontextmanager
    async def begin_nested(self):
        snapshot = dict(self.usage_rows)
        try:
            yield self
        except Exception:
            self.usage_rows = snapshot
            raise

    async def execute(self, stmt, params=None):
        sql = " ".join(str(stmt).split())
        p = params or {}
        self.calls.append((sql, p))

        class _Res:
            def __init__(self, val=None, rows=None):
                self._val = val
                self._rows = rows or []

            def scalar_one(self):
                return self._val

            def scalar_one_or_none(self):
                return self._val

            def mappings(self):
                return self

            def first(self):
                return self._rows[0] if self._rows else None

            def all(self):
                return self._rows

        if "FROM project_members" in sql:
            return _Res("owner")
        if "SELECT daily_uploads FROM projects" in sql:
            return _Res(25)
        if "INSERT INTO usage (scope_type, scope_id" in sql:
            key = (str(p["st"]), str(p["sid"]), str(p["kind"]))
            cur = self.usage_rows.get(key, 0)
            amt = int(p["amt"])
            cap = int(p["cap"])
            if cur + amt <= cap:
                self.usage_rows[key] = cur + amt
                return _Res(cur + amt)
            return _Res(None)
        if "SELECT coalesce( (SELECT used FROM usage" in sql:
            key = (str(p["st"]), str(p["sid"]), str(p["kind"]))
            return _Res(self.usage_rows.get(key, 0))
        if "INSERT INTO usage_events" in sql:
            return _Res("ev-upload-1")
        if "INSERT INTO documents" in sql:
            assert p.get("doc_hash"), "doc_hash must be passed to INSERT INTO documents"
            return _Res(None if self.existing_doc_uuid else "doc-123")
        if "SELECT doc_uuid FROM documents" in sql:
            return _Res(self.existing_doc_uuid or "doc-123")
        if "INSERT INTO jobs" in sql:
            return _Res("job-456")
        return _Res(None)

    async def commit(self):
        self.commit_count += 1

    async def rollback(self):
        pass


@pytest.fixture(autouse=True)
def _override_deps(monkeypatch):
    budget.reset_circuit_breaker_cache()
    fake_session = FakeUploadSession()
    app.dependency_overrides[get_current_user] = lambda: {"user_uuid": "user-1"}

    async def _fake_get_session():
        yield fake_session

    app.dependency_overrides[get_session] = _fake_get_session

    async def _noop(*args, **kwargs):
        return None

    monkeypatch.setattr(main, "upload_file", _noop)
    monkeypatch.setattr(main, "trigger_worker", _noop)
    monkeypatch.setattr(budget, "SessionLocal", lambda: fake_session)
    yield fake_session
    app.dependency_overrides.clear()
    budget.reset_circuit_breaker_cache()


client = TestClient(app)

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 10
ZIP = b"PK\x03\x04" + b"0" * 10
MIME = {
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".md": "text/markdown",
    ".txt": "text/plain",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".csv": "text/csv",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}
CONTENT = {
    ".pdf": b"%PDF-1.7 x",
    ".png": PNG,
    ".jpg": b"\xff\xd8\xff\xe0 x",
    ".jpeg": b"\xff\xd8\xff\xe0 x",
    ".md": b"# hi",
    ".txt": b"hi",
    ".docx": ZIP,
    ".csv": b"a,b\n1,2",
    ".xlsx": ZIP,
}


TEST_PROJECT_UUID = "11111111-1111-1111-1111-111111111111"


def upload(name, data, mime):
    return client.post("/upload", params={"project_uuid": TEST_PROJECT_UUID}, files={"file": (name, data, mime)})


@pytest.mark.parametrize("ext", MIME)
def test_valid_files_accepted(ext, _override_deps):
    resp = upload(f"f{ext}", CONTENT[ext], MIME[ext])
    assert resp.status_code == 200
    expected_hash = hashlib.sha256(CONTENT[ext]).hexdigest()
    insert_calls = [p for sql, p in _override_deps.calls if "INSERT INTO documents" in sql]
    assert insert_calls[-1]["doc_hash"] == expected_hash


def test_duplicate_upload_returns_existing_doc(_override_deps):
    _override_deps.existing_doc_uuid = "existing-doc-999"
    resp = upload("f.pdf", CONTENT[".pdf"], MIME[".pdf"])
    assert resp.status_code == 200
    assert resp.json()["doc_uuid"] == "existing-doc-999"


def test_bad_extension():
    assert upload("f.exe", b"x", "application/pdf").status_code == 415


def test_bad_mime():
    assert upload("f.pdf", CONTENT[".pdf"], "application/octet-stream").status_code == 415


@pytest.mark.parametrize("ext", [".pdf", ".png", ".jpg", ".docx"])
def test_content_not_matching_extension(ext):
    assert upload(f"f{ext}", b"just text", MIME[ext]).status_code == 415


def test_too_large():
    data = b"a" * (MAX_FILE_SIZE + 1)
    assert upload("f.txt", data, "text/plain").status_code == 413


def test_upload_consumes_doc_upload_and_blocks_on_global_limit(monkeypatch, _override_deps):
    monkeypatch.setattr(main.settings, "global_daily_uploads", 1)
    first = upload("f.txt", b"hello", "text/plain")
    assert first.status_code == 200
    assert _override_deps.usage_rows[("global", "global", "doc_upload")] == 1

    second = upload("g.txt", b"world", "text/plain")
    assert second.status_code == 503
    assert second.headers.get("X-KC-Shutdown") == "daily-limit"
    assert second.json()["detail"]["code"] == "APP_DAILY_LIMIT_REACHED"


def test_upload_invalidates_project_cache_and_coalesces_commits(_override_deps) -> None:
    read_response_cache.set(
        f"documents:{TEST_PROJECT_UUID}",
        [{"doc_uuid": "stale-doc", "status": "ready"}],
        ttl=20.0,
        tags=(project_tag(TEST_PROJECT_UUID),),
    )
    resp = upload("fresh.txt", b"hello cache", "text/plain")
    assert resp.status_code == 200
    hit, _ = read_response_cache.get(f"documents:{TEST_PROJECT_UUID}")
    assert hit is False
    assert _override_deps.commit_count == 2


def test_duplicate_upload_skips_quota_and_storage(monkeypatch, _override_deps) -> None:
    _override_deps.existing_doc_uuid = "existing-doc-999"
    storage_called = False

    async def _fail_upload(*_a, **_kw):
        nonlocal storage_called
        storage_called = True
        raise AssertionError("upload_file must not run for duplicate uploads")

    monkeypatch.setattr(main, "upload_file", _fail_upload)
    resp = upload("dup.pdf", CONTENT[".pdf"], MIME[".pdf"])
    assert resp.status_code == 200
    assert resp.json()["duplicate"] is True
    assert storage_called is False
    assert _override_deps.usage_rows == {}


def test_storage_failure_refunds_quota_and_marks_failed(monkeypatch, _override_deps) -> None:
    async def _boom(*_a, **_kw):
        raise RuntimeError("s3 down")

    monkeypatch.setattr(main, "upload_file", _boom)
    resp = upload("fail.txt", b"hello", "text/plain")
    assert resp.status_code == 502
    assert any("UPDATE documents SET status = 'failed'" in sql for sql, _ in _override_deps.calls)
    assert not any("INSERT INTO jobs" in sql for sql, _ in _override_deps.calls)


def test_list_project_documents_uses_short_ttl_for_uploaded_and_pending() -> None:
    assert "uploaded" in main._IN_PROGRESS_DOC_STATUSES
    assert "pending" in main._IN_PROGRESS_DOC_STATUSES


def test_upload_requeues_cancelled_or_succeeded_job_and_resets_cancel_requested(_override_deps) -> None:
    resp = upload("reupload.txt", b"reupload body", "text/plain")
    assert resp.status_code == 200
    job_inserts = [sql for sql, _ in _override_deps.calls if "INSERT INTO jobs" in sql]
    assert job_inserts
    sql = job_inserts[-1]
    assert "'cancelled'" in sql and "'succeeded'" in sql
    assert "cancel_requested = false" in sql
