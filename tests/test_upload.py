from __future__ import annotations

import json
import os
import time
from io import BytesIO

import pytest
from werkzeug.datastructures import FileStorage

from services.temp_storage import (
    FileTooLarge,
    StorageError,
    TempStorage,
    UnsupportedFile,
)
from tests.conftest import SAMPLES, csrf_token, upload_pdf


@pytest.fixture
def storage(tmp_path):
    return TempStorage(root=tmp_path / "sessions", ttl_minutes=30)


def make_upload(data: bytes, filename: str) -> FileStorage:
    return FileStorage(stream=BytesIO(data), filename=filename)


def test_home_page_renders(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "FormSaathi AI" in response.get_data(as_text=True)


def test_upload_page_creates_opaque_session(client):
    response = client.get("/upload")
    assert response.status_code == 200
    cookie = client.get_cookie("fs_session")
    assert cookie is not None
    assert len(cookie.value) >= 32
    assert "Aarav" not in cookie.value


def test_disguised_pdf_is_rejected(storage):
    token = storage.new_session()
    with pytest.raises(UnsupportedFile):
        storage.save_upload(token, make_upload(b"<html>not a pdf</html>", "form.pdf"))


def test_png_content_named_pdf_is_rejected(storage):
    token = storage.new_session()
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 64
    with pytest.raises(UnsupportedFile):
        storage.save_upload(token, make_upload(png, "form.pdf"))


def test_unsupported_extension_is_rejected(storage):
    token = storage.new_session()
    with pytest.raises(UnsupportedFile):
        storage.save_upload(token, make_upload(b"hello", "notes.txt"))


def test_file_size_limit_is_enforced(tmp_path):
    small = TempStorage(root=tmp_path / "sessions", max_file_bytes=100)
    token = small.new_session()
    with open(SAMPLES / "marksheet_10th.pdf", "rb") as handle:
        with pytest.raises(FileTooLarge):
            small.save_upload(token, FileStorage(stream=handle, filename="big.pdf"))


def test_valid_pdf_is_stored(storage):
    token = storage.new_session()
    with open(SAMPLES / "marksheet_10th.pdf", "rb") as handle:
        record = storage.save_upload(token, FileStorage(stream=handle, filename="marksheet.pdf"))
    assert record["kind"] == "pdf"
    assert record["pages"] == 1
    assert storage.resolve(token, record["stored"]).is_file()


def test_unsafe_filename_is_sanitised(storage):
    token = storage.new_session()
    with open(SAMPLES / "marksheet_10th.pdf", "rb") as handle:
        record = storage.save_upload(
            token, FileStorage(stream=handle, filename="../../evil name.pdf")
        )
    assert record["stored"].startswith("uploads/")
    assert ".." not in record["stored"]
    assert ".." not in record["filename"]
    assert "/" not in record["filename"]
    assert record["filename"].endswith(".pdf")


def test_path_traversal_is_blocked(storage):
    token = storage.new_session()
    with pytest.raises(StorageError):
        storage.resolve(token, "../other-session/file.pdf")
    with pytest.raises(StorageError):
        storage.resolve(token, "..\\..\\windows\\win.ini")
    with pytest.raises(StorageError):
        storage.resolve(token, "/etc/passwd")


def test_invalid_token_is_rejected(storage):
    with pytest.raises(StorageError):
        storage.session_dir("../../etc")


def test_upload_route_rejects_invalid_file(client):
    token = csrf_token(client)
    response = client.post(
        "/upload/form",
        data={"csrf_token": token, "form_file": (BytesIO(b"not a pdf"), "form.pdf")},
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert response.status_code == 200
    session = client.get_cookie("fs_session")
    meta = client.application.extensions["storage"].load_meta(session.value)
    assert meta["blank_form"] is None


def test_upload_route_accepts_sample_form(client):
    token = csrf_token(client)
    response = upload_pdf(client, token, "/upload/form", "form_file", "blank_scholarship_form.pdf")
    assert response.status_code == 302
    session = client.get_cookie("fs_session")
    meta = client.application.extensions["storage"].load_meta(session.value)
    assert meta["blank_form"]["kind"] == "pdf"
    assert meta["blank_form"]["preview"].startswith("previews/")


def test_cleanup_removes_expired_sessions(tmp_path):
    storage = TempStorage(root=tmp_path / "sessions", ttl_minutes=30)
    token = storage.new_session()
    storage.save_json(token, "analysis.json", {"secret": "temporary"})
    session_file = storage.session_dir(token) / "session.json"
    meta = json.loads(session_file.read_text(encoding="utf-8"))
    meta["updated_at"] = time.time() - 31 * 60
    session_file.write_text(json.dumps(meta), encoding="utf-8")
    old = time.time() - 31 * 60
    os.utime(session_file, (old, old))

    assert storage.cleanup_expired() == 1
    assert not storage.session_dir(token).joinpath("session.json").exists()
