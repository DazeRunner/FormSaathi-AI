"""Detect fields (labels + value areas) on a blank government form.

Two layouts are supported:

* ``acroform`` - the PDF has real fillable widgets; these win outright.
* ``label``   - printed labels are found from text lines. The value box is the
  clear space to the right of a label, below it, or the visible underscore run.

Every detected field carries a page number, a fill rectangle in PDF points and
a detection confidence. Low-confidence detections are flagged so the review
step and the PDF generator can avoid guessing.
"""

from __future__ import annotations

import re

from services.label_matcher import NON_FILLABLE_KEY, match_label, normalise
from services.rules import field_rules

CHECKBOX_TOKENS = ("[ ]", "[]", "☐", "□", "▢", "( )", "(  )")
UNDERSCORE_RE = re.compile(r"_{3,}")
# OCR sometimes reads the ending ":" of a Hindi label as the visarga "ः".
LABEL_COLON_RE = re.compile(r"^(?P<label>.{2,70}?)\s*[:\uff1aः]\s*$")
DATE_ONLY_RE = re.compile(r"^[\d\s/\-.,]+$")
# Section headings are not fillable fields even when they mention a keyword.
HEADING_RE = re.compile(
    r"^(section|part|annexure|annexure|schedule|chapter|भाग|खंड|अनुभाग)\b",
    re.IGNORECASE,
)

MAX_FIELDS = 80
RIGHT_GAP_MIN = 56.0
MAX_VALUE_WIDTH = 260.0
PAGE_MARGIN = 22.0


def _bbox(line) -> list[float]:
    return [float(v) for v in line["bbox"]]


def _vertical_overlap(a, b, tolerance: float = 2.0) -> bool:
    return not (a[3] < b[1] + tolerance or a[1] > b[3] - tolerance)


def _space_to_right(page, line, lines) -> list[float] | None:
    x0, y0, x1, y1 = _bbox(line)
    limit = float(page["width"]) - PAGE_MARGIN
    for other in lines:
        if other is line:
            continue
        ox0, oy0, ox1, oy1 = _bbox(other)
        if not _vertical_overlap((x0, y0, x1, y1), (ox0, oy0, ox1, oy1)):
            continue
        if ox0 >= x1 - 1:
            limit = min(limit, ox0 - 4)
    start = x1 + 6
    if limit - start < RIGHT_GAP_MIN:
        return None
    width = min(limit, start + MAX_VALUE_WIDTH)
    return [round(start, 2), round(y0 - 1, 2), round(width, 2), round(y1 + 1, 2)]


def _space_below(page, line, lines) -> list[float]:
    x0, y0, x1, y1 = _bbox(line)
    limit = float(page["height"]) - PAGE_MARGIN
    next_top = None
    for other in lines:
        if other is line:
            continue
        ox0, oy0, ox1, oy1 = _bbox(other)
        if oy0 > y1 + 1 and abs(ox0 - x0) < 40 and oy0 < limit:
            next_top = oy0 if next_top is None else min(next_top, oy0)
    bottom = min(limit, (next_top - 3) if next_top else (y1 + 18))
    if bottom - y1 < 10:
        bottom = min(limit, y1 + 14)
    return [round(x0, 2), round(y1 + 2, 2), round(float(page["width"]) - PAGE_MARGIN, 2), round(bottom, 2)]


def _field_type_for(key: str, rules: dict) -> str:
    if not key:
        return "text"
    spec = rules.get("canonical_fields", {}).get(key, {})
    return spec.get("type", "text")


def _make_field(**kwargs) -> dict:
    field = {
        "id": kwargs["id"],
        "label": kwargs.get("label") or "",
        "label_raw": kwargs.get("label_raw") or kwargs.get("label") or "",
        "canonical_key": kwargs.get("canonical_key"),
        "match_score": round(float(kwargs.get("match_score", 0.0)), 3),
        "type": kwargs.get("type", "text"),
        "page": int(kwargs.get("page", 0)),
        "bbox": kwargs.get("bbox"),
        "fill_rect": kwargs.get("fill_rect"),
        "font_size": float(kwargs.get("font_size") or 9.0),
        "confidence": round(float(kwargs.get("confidence", 0.5)), 3),
        "source": kwargs.get("source", "label"),
        "widget_name": kwargs.get("widget_name"),
        "non_fillable": bool(kwargs.get("non_fillable", False)),
        "required": True,
    }
    return field


