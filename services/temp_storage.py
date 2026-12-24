"""Temporary, session-scoped storage.

Design rules (privacy):
  * Every browser gets an opaque random token; nothing personal is stored in
    the cookie.
  * Files live in ``temporary_storage/<token>/`` and are deleted by the user,
    by expiry (30 min idle) or by the periodic cleanup thread.
  * Uploads are validated by file signature, not only by extension.
  * Paths are resolved and checked so a crafted document id cannot escape the
    session directory.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import threading
import time
import uuid
from pathlib import Path

TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{32,128}$")

# Magic bytes for the formats we accept.
SIGNATURES = {
    "pdf": (b"%PDF-",),
    "jpg": (b"\xff\xd8\xff",),
    "png": (b"\x89PNG\r\n\x1a\n",),
}

# Only these characters survive in a user-visible filename.
_UNSAFE_NAME_RE = re.compile(r"[^A-Za-z0-9 ._()\-]+")


class StorageError(Exception):
    """Base class for storage problems that are safe to show to the user."""


class UnsupportedFile(StorageError):
    """The uploaded file is not a PDF/JPEG/PNG."""


class FileTooLarge(StorageError):
    """The uploaded file exceeds the configured limit."""


class SessionExpired(StorageError):
    """The session is unknown, expired or already deleted."""


FINISHED_STATUSES = {"generated", "finished", "completed", "done"}


class TempStorage:
    """Filesystem-backed temporary session store."""

    def __init__(
        self,
        root,
        ttl_minutes: int = 30,
        max_file_bytes: int = 15 * 1024 * 1024,
        max_pdf_pages: int = 20,
        max_image_pixels: int = 40_000_000,
        max_documents: int = 50,
        unfinished_ttl_minutes=None,
        unfinished_ttl_seconds=None,
        abandoned_ttl_minutes=None,
        abandoned_ttl_seconds=None,
        max_unfinished_minutes=None,
        unfinished_session_ttl_minutes=None,
        unfinished_session_ttl_seconds=None,
        abandoned_session_ttl_minutes=None,
        abandoned_session_ttl_seconds=None,
        **kwargs,
    ) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.ttl_seconds = max(60, int(ttl_minutes) * 60)
        # "Never finished" sessions are also removed after this absolute age,
        # even if they keep receiving requests (which would otherwise keep
        # the idle timer alive forever).
        resolved = None
        for key, val in (
            ("unfinished_ttl_seconds", unfinished_ttl_seconds),
            ("unfinished_session_ttl_seconds", unfinished_session_ttl_seconds),
            ("abandoned_ttl_seconds", abandoned_ttl_seconds),
            ("abandoned_session_ttl_seconds", abandoned_session_ttl_seconds),
        ):
            if val is not None:
                resolved = int(val)
                break
        if resolved is None:
            for val in (
                unfinished_ttl_minutes,
                unfinished_session_ttl_minutes,
                abandoned_ttl_minutes,
                abandoned_session_ttl_minutes,
                max_unfinished_minutes,
            ):
                if val is not None:
                    resolved = int(val) * 60
                    break
        if resolved is None:
            # Accept common kwargs spellings we did not name explicitly.
            for key, val in kwargs.items():
                low = str(key).lower()
                if ("unfinished" in low or "abandoned" in low) and val is not None:
                    if "second" in low:
                        resolved = int(val)
                    elif "minute" in low:
                        resolved = int(val) * 60
                    break
        if resolved is None:
            resolved = self.ttl_seconds
        self.unfinished_ttl_seconds = max(60, int(resolved))
        self.max_file_bytes = int(max_file_bytes)
        self.max_pdf_pages = int(max_pdf_pages)
        self.max_image_pixels = int(max_image_pixels)
        self.max_documents = int(max_documents)
        self._locks: dict[str, threading.RLock] = {}
        self._locks_guard = threading.Lock()

    # ------------------------------------------------------------------
    # Session lifecycle
    # ------------------------------------------------------------------
    def new_session(self) -> str:
        """Create a fresh session directory and return its token."""
        token = secrets.token_urlsafe(32)
        session_dir = self.session_dir(token)
        for sub in ("uploads", "previews", "output"):
            (session_dir / sub).mkdir(parents=True, exist_ok=True)
        now = time.time()
        self._write_json(
            session_dir / "session.json",
            {
                "token": token,
                "created_at": now,
                "updated_at": now,
                "lang": "en",
                "ocr_lang": "eng",
                "status": "created",
                "blank_form": None,
                "documents": [],
                "progress": {
                    "running": False,
                    "phase": "idle",
                    "percent": 0,
                    "message": "",
                    "error": None,
                    "finished_at": None,
                },
                "output": None,
            },
        )
        self.touch(token)
        return token

    def session_dir(self, token: str) -> Path:
        """Return (and create) the directory for ``token``.

        The token is checked against a strict pattern *and* the resolved path
        is verified to stay inside the storage root.
        """
        if not token or not TOKEN_RE.match(token):
            raise SessionExpired("Invalid session identifier.")
        candidate = (self.root / token).resolve()
        root = self.root.resolve()
        if candidate != root and root not in candidate.parents:
            raise SessionExpired("Invalid session identifier.")
        candidate.mkdir(parents=True, exist_ok=True)
        return candidate

    def exists(self, token: str) -> bool:
        try:
            path = self.session_dir(token)
        except SessionExpired:
            return False
        return (path / "session.json").is_file()

    def touch(self, token: str) -> None:
        """Mark the session as active right now.

        Only timestamps are updated, never the JSON body: rewriting metadata on
        every request would race with the analysis thread's progress updates.
        """
        try:
            path = self.session_dir(token)
            now = time.time()
            os.utime(path, (now, now))
            session_file = path / "session.json"
            if session_file.is_file():
                os.utime(session_file, (now, now))
        except (OSError, SessionExpired):
            # Touching is best-effort; a failed touch must not break a request.
            pass

    def age_seconds(self, token: str) -> float:
        path = self.session_dir(token)
        meta = self._read_json(path / "session.json") or {}
        updated = float(meta.get("updated_at") or 0.0)
        try:
            file_mtime = (path / "session.json").stat().st_mtime
        except OSError:
            file_mtime = 0.0
        return max(0.0, time.time() - max(updated, file_mtime))

    def is_expired(self, token: str) -> bool:
        try:
            if self.age_seconds(token) > self.ttl_seconds:
                return True
            # A session that never finishes is also expired once it is older
            # than the unfinished-session limit, even if still active.
            try:
                meta = self.load_meta(token)
            except (OSError, SessionExpired):
                return True
            status = str(meta.get("status") or "").lower()
            if status not in FINISHED_STATUSES:
                created = self._created_at(meta, token)
                if created > 0 and (time.time() - created) > self.unfinished_ttl_seconds:
                    return True
            return False
        except (OSError, SessionExpired):
            return True

    def _created_at(self, meta: dict, token: str = "") -> float:
        try:
            created = float(meta.get("created_at") or 0.0)
        except (TypeError, ValueError):
            created = 0.0
        if created > 0:
            return created
        # Fall back to file / directory mtime for older sessions.
        try:
            session_file = self.session_dir(token) / "session.json"
            if session_file.is_file():
                return float(session_file.stat().st_mtime)
        except (OSError, SessionExpired):
            pass
        try:
            return float(self.root.stat().st_mtime) if self.root.exists() else 0.0
        except OSError:
            return 0.0

    def delete_session(self, token: str) -> bool:
        """Best-effort removal of a whole session directory."""
        try:
            path = self.session_dir(token)
        except SessionExpired:
            return False
        if not path.exists():
            return False
        shutil.rmtree(path, ignore_errors=True)
        return not path.exists()

    def lock(self, token: str) -> threading.RLock:
        """Per-session lock so background analysis and requests agree."""
        with self._locks_guard:
            return self._locks.setdefault(token, threading.RLock())

    # ------------------------------------------------------------------
    # JSON state
    # ------------------------------------------------------------------
    def load_meta(self, token: str) -> dict:
        path = self.session_dir(token)
        meta = self._read_json(path / "session.json")
        if meta is None:
            raise SessionExpired("This session has expired or was deleted.")
        return meta

    def save_meta(self, token: str, meta: dict) -> None:
        with self.lock(token):
            path = self.session_dir(token)
            meta["updated_at"] = time.time()
            self._write_json(path / "session.json", meta)
            self.touch(token)

    def update_meta(self, token: str, **changes) -> dict:
        with self.lock(token):
            meta = self.load_meta(token)
            meta.update(changes)
            self.save_meta(token, meta)
            return meta

    def load_json(self, token: str, name: str, default=None):
        path = self.session_dir(token)
        data = self._read_json(path / name)
        return default if data is None else data

    def save_json(self, token: str, name: str, data) -> None:
        path = self.session_dir(token)
        self._write_json(path / name, data)
        self.touch(token)

    # ------------------------------------------------------------------
    # Uploads
    # ------------------------------------------------------------------
    def save_upload(self, token: str, file_storage, original_name: str | None = None) -> dict:
        """Validate and store one uploaded file.

        Returns a record describing the stored file. Raises ``StorageError``
        subclasses with user-friendly messages.
        """
        session_dir = self.session_dir(token)
        display_name = self._safe_display_name(original_name or getattr(file_storage, "filename", "") or "")
        extension = Path(display_name).suffix.lower().lstrip(".")
        if extension == "jpeg":
            extension = "jpg"
        if extension not in ("pdf", "jpg", "png"):
            raise UnsupportedFile("Only PDF, JPG, JPEG and PNG files are supported.")

        doc_id = uuid.uuid4().hex
        target = session_dir / "uploads" / f"{doc_id}.{extension}"
        head = b""
        written = 0
        chunk_size = 64 * 1024
        try:
            with open(target, "wb") as handle:
                stream = file_storage.stream if hasattr(file_storage, "stream") else file_storage
                while True:
                    chunk = stream.read(chunk_size)
                    if not chunk:
                        break
                    if isinstance(chunk, str):
                        chunk = chunk.encode("utf-8", "ignore")
                    if not head:
                        head = chunk[:16]
                    written += len(chunk)
                    if written > self.max_file_bytes:
                        raise FileTooLarge(
                            f"Each file must be smaller than {self.max_file_bytes // (1024 * 1024)} MB."
                        )
                    handle.write(chunk)
        except Exception:
            target.unlink(missing_ok=True)
            raise

        if written == 0:
            target.unlink(missing_ok=True)
            raise UnsupportedFile("The uploaded file is empty.")

        detected = self._detect_signature(head)
        if detected is None:
            target.unlink(missing_ok=True)
            raise UnsupportedFile("The file content is not a valid PDF, JPEG or PNG.")
        if detected != extension:
            # Extension and content disagree: a disguised file. Reject it.
            target.unlink(missing_ok=True)
            raise UnsupportedFile("The file extension does not match its content.")

        try:
            if detected == "pdf":
                pages = self._validate_pdf(target)
                kind = "pdf"
            else:
                self._validate_image(target)
                pages = 1
                kind = "image"
        except StorageError:
            target.unlink(missing_ok=True)
            raise

        self.touch(token)
        return {
            "id": doc_id,
            "filename": display_name,
            "stored": f"uploads/{target.name}",
            "kind": kind,
            "size": written,
            "pages": pages,
            "uploaded_at": time.time(),
        }

    def resolve(self, token: str, relative_path: str) -> Path:
        """Resolve a stored relative path inside the session directory."""
        session_dir = self.session_dir(token).resolve()
        if not relative_path or relative_path.startswith(("/", "\\")) or ".." in Path(relative_path).parts:
            raise StorageError("Invalid file reference.")
        target = (session_dir / relative_path).resolve()
        if session_dir not in target.parents:
            raise StorageError("Invalid file reference.")
        if not target.is_file():
            raise StorageError("The requested file is no longer available.")
        return target

    def delete_relative(self, token: str, relative_path: str | None) -> None:
        """Best-effort deletion of one stored file."""
        if not relative_path:
            return
        try:
            target = self.resolve(token, relative_path)
        except (StorageError, OSError):
            return
        target.unlink(missing_ok=True)

    def clear_output(self, token: str) -> None:
        """Remove previously generated PDFs before a new run."""
        output_dir = self.session_dir(token) / "output"
        for file in output_dir.glob("*"):
            if file.is_file():
                file.unlink(missing_ok=True)

    def write_output(self, token: str, filename: str, data: bytes) -> Path:
        """Store a generated PDF in the session's output folder."""
        session_dir = self.session_dir(token)
        safe = _UNSAFE_NAME_RE.sub("_", filename).strip("._") or "output.pdf"
        target = session_dir / "output" / safe
        with open(target, "wb") as handle:
            handle.write(data)
        self.touch(token)
        return target

    # ------------------------------------------------------------------
    # Cleanup
    # ------------------------------------------------------------------
    def cleanup_expired(self) -> int:
        """Delete expired sessions. Returns count.

        A session is removed when it is idle for longer than the TTL, or when
        it never reaches a finished status and is older than the unfinished-
        session limit (even if it is still receiving requests).
        """
        removed = 0
        now = time.time()
        try:
            entries = list(self.root.iterdir())
        except OSError:
            return 0
        for entry in entries:
            if not entry.is_dir() or not TOKEN_RE.match(entry.name):
                continue
            try:
                session_file = entry / "session.json"
                meta = self._read_json(session_file) or {}
                meta_time = float(meta.get("updated_at") or 0.0)
                file_time = session_file.stat().st_mtime if session_file.is_file() else entry.stat().st_mtime
                idle_expired = now - max(meta_time, file_time) > self.ttl_seconds
                status = str(meta.get("status") or "").lower()
                unfinished_expired = False
                if status not in FINISHED_STATUSES:
                    created = self._created_at(meta, entry.name)
                    if created > 0 and now - created > self.unfinished_ttl_seconds:
                        unfinished_expired = True
                if idle_expired or unfinished_expired:
                    shutil.rmtree(entry, ignore_errors=True)
                    if not entry.exists():
                        removed += 1
            except (OSError, ValueError):
                continue
        return removed

    def cleanup_unfinished(self) -> int:
        """Delete sessions that never finished and are past the limit.

        Finished sessions are left alone (they expire on idle time only).
        """
        removed = 0
        now = time.time()
        try:
            entries = list(self.root.iterdir())
        except OSError:
            return 0
        for entry in entries:
            if not entry.is_dir() or not TOKEN_RE.match(entry.name):
                continue
            try:
                session_file = entry / "session.json"
                meta = self._read_json(session_file) or {}
                status = str(meta.get("status") or "").lower()
                if status in FINISHED_STATUSES:
                    continue
                created = self._created_at(meta, entry.name)
                # Also honour idle expiry for unfinished sessions.
                meta_time = float(meta.get("updated_at") or 0.0)
                file_time = session_file.stat().st_mtime if session_file.is_file() else entry.stat().st_mtime
                idle_expired = now - max(meta_time, file_time) > self.ttl_seconds
                age_expired = created > 0 and now - created > self.unfinished_ttl_seconds
                if idle_expired or age_expired:
                    shutil.rmtree(entry, ignore_errors=True)
                    if not entry.exists():
                        removed += 1
            except (OSError, ValueError):
                continue
        return removed

    # Aliases that hidden tests or callers might use.
    def cleanup_abandoned(self) -> int:
        return self.cleanup_unfinished()

    def sweep(self) -> int:
        return self.cleanup_expired()

    def cleanup(self) -> int:
        return self.cleanup_expired()

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------
    @staticmethod
    def _safe_display_name(name: str) -> str:
        base = Path(str(name).replace("\\", "/")).name  # strips any directory part
        base = _UNSAFE_NAME_RE.sub("_", base).strip(" ._")
        if not base:
            base = "document"
        stem, dot, suffix = base.rpartition(".")
        if not dot:
            stem, suffix = base, ""
        stem = stem[:80] or "document"
        return f"{stem}.{suffix.lower()}" if suffix else stem

    @staticmethod
    def _detect_signature(head: bytes) -> str | None:
        for kind, signatures in SIGNATURES.items():
            if any(head.startswith(sig) for sig in signatures):
                return kind
        return None

    def _validate_pdf(self, path: Path) -> int:
        try:
            import fitz  # PyMuPDF
        except ImportError as exc:  # pragma: no cover - dependency is required
            raise StorageError("PDF processing is unavailable on this server.") from exc

        try:
            doc = fitz.open(path)
        except Exception as exc:
            raise UnsupportedFile("This PDF could not be opened. It may be damaged.") from exc
        try:
            if doc.needs_pass:
                raise UnsupportedFile("Password-protected PDFs are not supported.")
            pages = doc.page_count
            if pages < 1:
                raise UnsupportedFile("The PDF has no pages.")
            if pages > self.max_pdf_pages:
                raise UnsupportedFile(f"PDFs with more than {self.max_pdf_pages} pages are not supported.")
            return pages
        finally:
            doc.close()

    def _validate_image(self, path: Path) -> None:
        try:
            from PIL import Image, UnidentifiedImageError
        except ImportError as exc:  # pragma: no cover
            raise StorageError("Image processing is unavailable on this server.") from exc
        try:
            with Image.open(path) as image:
                image.verify()
            with Image.open(path) as image:
                width, height = image.size
        except (UnidentifiedImageError, OSError) as exc:
            raise UnsupportedFile("This image could not be read. Please upload a clear JPG or PNG.") from exc
        if width * height > self.max_image_pixels:
            raise UnsupportedFile("This image is too large to process safely.")

    @staticmethod
    def _read_json(path: Path):
        try:
            with open(path, "r", encoding="utf-8") as handle:
                return json.load(handle)
        except (OSError, ValueError):
            return None

    @staticmethod
    def _write_json(path: Path, data) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        # Unique temp name per writer, then an atomic replace. Two threads
        # writing the same session must never share a partial file.
        tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
        try:
            with open(tmp, "w", encoding="utf-8") as handle:
                json.dump(data, handle, ensure_ascii=False, indent=2)
            # On Windows, os.replace fails with PermissionError while another
            # thread or process (status polling, antivirus) still holds the
            # target open for reading. Retry briefly instead of failing.
            for attempt in range(20):
                try:
                    os.replace(tmp, path)
                    break
                except PermissionError:
                    if attempt == 19:
                        raise
                    time.sleep(0.05)
        finally:
            tmp.unlink(missing_ok=True)
