"""Completed-form generation.

Three strategies, chosen automatically:

A. ``fillable``    - the uploaded PDF has AcroForm widgets; values are written
                     into the real fields.
B. ``coordinates`` - text is placed at the coordinates detected on the form,
                     with the original page size and layout untouched.
C. ``guide``       - when placement is unreliable, a ReportLab document lists
                     every value and where to write it by hand.

Signature and photograph areas are never filled. Text that cannot fit is not
truncated or overlapped: it is moved into the completion guide instead.
"""

from __future__ import annotations

import logging
import os
import re
from pathlib import Path
from xml.sax.saxutils import escape

import fitz  # PyMuPDF
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

logger = logging.getLogger("formsaathi.pdfgen")

DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")
TRUTHY = {"1", "true", "yes", "y", "x", "on", "checked", "✓"}

PLACEMENT_MIN_CONFIDENCE = 0.45


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------
def has_devanagari(text: str) -> bool:
    return bool(DEVANAGARI_RE.search(text or ""))


def _confirmed_value(decision: dict | None) -> str:
    if not decision:
        return ""
    if decision.get("status") == "blank":
        return ""
    return str(decision.get("value") or "").strip()


def _fit_size(text: str, max_width: float, start_size: float, min_size: float, font=None) -> float | None:
    """Largest font size at which ``text`` fits on one line."""
    size = max(min_size, min(start_size, 12.0))
    while size >= min_size:
        if font is not None:
            width = font.text_length(text, fontsize=size)
        else:
            width = fitz.get_text_length(text, fontname="helv", fontsize=size)
        if width <= max_width:
            return round(size, 1)
        size -= 0.5
    return None


def _devanagari_font(font_path: str | None):
    if not font_path or not os.path.isfile(font_path):
        return None
    try:
        return fitz.Font(fontfile=font_path)
    except Exception:  # pragma: no cover - corrupt font file
        return None


# ---------------------------------------------------------------------------
# Strategy A + B
# ---------------------------------------------------------------------------
def _fill_acroform_widgets(doc, mapping, decisions, font_path) -> tuple[list[dict], list[dict]]:
    placed, unplaced = [], []
    widget_map: dict[str, tuple] = {}
    for page in doc:
        try:
            for widget in page.widgets() or []:
                if widget.field_name:
                    widget_map[widget.field_name] = (page, widget)
        except Exception:  # pragma: no cover
            continue

    for item in mapping:
        name = item.get("widget_name")
        if not name or name not in widget_map:
            continue
        value = _confirmed_value(decisions.get(item["field_id"]))
        if not value:
            continue
        page, widget = widget_map[name]
        try:
            field_type = getattr(widget, "field_type_string", "Text")
            if field_type in ("CheckBox",):
                widget.field_value = value.strip().lower() in TRUTHY
            else:
                widget.field_value = value
            widget.update()
            placed.append({"field_id": item["field_id"], "label": item["label"], "page": item.get("page", 0)})
        except Exception as exc:  # pragma: no cover - malformed widget
            logger.warning("Widget fill failed for field %s: %s", item["field_id"], exc.__class__.__name__)
            unplaced.append(
                {
                    "field_id": item["field_id"],
                    "label": item["label"],
                    "value": value,
                    "reason": "The PDF form field could not be written.",
                }
            )
    return placed, unplaced


def _place_text(page, item, value, font_path) -> dict:
    """Place one value at its detected rectangle. Returns a result record."""
    rect_data = item.get("fill_rect")
    if not rect_data or len(rect_data) != 4:
        return {"ok": False, "reason": "No safe place on the page was detected."}
    if float(item.get("detection_confidence", 1.0)) < PLACEMENT_MIN_CONFIDENCE:
        return {"ok": False, "reason": "Field placement confidence is too low."}

    rect = fitz.Rect(*rect_data)
    if rect.is_empty or rect.width < 18 or rect.height < 4:
        return {"ok": False, "reason": "The available space on the form is too small."}

    start_size = float(item.get("font_size") or 9.0) or 9.0
    min_size = 6.0
    deva = has_devanagari(value)
    deva_font = _devanagari_font(font_path) if deva else None

    if deva:
        if deva_font is None:
            return {"ok": False, "reason": "Hindi text cannot be rendered: Devanagari font is missing."}
        size = _fit_size(value, rect.width - 2, start_size, min_size, font=deva_font)
        if size is None:
            return {"ok": False, "reason": "The value is too long for the space available."}
        try:
            css = (
                "@font-face {font-family: FormSaathiDeva; "
                f"src: url({Path(font_path).name});}} "
                "* {font-family: FormSaathiDeva, sans-serif; "
                f"font-size: {size}pt; color: #111111;}}"
            )
            archive = fitz.Archive(str(Path(font_path).parent))
            spare, scale = page.insert_htmlbox(
                rect, escape(value), css=css, archive=archive, scale_low=0.65, overlay=True
            )
            if spare is not None and spare < 0:
                return {"ok": False, "reason": "The value does not fit without overflowing."}
            return {"ok": True, "method": "htmlbox", "font_size": size, "scale": round(float(scale or 1), 3)}
        except Exception as exc:  # pragma: no cover - fallback for older PyMuPDF
            logger.warning("insert_htmlbox failed: %s", exc.__class__.__name__)
            return {"ok": False, "reason": "Hindi text placement failed on this PDF."}

    size = _fit_size(value, rect.width - 2, start_size, min_size)
    if size is None:
        return {"ok": False, "reason": "The value is too long for the space available."}
    baseline = fitz.Point(rect.x0 + 1, rect.y1 - max(1.0, size * 0.22))
    try:
        page.insert_text(
            baseline,
            value,
            fontname="helv",
            fontsize=size,
            color=(0.06, 0.06, 0.06),
            overlay=True,
        )
        return {"ok": True, "method": "text", "font_size": size}
    except Exception as exc:
        logger.warning("Text placement failed: %s", exc.__class__.__name__)
        return {"ok": False, "reason": "Text could not be written at this position."}


