"""Tesseract OCR wrapper.

Tesseract is an *optional system dependency*: the Python package is installed
via requirements.txt, but the ``tesseract`` executable must be installed
separately. When it is missing, every caller receives a clear
``OcrUnavailable`` error and the application offers the safe fallback
(digital-PDF analysis or a completion guide) instead of pretending OCR worked.
"""

from __future__ import annotations

import logging
import os
import shutil
import threading

import config as app_config

logger = logging.getLogger("formsaathi.ocr")

try:
    import pytesseract
    from pytesseract import Output
except ImportError:  # pragma: no cover - dependency is required
    pytesseract = None
    Output = None

_STATE_LOCK = threading.Lock()
_STATE: dict | None = None

LANGUAGE_LABELS = {"en": "English", "hi": "Hindi", "both": "English + Hindi"}


class OcrUnavailable(Exception):
    """OCR cannot run on this machine (missing binary or language data)."""


def _candidate_paths():
    if app_config.TESSERACT_CMD:
        yield app_config.TESSERACT_CMD
    for path in app_config.TESSERACT_FALLBACKS:
        yield path
    found = shutil.which("tesseract")
    if found:
        yield found


def _initialise() -> dict:
    global _STATE
    if _STATE is not None:
        return _STATE

    state = {
        "available": False,
        "path": None,
        "version": None,
        "languages": [],
        "error": None,
    }
    if pytesseract is None:
        state["error"] = "pytesseract is not installed."
        _STATE = state
        return state

    binary = next((p for p in _candidate_paths() if p and os.path.isfile(p)), None)
    if binary:
        pytesseract.pytesseract.tesseract_cmd = binary
        state["path"] = binary

    try:
        state["version"] = str(pytesseract.get_tesseract_version())
        languages = pytesseract.get_languages(config="")
        state["languages"] = sorted(languages)
        state["available"] = True
        if "hin" not in languages:
            state["error"] = (
                "Hindi OCR data (hin.traineddata) is not installed; "
                "Hindi scans will fall back to English recognition."
            )
    except Exception as exc:  # tesseract missing or not executable
        state["error"] = (
            "Tesseract OCR is not installed. Scanned documents and photographs "
            "cannot be read until it is installed."
        )
        logger.info("Tesseract unavailable: %s", exc.__class__.__name__)
    _STATE = state
    return state


def status() -> dict:
    with _STATE_LOCK:
        return dict(_initialise())


def reset_status_cache() -> None:
    """Test helper: force re-detection of the Tesseract installation."""
    global _STATE
    with _STATE_LOCK:
        _STATE = None


def resolve_language(requested: str) -> tuple[str, str | None]:
    """Map a UI language choice to Tesseract language codes.

    Returns ``(lang_string, warning)``. Falls back to English when Hindi
    language data is missing.
    """
    state = status()
    if not state["available"]:
        raise OcrUnavailable(state.get("error") or "Tesseract is not available.")

    requested = (requested or "en").lower()
    installed = set(state["languages"])
    want = app_config.OCR_LANGUAGES.get(requested, "eng")
    warning = None

    parts = [part for part in want.split("+") if part]
    usable = [part for part in parts if part in installed]
    if len(usable) != len(parts):
        missing = [part for part in parts if part not in installed]
        warning = (
            "OCR language data missing for: "
            + ", ".join(missing)
            + ". Recognising with the available language instead."
        )
    if not usable:
        if "eng" in installed:
            usable = ["eng"]
        else:
            raise OcrUnavailable("Tesseract has no usable language data installed.")
    return "+".join(usable), warning


def confidence_threshold(language: str = "eng") -> float:
    """Mean-confidence threshold below which OCR output needs verification.

    Hindi OCR uses a higher threshold because printed Devanagari, and digits in
    particular, is less reliable than English recognition.
    """
    codes = {
        part.strip().lower()
        for part in str(language or "").split("+")
        if part.strip()
    }
    if "hin" in codes:
        return float(app_config.OCR_HINDI_WARNING_THRESHOLD)
    return float(app_config.OCR_WARNING_THRESHOLD)


def ocr_image(image, requested_lang: str = "en", scale: float = 4.0, psm: int = 6) -> dict:
    """Run OCR on a Pillow image.

    ``scale`` converts pixels back to PDF points (dpi / 72). Lines and words
    are returned with point coordinates so callers can place text on the page.
    """
    state = status()
    if not state["available"]:
        raise OcrUnavailable(state.get("error") or "Tesseract is not available.")

    lang, warning = resolve_language(requested_lang)
    try:
        data = pytesseract.image_to_data(
            image, lang=lang, config=f"--oem 3 --psm {psm}", output_type=Output.DICT
        )
    except Exception as exc:
        raise OcrUnavailable("OCR failed while reading this document.") from exc

    groups: dict[tuple, dict] = {}
    count = len(data.get("text", []))
    confidences = []
    for index in range(count):
        text = (data["text"][index] or "").strip()
        if not text:
            continue
        try:
            conf = float(data["conf"][index])
        except (TypeError, ValueError):
            conf = -1.0
        if conf < 0:
            continue
        confidences.append(conf)
        key = (
            data["block_num"][index],
            data["par_num"][index],
            data["line_num"][index],
        )
        left = float(data["left"][index]) / scale
        top = float(data["top"][index]) / scale
        width = float(data["width"][index]) / scale
        height = float(data["height"][index]) / scale
        entry = groups.setdefault(
            key,
            {"words": [], "bbox": [left, top, left + width, top + height], "confs": []},
        )
        entry["words"].append(text)
        entry["confs"].append(conf)
        bbox = entry["bbox"]
        bbox[0] = min(bbox[0], left)
        bbox[1] = min(bbox[1], top)
        bbox[2] = max(bbox[2], left + width)
        bbox[3] = max(bbox[3], top + height)

    lines = []
    for entry in groups.values():
        text = " ".join(entry["words"]).strip()
        if not text:
            continue
        lines.append(
            {
                "text": text,
                "bbox": [round(v, 2) for v in entry["bbox"]],
                "size": round((entry["bbox"][3] - entry["bbox"][1]) * 0.78, 2),
                "bold": False,
                "confidence": round(sum(entry["confs"]) / len(entry["confs"]), 1),
            }
        )
    lines.sort(key=lambda item: (round(item["bbox"][1], 1), item["bbox"][0]))

    return {
        "text": "\n".join(line["text"] for line in lines),
        "lines": lines,
        "language": lang,
        "warning": warning,
        "mean_confidence": round(sum(confidences) / len(confidences), 1) if confidences else 0.0,
    }
