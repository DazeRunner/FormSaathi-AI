"""End-to-end analysis pipeline.

Runs in a background thread started by the ``/analyse`` route. Progress is
written to the session's ``session.json`` and polled by the processing page.

Privacy: extracted text is kept only in memory. The stored analysis contains
the fields, the extracted values and short source snippets needed for review -
never the full OCR text.
"""

from __future__ import annotations

import logging
import time
from pathlib import Path

import fitz
from PIL import Image

from config import Config
from services import (
    document_classifier,
    field_mapper,
    form_field_detector,
    image_processor,
    information_extractor,
    ocr_engine,
    pdf_extractor,
)
from services.rules import document_rules

logger = logging.getLogger("formsaathi.pipeline")


class AnalysisError(Exception):
    """A user-actionable analysis failure."""


def _progress(storage, token: str, **fields) -> None:
    with storage.lock(token):
        meta = storage.load_meta(token)
        progress = dict(meta.get("progress") or {})
        progress.update(fields)
        meta["progress"] = progress
        storage.save_meta(token, meta)


def _image_to_pdf(storage, token: str, record: dict) -> Path:
    """Wrap an uploaded photo/scan in a PDF so coordinates stay meaningful."""
    source = storage.resolve(token, record["stored"])
    target = source.with_name(source.stem + "_page.pdf")
    if target.exists():
        return target
    with Image.open(source) as image:
        width_px, height_px = image.size
    scale = min(72.0 / 300.0, 842.0 / max(width_px, 1))
    width_pt, height_pt = width_px * scale, height_px * scale
    doc = fitz.open()
    page = doc.new_page(width=width_pt, height=height_pt)
    page.insert_image(page.rect, filename=str(source))
    doc.save(str(target))
    doc.close()
    return target


def prepare_form_pdf(storage, token: str, record: dict) -> Path:
    if record.get("kind") == "pdf":
        return storage.resolve(token, record["stored"])
    return _image_to_pdf(storage, token, record)


def _ocr_pages(pdf_path, page_count: int, language: str, max_pages: int, apply_preprocessing: bool = True) -> list[dict]:
    """OCR selected pages and return line boxes in PDF points."""
    pages = []
    state = ocr_engine.status()
    if not state["available"]:
        raise ocr_engine.OcrUnavailable(state.get("error") or "Tesseract is not available.")

    limit = min(page_count, max_pages)
    for index in range(limit):
        image = pdf_extractor.render_page(pdf_path, index, dpi=Config.OCR_DPI)
        notes = {}
        if apply_preprocessing:
            image, notes = image_processor.preprocess_for_ocr(image)
        result = ocr_engine.ocr_image(image, language, scale=Config.OCR_DPI / 72.0)
        width, height = pdf_extractor.page_size(pdf_path, index)
        lines = []
        for line in result["lines"]:
            line = dict(line)
            line["page"] = index
            lines.append(line)
        pages.append(
            {
                "index": index,
                "width": width,
                "height": height,
                "text": result["text"],
                "lines": lines,
                "mean_confidence": result["mean_confidence"],
                "ocr_language": result.get("language"),
                "ocr_warning": result.get("warning"),
                "preprocess": notes,
            }
        )
    return pages