def _place_checkbox(page, item, value) -> dict:
    """Draw a tick inside a detected check box."""
    if str(value or "").strip().lower() not in TRUTHY:
        return {"ok": False, "reason": "The check box value is not a tick or yes value."}
    rect_data = item.get("fill_rect")
    if not rect_data or len(rect_data) != 4:
        return {"ok": False, "reason": "No safe place on the page was detected."}
    if float(item.get("detection_confidence", 1.0)) < PLACEMENT_MIN_CONFIDENCE:
        return {"ok": False, "reason": "Field placement confidence is too low."}
    rect = fitz.Rect(*rect_data)
    if rect.is_empty or rect.width < 4 or rect.height < 4:
        return {"ok": False, "reason": "The available space on the form is too small."}
    try:
        start = fitz.Point(rect.x0 + rect.width * 0.18, rect.y0 + rect.height * 0.55)
        corner = fitz.Point(rect.x0 + rect.width * 0.42, rect.y0 + rect.height * 0.82)
        end = fitz.Point(rect.x0 + rect.width * 0.85, rect.y0 + rect.height * 0.18)
        width = max(0.8, min(1.4, rect.height * 0.14))
        page.draw_line(start, corner, color=(0.06, 0.06, 0.06), width=width)
        page.draw_line(corner, end, color=(0.06, 0.06, 0.06), width=width)
        return {"ok": True, "method": "tick", "font_size": None}
    except Exception as exc:  # pragma: no cover - drawing failed
        logger.warning("Check box placement failed: %s", exc.__class__.__name__)
        return {"ok": False, "reason": "The check box could not be marked."}


def _fill_coordinates(doc, mapping, decisions, font_path) -> tuple[list[dict], list[dict]]:
    placed, unplaced = [], []
    for item in mapping:
        if item.get("widget_name"):
            continue  # already handled by the AcroForm strategy
        value = _confirmed_value(decisions.get(item["field_id"]))
        if not value:
            continue
        page_index = int(item.get("page") or 0)
        if page_index >= doc.page_count:
            unplaced.append(
                {"field_id": item["field_id"], "label": item["label"], "value": value,
                 "reason": "The page referenced by this field no longer exists."}
            )
            continue
        page = doc[page_index]
        if item.get("field_type") == "checkbox":
            result = _place_checkbox(page, item, value)
        else:
            result = _place_text(page, item, value, font_path)
        if result["ok"]:
            placed.append(
                {
                    "field_id": item["field_id"],
                    "label": item["label"],
                    "value": value,
                    "page": page_index,
                    "font_size": result.get("font_size"),
                }
            )
        else:
            unplaced.append(
                {
                    "field_id": item["field_id"],
                    "label": item["label"],
                    "value": value,
                    "reason": result["reason"],
                }
            )
    return placed, unplaced


def fill_pdf(form_path, form_analysis: dict, mapping: list[dict], decisions: dict,
             output_path, font_path: str | None) -> dict:
    """Apply values to a copy of the original form."""
    doc = fitz.open(form_path)
    try:
        placed_widgets, unplaced_widgets = _fill_acroform_widgets(doc, mapping, decisions, font_path)
        placed_coords, unplaced_coords = _fill_coordinates(doc, mapping, decisions, font_path)
        placed = placed_widgets + placed_coords
        unplaced = unplaced_widgets + unplaced_coords
        if placed:
            doc.save(str(output_path), garbage=3, deflate=True)
        return {
            "saved": bool(placed),
            "placed": placed,
            "unplaced": unplaced,
            "used_fillable": bool(placed_widgets),
            "used_coordinates": bool(placed_coords),
        }
    finally:
        doc.close()