def _label_left_of_widget(widget, page) -> str:
    """Find printed text immediately to the left of (or above) a widget."""
    rect = widget["rect"]
    best = None
    best_gap = None
    for line in page.get("lines", []):
        x0, y0, x1, y1 = _bbox(line)
        vertical_mid = (y0 + y1) / 2
        if not (rect[1] - 2 <= vertical_mid <= rect[3] + 2):
            continue
        if x1 <= rect[0] + 2:
            gap = rect[0] - x1
            if gap <= 160 and (best_gap is None or gap < best_gap):
                best, best_gap = line["text"], gap
    if best:
        return best.strip(" :")
    # Some designs put the label above the widget.
    for line in page.get("lines", []):
        x0, y0, x1, y1 = _bbox(line)
        if 0 <= rect[1] - y1 <= 14 and x0 <= rect[0] + 4 <= x1 + 120:
            return line["text"].strip(" :")
    return ""


def _from_widgets(widgets, pages) -> list[dict]:
    rules = field_rules()
    page_map = {page["index"]: page for page in pages}
    fields = []
    for index, widget in enumerate(widgets, start=1):
        page = page_map.get(widget["page"], {"lines": []})
        label = (widget.get("label") or "").strip() or _label_left_of_widget(widget, page)
        match = match_label(label, rules)
        widget_type = (widget.get("field_type") or "Text").lower()
        if "check" in widget_type:
            field_type = "checkbox"
        elif "radio" in widget_type or "combo" in widget_type or "list" in widget_type:
            field_type = "choice"
        else:
            field_type = _field_type_for(match["key"], rules)
        fields.append(
            _make_field(
                id=f"f{index}",
                label=label or widget.get("name") or f"Field {index}",
                label_raw=label,
                canonical_key=match["key"],
                match_score=match["score"],
                type=field_type,
                page=widget["page"],
                bbox=widget["rect"],
                fill_rect=widget["rect"],
                font_size=9.0,
                confidence=0.98,
                source="acroform",
                widget_name=widget.get("name"),
                non_fillable=match["key"] == NON_FILLABLE_KEY,
            )
        )
    return fields


def _dedupe(fields: list[dict]) -> list[dict]:
    """Drop duplicate detections (common with noisy OCR)."""
    kept: list[dict] = []
    seen = set()
    for field in fields:
        label_key = normalise(field["label"])
        signature = (field["page"], label_key, round(field["fill_rect"][1]) if field["fill_rect"] else 0)
        if signature in seen:
            continue
        seen.add(signature)
        kept.append(field)
    return kept


