"""Image preparation for OCR: grayscale, deskew, denoise, threshold.

OpenCV is used when available because it produces noticeably better OCR input
for phone photographs. If OpenCV is missing the function still returns a usable
grayscale image via Pillow, so the application degrades instead of failing.
"""

from __future__ import annotations

import logging

from PIL import Image, ImageFilter, ImageOps

logger = logging.getLogger("formsaathi.images")

try:  # OpenCV is optional at runtime, required for best results.
    import cv2
    import numpy as np
except ImportError:  # pragma: no cover - fallback path
    cv2 = None
    np = None


def load_image(path) -> Image.Image:
    with Image.open(path) as image:
        return ImageOps.exif_transpose(image).convert("RGB")


def _pil_fallback(image: Image.Image) -> Image.Image:
    gray = ImageOps.grayscale(image)
    gray = ImageOps.autocontrast(gray, cutoff=1)
    return gray.filter(ImageFilter.SHARPEN)


def _deskew(gray):
    """Estimate page skew and rotate to straighten text lines."""
    _, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    coords = cv2.findNonZero(binary)
    if coords is None:
        return gray, 0.0
    angle = cv2.minAreaRect(coords)[-1]
    if angle > 45:
        angle -= 90
    if angle < -45:
        angle += 90
    # Ignore tiny noise and wild estimates (portrait photos, stamp-heavy pages).
    if abs(angle) < 0.5 or abs(angle) > 12:
        return gray, 0.0
    height, width = gray.shape[:2]
    matrix = cv2.getRotationMatrix2D((width / 2, height / 2), angle, 1.0)
    rotated = cv2.warpAffine(
        gray, matrix, (width, height), flags=cv2.INTER_CUBIC, borderValue=255
    )
    return rotated, round(float(angle), 2)


def preprocess_for_ocr(image: Image.Image) -> tuple[Image.Image, dict]:
    """Return a cleaned grayscale image plus notes about what was done."""
    notes = {"deskew_angle": 0.0, "threshold": "none", "opencv": cv2 is not None}
    if cv2 is None or np is None:
        notes["threshold"] = "pillow-autocontrast"
        return _pil_fallback(image), notes

    array = np.array(image.convert("RGB"))
    gray = cv2.cvtColor(array, cv2.COLOR_RGB2GRAY)
    gray = cv2.fastNlMeansDenoising(gray, None, h=9, templateWindowSize=7, searchWindowSize=21)
    gray, angle = _deskew(gray)
    notes["deskew_angle"] = angle
    # Adaptive threshold copes with uneven phone-camera lighting.
    processed = cv2.adaptiveThreshold(
        gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 31, 15
    )
    processed = cv2.medianBlur(processed, 3)
    notes["threshold"] = "adaptive"
    return Image.fromarray(processed), notes