def _analyse_supporting_document(storage, token: str, record: dict, language: str, wanted: list[str]) -> dict:
    path = storage.resolve(token, record["stored"])
    warnings: list[str] = []
    method = "digital"
    pages: list[dict] = []

    if record.get("kind") == "pdf":
        pages = pdf_extractor.extract_pages(path, max_pages=Config.MAX_PDF_PAGES)
        if not pdf_extractor.has_text_layer(pages):
            method = "ocr"
            try:
                pages = _ocr_pages(path, len(pages) or 1, language, max_pages=3)
            except ocr_engine.OcrUnavailable as exc:
                warnings.append(str(exc))
                pages = []
            except Exception:
                logger.exception("OCR failed for a supporting document")
                warnings.append("This document could not be read by OCR.")
                pages = []
        else:
            for index, page in enumerate(pages):
                page["page"] = index
    else:
        method = "ocr"
        try:
            image = image_processor.preprocess_for_ocr(image_processor.load_image(path))[0]
            result = ocr_engine.ocr_image(image, language, scale=1.0)
            lines = [dict(line, page=0) for line in result["lines"]]
            pages = [
                {
                    "index": 0,
                    "width": 0,
                    "height": 0,
                    "text": result["text"],
                    "lines": lines,
                    "mean_confidence": result["mean_confidence"],
                    "ocr_language": result.get("language"),
                    "ocr_warning": result.get("warning"),
                }
            ]
            if result.get("warning"):
                warnings.append(result["warning"])
        except ocr_engine.OcrUnavailable as exc:
            warnings.append(str(exc))
            pages = []
        except Exception:
            logger.exception("Image OCR failed")
            warnings.append("This image could not be read.")
            pages = []

    text = pdf_extractor.document_text(pages) if pages else ""
    classification = document_classifier.classify(text)
    # The user can correct the predicted category; a valid override (including
    # "unknown", which skips the document) wins over the rule-based guess.
    override = record.get("category_override")
    categories = document_rules().get("categories", {})
    if override == "unknown" or override in categories:
        classification = {
            **classification,
            "category": override,
            "confidence": 1.0 if override in categories else 0.0,
            "label_en": document_classifier.category_label(override, "en"),
            "label_hi": document_classifier.category_label(override, "hi"),
        }
    if classification["category"] == "unknown":
        warnings.append(
            "The document type could not be recognised from its text. It was not used for extraction."
        )
    if not text.strip() and method == "ocr":
        warnings.append("No readable text was found in this document.")

    ocr_language = None
    mean_ocr_confidence = 0.0
    if method == "ocr" and pages:
        ocr_language = pages[0].get("ocr_language") or language
        mean_ocr_confidence = sum(
            float(page.get("mean_confidence") or 0) for page in pages
        ) / len(pages)
        threshold = ocr_engine.confidence_threshold(ocr_language)
        if mean_ocr_confidence and mean_ocr_confidence < threshold:
            prefix = "Hindi " if "hin" in (ocr_language or "") else ""
            warnings.append(
                f"{prefix}OCR confidence is {mean_ocr_confidence:.0f}%, below the "
                f"{threshold:.0f}% review threshold. Treat values from this document "
                "as unconfirmed."
            )

    extraction = information_extractor.extract(
        text,
        [line for page in pages for line in page.get("lines", [])],
        classification["category"],
        wanted,
        max_pages=len(pages) or 1,
        ocr=(
            {
                "language": ocr_language,
                "mean_confidence": mean_ocr_confidence,
                "threshold": ocr_engine.confidence_threshold(ocr_language),
            }
            if method == "ocr"
            else None
        ),
    )
    warnings.extend(extraction.get("warnings", []))

    spec = categories.get(classification["category"], {})
    confidence = (
        round(sum(page.get("mean_confidence", 0) for page in pages) / len(pages) / 100.0, 3)
        if method == "ocr" and pages
        else 1.0
    )

    return {
        "id": record["id"],
        "filename": record.get("filename", ""),
        "pages": record.get("pages", 1),
        "method": method,
        "category": classification["category"],
        "category_confidence": classification["confidence"],
        "category_label_en": spec.get("label_en", classification["label_en"]),
        "category_label_hi": spec.get("label_hi", classification["label_hi"]),
        "classification": {
            "scores": classification["scores"],
            "matched": classification["matched"],
        },
        "extracted": {"values": extraction.get("values", {})},
        "ocr_confidence": confidence,
        "ocr_language": ocr_language,
        "warnings": _dedupe(warnings),
    }


def _dedupe(items: list[str]) -> list[str]:
    seen = set()
    output = []
    for item in items:
        if item and item not in seen:
            seen.add(item)
            output.append(item)
    return output


