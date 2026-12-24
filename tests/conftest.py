"""Shared pytest fixtures for FormSaathi AI."""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from config import Config  # noqa: E402
from app import create_app  # noqa: E402

SAMPLES = ROOT / "sample_documents"


class TestingConfig(Config):
    TESTING = True
    SECRET_KEY = "formsaathi-test-secret"
    SESSION_TTL_MINUTES = 30
    CLEANUP_INTERVAL_SECONDS = 3600
    MAX_CONTENT_LENGTH = 30 * 1024 * 1024


@pytest.fixture
def app(tmp_path):
    class AppConfig(TestingConfig):
        TEMP_ROOT = str(tmp_path / "temporary_storage")
        FONT_PATH = str(ROOT / "static" / "fonts" / "NotoSansDevanagari-Regular.ttf")

    application = create_app(AppConfig)
    yield application


@pytest.fixture
def client(app):
    return app.test_client()


def csrf_token(client) -> str:
    """Load the upload page and scrape the session's CSRF token."""
    response = client.get("/upload")
    assert response.status_code == 200
    match = re.search(r'name="csrf_token" value="([^"]+)"', response.get_data(as_text=True))
    assert match is not None, "CSRF token not found on the upload page"
    return match.group(1)


def upload_pdf(client, token: str, url: str, field_name: str, filename: str):
    path = SAMPLES / filename
    with open(path, "rb") as handle:
        return client.post(
            url,
            data={"csrf_token": token, field_name: (handle, filename)},
            content_type="multipart/form-data",
            follow_redirects=False,
        )


def upload_many(client, token: str, url: str, field_name: str, filenames: list[str]):
    files = []
    handles = []
    try:
        for filename in filenames:
            handle = open(SAMPLES / filename, "rb")
            handles.append(handle)
            files.append((handle, filename))
        return client.post(
            url,
            data={"csrf_token": token, field_name: files},
            content_type="multipart/form-data",
            follow_redirects=False,
        )
    finally:
        for handle in handles:
            handle.close()