def detect_fields(pages, widgets=None, is_scanned: bool = False) -> dict:
    """Detect candidate fields across all pages.

    Returns ``{"fields": [...], "strategy": "acroform|coordinates", "warnings": [...]}``.
    """
    rules = field_rules()
    warnings: list[str] = []

    if widgets:
        fields = _from_widgets(widgets, pages)
        fields = _dedupe(fields)
        return {
            "fields": fields,
            "strategy": "acroform",
            "warnings": [] if fields else ["No fillable PDF fields were readable."],
        }

    fields: list[dict] = []
    counter = 0
    for page in pages:
        lines = [line for line in page.get("lines", []) if line.get("text", "").strip()]
        for index, line in enumerate(lines):
            raw = line["text"].strip()
            if len(raw) < 2 or len(raw) > 120:
                continue
            if HEADING_RE.match(raw):
                continue
            if is_scanned and float(line.get("confidence", 100)) < 45:
                continue
            bbox = _bbox(line)
            size = float(line.get("size") or 10.0)
            ocr_factor = min(1.0, max(0.55, float(line.get("confidence", 100)) / 100.0)) if is_scanned else 1.0

            # 1) Checkbox rows ("I agree [ ]", "Male ☐ Female ☐").
            if any(token in raw for token in CHECKBOX_TOKENS):
                token = next(item for item in CHECKBOX_TOKENS if item in raw)
                label = raw
                for item in CHECKBOX_TOKENS:
                    label = label.replace(item, " ")
                match = match_label(label, rules)
                char_width = (bbox[2] - bbox[0]) / max(len(raw), 1)
                token_start = raw.find(token)
                # Place a tick inside the printed box, not over the label text.
                box_rect = [
                    round(bbox[0] + char_width * token_start + 2, 2),
                    round(bbox[1], 2),
                    round(bbox[0] + char_width * (token_start + len(token)) - 2, 2),
                    round(bbox[3], 2),
                ]
                counter += 1
                fields.append(
                    _make_field(
                        id=f"f{counter}",
                        label=label.strip(" :.-") or "Checkbox",
                        label_raw=raw,
                        canonical_key=match["key"],
                        match_score=match["score"],
                        type="checkbox",
                        page=page["index"],
                        bbox=bbox,
                        fill_rect=box_rect,
                        font_size=max(6.0, min(10.0, size)),
                        confidence=round(0.72 * ocr_factor, 3),
                        source="checkbox",
                        non_fillable=match["key"] == NON_FILLABLE_KEY,
                    )
                )
                continue

            # 2) "Label:" with the value written in the clear space to the right.
            colon = LABEL_COLON_RE.match(raw)
            if colon:
                label = colon.group("label").strip(" -")
                if len(label) < 2 or DATE_ONLY_RE.match(label):
                    continue
                match = match_label(label, rules)
                # A real word ending in "ः" (e.g. "अतः") is not a label line.
                if raw.endswith("ः") and not match["key"]:
                    continue
                fill_rect = _space_to_right(page, line, lines) or _space_below(page, line, lines)
                counter += 1
                fields.append(
                    _make_field(
                        id=f"f{counter}",
                        label=label,
                        label_raw=raw,
                        canonical_key=match["key"],
                        match_score=match["score"],
                        type=_field_type_for(match["key"], rules),
                        page=page["index"],
                        bbox=bbox,
                        fill_rect=fill_rect,
                        font_size=max(6.0, min(11.0, size)),
                        confidence=round((0.9 if match["key"] else 0.55) * ocr_factor, 3),
                        source="label",
                        non_fillable=match["key"] == NON_FILLABLE_KEY,
                    )
                )
                continue

            # 3) "Label ____________" - write on the underscore run.
            underscores = UNDERSCORE_RE.search(raw)
            if underscores:
                label = raw[: underscores.start()].strip(" :.-")
                char_width = (bbox[2] - bbox[0]) / max(len(raw), 1)
                run_x0 = bbox[0] + char_width * underscores.start()
                run_x1 = min(bbox[0] + char_width * underscores.end(), float(page["width"]) - PAGE_MARGIN)
                fill = [
                    round(run_x0 + 2, 2),
                    round(max(0.0, bbox[1] - max(9.0, size)), 2),
                    round(run_x1 - 2, 2),
                    round(bbox[1] + 1, 2),
                ]
                match = match_label(label, rules)
                counter += 1
                fields.append(
                    _make_field(
                        id=f"f{counter}",
                        label=label or "Field",
                        label_raw=raw,
                        canonical_key=match["key"],
                        match_score=match["score"],
                        type=_field_type_for(match["key"], rules),
                        page=page["index"],
                        bbox=bbox,
                        fill_rect=fill,
                        font_size=max(6.0, min(11.0, size)),
                        confidence=round((0.78 if match["key"] else 0.5) * ocr_factor, 3),
                        source="underline",
                        non_fillable=match["key"] == NON_FILLABLE_KEY,
                    )
                )
                continue

            # 4) A known label standing alone on its line.
            if size >= 13 and line.get("bold"):
                continue  # section heading
            match = match_label(raw, rules)
            if match["key"] and match["score"] >= 0.7 and not DATE_ONLY_RE.match(raw):
                fill_rect = _space_to_right(page, line, lines) or _space_below(page, line, lines)
                counter += 1
                fields.append(
                    _make_field(
                        id=f"f{counter}",
                        label=raw.strip(" :.-"),
                        label_raw=raw,
                        canonical_key=match["key"],
                        match_score=match["score"],
                        type=_field_type_for(match["key"], rules),
                        page=page["index"],
                        bbox=bbox,
                        fill_rect=fill_rect,
                        font_size=max(6.0, min(10.0, size)),
                        confidence=round(0.6 * ocr_factor, 3),
                        source="label",
                        non_fillable=match["key"] == NON_FILLABLE_KEY,
                    )
                )

            if counter >= MAX_FIELDS:
                break
        if counter >= MAX_FIELDS:
            warnings.append("This form has many fields; only the first 80 were analysed.")
            break

    fields = _dedupe(fields)
    if not fields:
        warnings.append(
            "No printed field labels could be identified on this form. "
            "A completion guide will be produced instead of an auto-filled PDF."
        )
    return {"fields": fields, "strategy": "coordinates", "warnings": warnings}
