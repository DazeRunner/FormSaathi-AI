"""PDF text, coordinate and form-widget extraction with PyMuPDF."""

from __future__ import annotations

import logging
from pathlib import Path

import fitz  # PyMuPDF
from PIL import Image, ImageOps

logger = logging.getLogger("formsaathi.pdf")


class PdfError(Exception):
    """Raised when a PDF cannot be read."""


def open_document(path):
    try:
        return fitz.open(path)
    except Exception as exc:
        raise PdfError("This PDF could not be opened.") from exc


def page_lines(page) -> list[dict]:
    """Return text lines with bounding boxes in PDF points (top-left origin)."""
    lines: list[dict] = []
    try:
        data = page.get_text("dict")
    except Exception:  # pragma: no cover - corrupt page
        return lines

    for block in data.get("blocks", []):
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            spans = line.get("spans", [])
            text = "".join(span.get("text", "") for span in spans)
            if not text.strip():
                continue
            sizes = [float(span.get("size", 0)) for span in spans if span.get("size")]
            fonts = " ".join(str(span.get("font", "")) for span in spans).lower()
            lines.append(
                {
                    "text": text.strip(),
                    "bbox": [round(v, 2) for v in line.get("bbox", (0, 0, 0, 0))],
                    "size": round(max(sizes), 2) if sizes else 0.0,
                    "bold": "bold" in fonts or "black" in fonts,
                    "confidence": 100.0,
                }
            )
    # Reading order, top-to-bottom then left-to-right.
    lines.sort(key=lambda item: (round(item["bbox"][1], 1), item["bbox"][0]))
    return lines


def extract_pages(path, max_pages: int = 20) -> list[dict]:
    """Extract every page's text and line boxes."""
    pages: list[dict] = []
    with open_document(path) as doc:
        for index, page in enumerate(doc):
            if index >= max_pages:
                break
            lines = page_lines(page)
            pages.append(
                {
                    "index": index,
                    "width": round(page.rect.width, 2),
                    "height": round(page.rect.height, 2),
                    "rotation": page.rotation,
                    "text": "\n".join(line["text"] for line in lines),
                    "lines": lines,
                }
            )
    return pages


def document_text(pages) -> str:
    return "\n".join(page.get("text", "") for page in pages)


def has_text_layer(pages, min_chars: int = 45) -> bool:
    stripped = "".join(page.get("text", "") for page in pages).strip()
    return len(stripped) >= min_chars


def extract_widgets(path) -> list[dict]:
    """Return AcroForm widgets (fillable PDF fields) with page rectangles."""
    widgets: list[dict] = []
    with open_document(path) as doc:
        for index, page in enumerate(doc):
            try:
                found = list(page.widgets() or [])
            except Exception:  # pragma: no cover - malformed form
                continue
            for widget in found:
                rect = widget.rect
                widgets.append(
                    {
                        "page": index,
                        "name": getattr(widget, "field_name", "") or "",
                        "label": getattr(widget, "field_label", "") or "",
                        "field_type": getattr(widget, "field_type_string", "Text") or "Text",
                        "rect": [round(rect.x0, 2), round(rect.y0, 2), round(rect.x1, 2), round(rect.y1, 2)],
                        "value": getattr(widget, "field_value", None),
                        "choices": list(getattr(widget, "choice_values", None) or []),
                    }
                )
    return widgets


def render_page(path, index: int = 0, dpi: int = 200) -> Image.Image:
    """Rasterise one PDF page and return a Pillow RGB image."""
    with open_document(path) as doc:
        if index < 0 or index >= doc.page_count:
            raise PdfError("Requested page does not exist.")
        page = doc[index]
        pixmap = page.get_pixmap(matrix=fitz.Matrix(dpi / 72.0, dpi / 72.0), alpha=False)
        image = Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)
        return image


def load_image(path) -> Image.Image:
    """Open a photo or scan, honouring EXIF orientation."""
    with Image.open(path) as image:
        upright = ImageOps.exif_transpose(image)
        return upright.convert("RGB")


def save_preview(source_path, kind: str, destination, max_width: int = 900, dpi: int = 130) -> bool:
    """Write a PNG thumbnail for an uploaded PDF or image.

    Returns True when a preview was produced. Preview generation never blocks
    the upload itself; on failure the caller simply shows a generic icon.
    """
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    try:
        if kind == "pdf":
            image = render_page(source_path, 0, dpi=dpi)
        else:
            image = load_image(source_path)
        image.thumbnail((max_width, max_width * 2), Image.LANCZOS)
        if image.mode not in ("RGB", "L"):
            image = image.convert("RGB")
        image.save(destination, format="PNG", optimize=True)
        return True
    except Exception as exc:  # pragma: no cover - best effort
        logger.warning("Preview generation failed: %s", exc.__class__.__name__)
        return False


def page_size(path, index: int = 0) -> tuple[float, float]:
    with open_document(path) as doc:
        page = doc[index]
        return page.rect.width, page.rect.height
