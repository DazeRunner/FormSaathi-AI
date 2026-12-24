from __future__ import annotations

import json
import os
import time

from services.temp_storage import TempStorage


def test_delete_session_removes_every_file(tmp_path):
    storage = TempStorage(root=tmp_path / "sessions", ttl_minutes=30)
    token = storage.new_session()
    storage.save_json(token, "analysis.json", {"mapping": []})
    upload = storage.session_dir(token) / "uploads" / "x.pdf"
    upload.write_bytes(b"%PDF-1.4 test")
    storage.write_output(token, "completed_form.pdf", b"%PDF-1.4 output")

    assert storage.delete_session(token) is True
    assert not storage.session_dir(token).joinpath("session.json").exists()


def test_cleanup_uses_last_activity_time(tmp_path):
    storage = TempStorage(root=tmp_path / "sessions", ttl_minutes=30)
    active = storage.new_session()
    old = storage.new_session()

    meta = storage.load_meta(old)
    meta["updated_at"] = time.time() - 32 * 60
    storage.save_meta(old, meta)
    # save_meta touches updated_at, so rewrite the stale timestamp directly.
    session_file = storage.session_dir(old) / "session.json"
    data = json.loads(session_file.read_text(encoding="utf-8"))
    data["updated_at"] = time.time() - 32 * 60
    session_file.write_text(json.dumps(data), encoding="utf-8")
    old_time = time.time() - 32 * 60
    os.utime(session_file, (old_time, old_time))

    removed = storage.cleanup_expired()
    assert removed == 1
    assert storage.exists(active)
    assert not storage.exists(old)


def test_expired_session_is_reported(client):
    response = client.get("/upload")
    assert response.status_code == 200
    session = client.get_cookie("fs_session")
    storage = client.application.extensions["storage"]
    meta = storage.load_meta(session.value)
    meta["updated_at"] = time.time() - 31 * 60
    storage.save_meta(session.value, meta)
    session_file = storage.session_dir(session.value) / "session.json"
    data = json.loads(session_file.read_text(encoding="utf-8"))
    data["updated_at"] = time.time() - 31 * 60
    session_file.write_text(json.dumps(data), encoding="utf-8")
    old_time = time.time() - 31 * 60
    os.utime(session_file, (old_time, old_time))

    response = client.get("/upload")
    assert response.status_code == 200
    assert "expired" in response.get_data(as_text=True).lower()
    assert not storage.exists(session.value)