# ---------------------------------------------------------------------------
# Strategy C - completion guide with ReportLab
# ---------------------------------------------------------------------------
_FONT_REGISTERED = {"done": False, "name": "Helvetica"}


def _reportlab_font(font_path: str | None) -> str:
    if font_path and os.path.isfile(font_path):
        if not _FONT_REGISTERED["done"]:
            try:
                pdfmetrics.registerFont(TTFont("NotoSansDevanagari", font_path))
                _FONT_REGISTERED.update(done=True, name="NotoSansDevanagari")
            except Exception:  # pragma: no cover
                logger.warning("Could not register Devanagari font for ReportLab.")
        return _FONT_REGISTERED["name"]
    return "Helvetica"


DEVANAGARI_RUN_RE = re.compile(
    r"[\u0900-\u097F][\u0900-\u097F\s\u200c\u200d0-9.,:;\-–/()]*"
)


def _with_devanagari(text: str, deva_font: str) -> str:
    """Escape text and wrap Devanagari runs in the embedded font.

    ReportLab does not fall back between fonts on its own, so Hindi runs are
    tagged inline while Latin text keeps the default font.
    """
    escaped = escape(str(text))
    if not deva_font or deva_font == "Helvetica":
        return escaped
    if not DEVANAGARI_RE.search(str(text)):
        return escaped
    return DEVANAGARI_RUN_RE.sub(
        lambda match: f'<font name="{deva_font}">{match.group(0)}</font>', escaped
    )


def _paragraph(text: str, style: ParagraphStyle, deva_font: str) -> Paragraph:
    return Paragraph(_with_devanagari(text, deva_font), style)