def run_analysis(storage, token: str) -> dict:
    """Run the full pipeline; safe to call from a background thread."""
    started = time.time()
    try:
        meta = storage.load_meta(token)
        blank_form = meta.get("blank_form")
        if not blank_form:
            raise AnalysisError("Please upload the blank government form first.")

        language = meta.get("ocr_language") or "en"
        interface_lang = meta.get("lang") or "en"
        storage.update_meta(token, status="analysing", output=None)
        storage.save_json(token, "review.json", {})
        _progress(
            storage, token, running=True, phase="form", percent=4, error=None,
            message="Reading the blank form…", finished_at=None,
        )

        form_path = prepare_form_pdf(storage, token, blank_form)
        pages = pdf_extractor.extract_pages(form_path, max_pages=Config.MAX_PDF_PAGES)
        widgets = pdf_extractor.extract_widgets(form_path)
        is_scanned = not pdf_extractor.has_text_layer(pages) and not widgets
        form_method = "digital"
        ocr_language = None
        form_warnings: list[str] = []
        ocr_notes: list[str] = []

        if is_scanned:
            form_method = "ocr"
            _progress(
                storage, token, phase="form-ocr", percent=12,
                message="Running OCR on the scanned form…",
            )
            try:
                pages = _ocr_pages(
                    form_path,
                    max(1, blank_form.get("pages", 1)),
                    language,
                    max_pages=Config.MAX_FORM_PAGES_FOR_OCR,
                )
                ocr_language = next(
                    (page.get("ocr_language") for page in pages if page.get("ocr_language")),
                    language,
                )
                threshold = ocr_engine.confidence_threshold(ocr_language)
                for page in pages:
                    if page.get("ocr_warning"):
                        ocr_notes.append(page["ocr_warning"])
                    mean = float(page.get("mean_confidence") or 0)
                    if mean and mean < threshold:
                        form_warnings.append(
                            f"OCR confidence on page {page['index'] + 1} is low "
                            f"({mean:.0f}%, below the {threshold:.0f}% review threshold). "
                            "Check the detected fields carefully."
                        )
                if "hin" in (ocr_language or ""):
                    form_warnings.append(
                        "Hindi OCR was used for this form. Detected labels and values "
                        "may be misread; compare every field with the original document."
                    )
            except ocr_engine.OcrUnavailable as exc:
                raise AnalysisError(
                    "This form has no text layer and Tesseract OCR is not available. "
                    "Install Tesseract (and the Hindi language pack for Hindi forms) or upload "
                    "a digital PDF of the form. Details: " + str(exc)
                ) from exc

        _progress(storage, token, phase="fields", percent=30, message="Identifying form fields…")
        detection = form_field_detector.detect_fields(
            pages, widgets=widgets, is_scanned=is_scanned
        )
        form_warnings.extend(detection["warnings"])
        form_warnings.extend(ocr_notes)

        if not detection["fields"]:
            form_warnings.append(
                "No fields could be identified. The review step will explain how to proceed."
            )

        try:
            analysis_pdf_relative = str(Path(form_path).relative_to(storage.session_dir(token)))
        except ValueError:
            analysis_pdf_relative = blank_form["stored"]

        form = {
            "analysis_pdf": analysis_pdf_relative.replace("\\", "/"),
            "filename": blank_form.get("filename"),
            "kind": blank_form.get("kind"),
            "page_count": len(pages),
            "width": pages[0]["width"] if pages else 0,
            "height": pages[0]["height"] if pages else 0,
            "method": form_method,
            "ocr_language": ocr_language,
            "ocr_confidence": (
                round(
                    sum(float(page.get("mean_confidence") or 0) for page in pages)
                    / len(pages)
                    / 100.0,
                    3,
                )
                if is_scanned and pages
                else None
            ),
            "strategy": detection["strategy"],
            "fields": detection["fields"],
            "warnings": _dedupe(form_warnings),
            "scanned": is_scanned,
        }

        wanted = field_mapper.wanted_keys(form)
        documents = meta.get("documents", [])
        analysed_docs = []
        total_docs = max(1, len(documents))
        for index, record in enumerate(documents):
            percent = 38 + int((index / total_docs) * 40)
            _progress(
                storage, token, phase="documents", percent=percent,
                message=f"Reading supporting document {index + 1} of {len(documents)}…",
            )
            analysed_docs.append(
                _analyse_supporting_document(storage, token, record, language, wanted)
            )

        _progress(storage, token, phase="mapping", percent=86, message="Matching information to fields…")
        mapped = field_mapper.build_mapping(form, analysed_docs)

        analysis = {
            "created_at": time.time(),
            "duration_seconds": round(time.time() - started, 2),
            "lang": interface_lang,
            "ocr_language": language,
            "form": form,
            "documents": analysed_docs,
            "mapping": mapped["mapping"],
            "summary": mapped["summary"],
        }
        storage.save_json(token, "analysis.json", analysis)
        storage.update_meta(token, status="analysed", analysis_ready=True)

        missing_categories = []
        for doc in analysed_docs:
            if doc["category"] == "unknown":
                missing_categories.append(doc["filename"])

        if missing_categories:
            _progress(
                storage, token, phase="done", percent=100, running=False,
                message="Analysis complete. Some documents were not recognised and were skipped.",
                error=None, finished_at=time.time(),
            )
        else:
            _progress(
                storage, token, phase="done", percent=100, running=False,
                message="Analysis complete.", error=None, finished_at=time.time(),
            )
        return analysis

    except Exception as exc:
        message = str(exc) if isinstance(exc, AnalysisError) else "The analysis could not be completed. Please try again."
        if not isinstance(exc, AnalysisError):
            logger.exception("Analysis pipeline failed")
        try:
            storage.update_meta(token, status="error")
            _progress(storage, token, running=False, phase="error", error=message, finished_at=time.time())
        except Exception:  # pragma: no cover - session may be deleted mid-run
            pass
        raise
