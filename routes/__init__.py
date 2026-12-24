"""HTTP route package.

Each module owns one stage of the workflow. Helpers here translate storage
errors into user-facing messages and validate redirect targets.
"""

from __future__ import annotations

from flask import current_app

from services.i18n import translate
from services.temp_storage import FileTooLarge, SessionExpired, StorageError, UnsupportedFile


def friendly_upload_error(exc: Exception, lang: str) -> str:
    if isinstance(exc, FileTooLarge):
        max_mb = current_app.config["MAX_FILE_BYTES"] // (1024 * 1024)
        return translate("error_file_too_large", lang, max_mb=max_mb)
    if isinstance(exc, UnsupportedFile):
        return translate("error_unsupported_file", lang)
    if isinstance(exc, SessionExpired):
        return translate("error_session_expired", lang)
    if isinstance(exc, StorageError):
        return str(exc)
    return translate("error_upload", lang)


def valid_next_url(value: str | None) -> str:
    """Only allow same-site relative redirects."""
    if not value or not isinstance(value, str):
        return "/"
    if not value.startswith("/") or value.startswith("//") or value.startswith("/\\"):
        return "/"
    return value


def human_size(size: int | float | None) -> str:
    try:
        size = float(size or 0)
    except (TypeError, ValueError):
        return "-"
    for unit in ("B", "KB", "MB"):
        if size < 1024 or unit == "MB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} MB"