def build_completion_guide(mapping: list[dict], decisions: dict, form_name: str,
                           output_path, lang: str = "en", font_path: str | None = None,
                           unplaced: list[dict] | None = None) -> str:
    deva_font = _reportlab_font(font_path)
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "TitleFS", parent=styles["Title"], fontSize=17, leading=21, spaceAfter=4,
        textColor=colors.HexColor("#12325b"),
    )
    subtitle_style = ParagraphStyle(
        "SubFS", parent=styles["Normal"], fontSize=9.5, leading=13,
        textColor=colors.HexColor("#4a5b70"),
    )
    body_style = ParagraphStyle(
        "BodyFS", parent=styles["Normal"], fontSize=8.5, leading=11, alignment=TA_LEFT,
    )
    heading_style = ParagraphStyle(
        "HeadFS", parent=styles["Heading2"], fontSize=11.5, leading=14,
        textColor=colors.HexColor("#12325b"), spaceBefore=10, spaceAfter=4,
    )

    title = "FormSaathi AI - Form Completion Guide" if lang != "hi" else "FormSaathi AI - फॉर्म भरने का मार्गदर्शन"
    intro = (
        "This guide lists each value, its source document and where it belongs. Use it "
        "alongside the generated form and verify every entry with the issuing office."
        if lang != "hi"
        else "यह मार्गदर्शन प्रत्येक मान, उसका स्रोत दस्तावेज़ और उसे कहाँ लिखना है, बताता है। "
        "इसे तैयार फॉर्म के साथ रखें और हर प्रविष्टि संबंधित कार्यालय से सत्यापित करें।"
    )
    source_label = "Source form" if lang != "hi" else "स्रोत फॉर्म"

    story = [
        _paragraph(title, title_style, deva_font),
        _paragraph(f"{source_label}: {form_name}", subtitle_style, deva_font),
        Spacer(1, 4 * mm),
        _paragraph(intro, body_style, deva_font),
        Spacer(1, 4 * mm),
        _paragraph("Values to write" if lang != "hi" else "लिखने योग्य मान", heading_style, deva_font),
    ]

    header_labels = (
        ["Field", "Value", "Source", "Where to write"]
        if lang != "hi"
        else ["फ़ील्ड", "मान", "स्रोत", "कहाँ लिखें"]
    )
    rows = [[_paragraph(label, body_style, deva_font) for label in header_labels]]
    for item in mapping:
        if item.get("status") == "skip":
            continue
        value = _confirmed_value(decisions.get(item["field_id"]))
        source = item.get("source") or {}
        source_text = (
            (source.get("doc_label_hi") if lang == "hi" else source.get("doc_label_en"))
            or source.get("doc_label_en")
            or ("कोई स्रोत दस्तावेज़ नहीं" if lang == "hi" else "No source document")
        )
        if item.get("origin") == "derived":
            source_text += " (calculated)" if lang != "hi" else " (परिकलित)"
        if not value:
            value = "-"
            where = (
                "No reliable value - leave blank or obtain the document."
                if lang != "hi"
                else "कोई विश्वसनीय मान नहीं - खाली छोड़ें या दस्तावेज़ प्राप्त करें।"
            )
        else:
            page_number = int(item.get("page") or 0) + 1
            where = (
                f"Page {page_number}: write next to '{item['label']}'."
                if lang != "hi"
                else f"पृष्ठ {page_number}: '{item['label']}' के आगे लिखें।"
            )
        rows.append(
            [
                _paragraph(item.get("label", ""), body_style, deva_font),
                _paragraph(value, body_style, deva_font),
                _paragraph(source_text, body_style, deva_font),
                _paragraph(where, body_style, deva_font),
            ]
        )

    table = Table(rows, colWidths=[45 * mm, 50 * mm, 35 * mm, 40 * mm], repeatRows=1)
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e8eff9")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor("#12325b")),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#c8d3e2")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f7fafd")]),
            ]
        )
    )
    story.append(table)

    story.append(
        _paragraph(
            "Leave these blank" if lang != "hi" else "इन्हें खाली छोड़ें",
            heading_style,
            deva_font,
        )
    )
    blank_lines = [
        "- Signature and photograph areas",
        "- Any field marked '-' above",
        "- Office-use boxes",
    ]
    if lang == "hi":
        blank_lines = ["- हस्ताक्षर और फोटो के स्थान", "- ऊपर '-' चिह्नित फ़ील्ड", "- कार्यालय उपयोग के खाने"]
    for line in blank_lines:
        story.append(_paragraph(line, body_style, deva_font))

    if unplaced:
        story.append(
            _paragraph(
                "Placement notes" if lang != "hi" else "स्थान संबंधी टिप्पणियाँ",
                heading_style,
                deva_font,
            )
        )
        for entry in unplaced:
            text = f"{entry['label']}: {entry.get('reason', '')}"
            story.append(_paragraph("- " + text, body_style, deva_font))

    story.append(Spacer(1, 6 * mm))
    disclaimer = (
        "This guide is a helper document, not an official form and not proof of submission. "
        "FormSaathi AI does not guarantee acceptance by any government office."
        if lang != "hi"
        else "यह मार्गदर्शन एक सहायक दस्तावेज़ है, कोई आधिकारिक फॉर्म या जमा का प्रमाण नहीं। "
        "FormSaathi AI किसी सरकारी कार्यालय द्वारा स्वीकृति की गारंटी नहीं देता।"
    )
    story.append(_paragraph(disclaimer, subtitle_style, deva_font))

    document = SimpleDocTemplate(
        str(output_path),
        pagesize=A4,
        leftMargin=16 * mm,
        rightMargin=16 * mm,
        topMargin=16 * mm,
        bottomMargin=16 * mm,
        title="FormSaathi AI completion guide",
        author="FormSaathi AI",
    )
    document.build(story)
    return str(output_path)


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------
def generate_outputs(form_path, form_analysis: dict, mapping: list[dict], decisions: dict,
                     output_dir, font_path: str | None, lang: str = "en",
                     form_name: str = "application-form.pdf") -> dict:
    """Generate the completed PDF and, when needed, a completion guide."""
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    completed_path = output_dir / "completed_form.pdf"
    guide_path = output_dir / "completion_guide.pdf"

    result = {
        "completed": None,
        "guide": None,
        "method": "guide",
        "placed": [],
        "unplaced": [],
        "warnings": [],
    }

    try:
        filled = fill_pdf(form_path, form_analysis, mapping, decisions, completed_path, font_path)
        result["placed"] = filled["placed"]
        result["unplaced"] = filled["unplaced"]
        if filled["saved"]:
            result["completed"] = completed_path.name
            if filled["used_fillable"] and not filled["used_coordinates"]:
                result["method"] = "fillable"
            elif filled["used_coordinates"] and not filled["used_fillable"]:
                result["method"] = "coordinates"
            else:
                result["method"] = "mixed"
        else:
            result["warnings"].append(
                "No value could be placed safely on the form. A completion guide was generated instead."
            )
    except Exception:
        logger.exception("Completed-PDF generation failed")
        result["warnings"].append(
            "The completed PDF could not be generated. A completion guide was generated instead."
        )

    unresolved = [
        item for item in mapping
        if item.get("status") != "skip" and not _confirmed_value(decisions.get(item["field_id"]))
    ]
    need_guide = bool(result["unplaced"]) or result["completed"] is None
    if need_guide or unresolved:
        try:
            build_completion_guide(
                mapping,
                decisions,
                form_name,
                guide_path,
                lang=lang,
                font_path=font_path,
                unplaced=result["unplaced"],
            )
            result["guide"] = guide_path.name
        except Exception:
            logger.exception("Completion-guide generation failed")
            result["warnings"].append("The completion guide could not be generated.")

    if result["completed"] is None and result["guide"] is None:
        raise RuntimeError("Neither a completed PDF nor a completion guide could be generated.")
    return result
