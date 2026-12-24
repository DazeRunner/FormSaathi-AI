"""Central configuration for FormSaathi AI.

Every value can be overridden with an environment variable so the same code
runs locally and on a server without editing source files.
"""

import os
import secrets
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


class Config:
    """Application configuration.

    Privacy note: SECRET_KEY is only used to protect the anti-CSRF token and
    the session cookie signature. Sessions themselves live server-side; the
    browser only receives an opaque random identifier.
    """

    # --- Flask core -------------------------------------------------------
    SECRET_KEY = os.environ.get("FORMSAATHI_SECRET_KEY") or secrets.token_hex(32)
    JSON_AS_ASCII = False
    TESTING = False

    # --- Paths ------------------------------------------------------------
    BASE_DIR = str(PROJECT_DIR)
    DATA_DIR = str(PROJECT_DIR / "data")
    TEMP_ROOT = os.environ.get("FORMSAATHI_TEMP_DIR") or str(PROJECT_DIR / "temporary_storage")
    SAMPLE_DIR = str(PROJECT_DIR / "sample_documents")
    FONT_PATH = str(PROJECT_DIR / "static" / "fonts" / "NotoSansDevanagari-Regular.ttf")
    SYSTEM_DEVANAGARI_FONTS = (
        r"C:\Windows\Fonts\Nirmala.ttf",
        r"C:\Windows\Fonts\Mangal.ttf",
        "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf",
        "/usr/share/fonts/truetype/lohit-devanagari/Lohit-Devanagari.ttf",
    )

    # --- Upload limits ----------------------------------------------------
    # Flask rejects requests larger than this (bytes).
    MAX_CONTENT_LENGTH = _env_int("FORMSAATHI_MAX_REQUEST_BYTES", 30 * 1024 * 1024)
    MAX_FILE_BYTES = _env_int("FORMSAATHI_MAX_FILE_BYTES", 15 * 1024 * 1024)
    MAX_SUPPORTING_DOCUMENTS = _env_int("FORMSAATHI_MAX_DOCUMENTS", 6)
    MAX_PDF_PAGES = _env_int("FORMSAATHI_MAX_PDF_PAGES", 20)
    MAX_IMAGE_PIXELS = _env_int("FORMSAATHI_MAX_IMAGE_PIXELS", 40_000_000)
    ALLOWED_EXTENSIONS = ("pdf", "jpg", "jpeg", "png")

    # --- Session privacy --------------------------------------------------
    SESSION_TTL_MINUTES = _env_int("FORMSAATHI_SESSION_TTL_MINUTES", 30)
    # Sessions that never reach a finished state are also removed after this
    # many minutes, even if they keep receiving requests.
    UNFINISHED_SESSION_TTL_MINUTES = _env_int("FORMSAATHI_UNFINISHED_SESSION_TTL_MINUTES", 30)
    CLEANUP_INTERVAL_SECONDS = _env_int("FORMSAATHI_CLEANUP_INTERVAL", 300)
    SESSION_COOKIE_NAME = "fs_session"
    # Turn this on when the app is served over HTTPS.
    SESSION_COOKIE_SECURE = _env_bool("FORMSAATHI_SECURE_COOKIES", False)
    SESSION_COOKIE_SAMESITE = "Lax"
    MAX_FORM_PAGES_FOR_OCR = _env_int("FORMSAATHI_MAX_OCR_PAGES", 6)

    # --- OCR --------------------------------------------------------------
    OCR_DPI = _env_int("FORMSAATHI_OCR_DPI", 300)
    OCR_LANGUAGES = {"en": "eng", "hi": "hin", "both": "eng+hin"}
    # Mean OCR confidence below these values is treated as unreliable.
    # Hindi is stricter: printed Devanagari, especially digits, is measurably
    # less accurate than English on the same scans.
    OCR_WARNING_THRESHOLD = _env_int("FORMSAATHI_OCR_WARNING_THRESHOLD", 55)
    OCR_HINDI_WARNING_THRESHOLD = _env_int("FORMSAATHI_OCR_HINDI_WARNING_THRESHOLD", 82)
    TESSERACT_CMD = os.environ.get("TESSERACT_CMD", "")
    TESSERACT_FALLBACKS = (
        r"C:\Program Files\Tesseract-OCR\tesseract.exe",
        r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
        os.path.expanduser(r"~\AppData\Local\Programs\Tesseract-OCR\tesseract.exe"),
        "/usr/bin/tesseract",
        "/usr/local/bin/tesseract",
        "/opt/homebrew/bin/tesseract",
    )

    # --- PDF output -------------------------------------------------------
    PDF_MIN_FONT_SIZE = 6.0
    PDF_DEFAULT_FONT_SIZE = 9.0
    PDF_MAX_TEXT_LENGTH = 600

    # Text that must never be auto-filled on a government form.
    NON_FILLABLE_LABELS = (
        "signature", "sign", "photograph", "photo", "thumb impression",
        "office use", "for office use", "seal", "हस्ताक्षर", "फोटो", "अंगूठा",
    )


# Module-level aliases for services that read settings without the class.
TESSERACT_CMD = Config.TESSERACT_CMD
TESSERACT_FALLBACKS = Config.TESSERACT_FALLBACKS
OCR_LANGUAGES = Config.OCR_LANGUAGES
OCR_DPI = Config.OCR_DPI
OCR_WARNING_THRESHOLD = Config.OCR_WARNING_THRESHOLD
OCR_HINDI_WARNING_THRESHOLD = Config.OCR_HINDI_WARNING_THRESHOLD
