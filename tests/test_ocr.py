from __future__ import annotations

import pytest
from PIL import Image

from services import image_processor, ocr_engine


def test_preprocessing_keeps_dimensions_and_returns_notes():
    image = Image.new("RGB", (620, 320), "white")
    processed, notes = image_processor.preprocess_for_ocr(image)
    assert processed.size == image.size
    assert processed.mode in ("L", "RGB")
    assert "deskew_angle" in notes
    assert notes["opencv"] in (True, False)


def test_hindi_ocr_threshold_is_stricter_than_english():
    english = ocr_engine.confidence_threshold("eng")
    hindi = ocr_engine.confidence_threshold("hin")
    assert hindi > english
    assert hindi >= 80
    # Selecting both languages must use the stricter Hindi threshold.
    assert ocr_engine.confidence_threshold("eng+hin") == hindi


def test_ocr_status_shape():
    status = ocr_engine.status()
    assert set(status) >= {"available", "languages", "path", "version", "error"}
    assert isinstance(status["languages"], list)


def test_ocr_reports_unavailable_instead_of_faking_results():
    status = ocr_engine.status()
    if status["available"]:
        language, warning = ocr_engine.resolve_language("en")
        assert "eng" in language
        return
    with pytest.raises(ocr_engine.OcrUnavailable):
        ocr_engine.resolve_language("en")
    with pytest.raises(ocr_engine.OcrUnavailable):
        ocr_engine.ocr_image(Image.new("RGB", (80, 40), "white"), "en")
