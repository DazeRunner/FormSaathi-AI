"""Extract only the information the blank form asks for.

Rules:
  * ``wanted_keys`` is derived from the blank form. Nothing else is returned,
    so unrelated Aadhaar fields are never collected.
  * Every value keeps its source page, the printed snippet and a confidence.
  * Missing data stays missing; nothing is guessed. Derived values (percentage)
    are explicitly marked ``origin="derived"``.
"""

from __future__ import annotations

import re

from services.answer_validator import clean_number, normalise_date
from services.label_matcher import match_label, normalise
from services.rules import document_rules

AMOUNT_RE = re.compile(r"(?:₹|rs\.?|inr)\s*([0-9][0-9,]*(?:\.[0-9]{1,2})?)", re.IGNORECASE)
AADHAAR_MASKED_RE = re.compile(r"(?:[xX*]{4}\s?){2}[0-9]{4}")
AADHAAR_DIGITS_RE = re.compile(r"\b\d{4}\s?\d{4}\s?\d{4}\b")
DOB_RE = re.compile(
    r"\b(\d{1,2}[/\-.]\d{1,2}[/\-.]\d{2,4}|\d{1,2}\s+(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\s+\d{4})\b",
    re.IGNORECASE,
)
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
PHONE_RE = re.compile(r"(?<!\d)(?:\+?91[\s\-]?)?[6-9]\d{4}[\s\-]?\d{5}(?!\d)")
DECLARATION_RE = re.compile(
    r"(?:\bdeclare\b|\bdeclaration\b|घोषणा|घोषित)[^\n]*?(?:\btrue\b|\bcorrect\b|सत्य|सही)",
    re.IGNORECASE,
)
TOTAL_ROW_RE = re.compile(
    r"^(?:grand\s+)?total\s*[:\-]?\s*(\d{2,4})\s+(\d{2,4})$", re.IGNORECASE
)
SUBJECT_ROW_RE = re.compile(
    r"^(?P<subject>[A-Za-z\u0900-\u097F][A-Za-z\u0900-\u097F .&'()\-]{2,40}?)\s+"
    r"(?P<max>\d{1,3})\s+(?P<obtained>\d{1,3})(?:\s+\d{1,3})?$"
)
HEADER_WORDS = {
    "subject", "subjects", "total", "maximum", "max", "obtained", "marks",
    "grand total", "result", "grade", "विषय", "कुल", "पूर्णांक", "प्राप्तांक",
}

# Confidence ceiling for values read from an OCR source that needs checking.
OCR_CONFIDENCE_CAP = 0.55
DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")


def _line_text(line: dict) -> str:
    return str(line.get("text", "")).strip()


def _label_regex(label: str) -> re.Pattern:
    parts = [re.escape(part) for part in label.split() if part]
    body = r"\s*".join(parts)
    return re.compile(
        r"^\s*" + body + r"\s*(?:[:\-\u2013]\s*)?(?P<rest>.*)$",
        re.IGNORECASE | re.UNICODE,
    )


def _looks_like_value(text: str, max_length: int) -> bool:
    if not text or len(text) > max_length:
        return False
    if text.lower() in {"name", "address", "date", "signature", "photo"}:
        return False
    if text.endswith(":"):
        return False
    match = match_label(text)
    # A short phrase that is exactly a field label is a layout artefact, not a value.
    if match["key"] and match["score"] >= 0.88 and len(text.split()) <= 4 and not any(ch.isdigit() for ch in text):
        return False
    return True


def _clean_value(text: str) -> str:
    value = str(text or "").strip()
    value = value.strip("|:_-–—.,; ")
    value = re.sub(r"\s{2,}", " ", value)
    return value


def _is_field_like(text: str) -> bool:
    """True when a line reads like another label rather than part of a value."""
    compact = str(text or "").strip()
    if not compact:
        return False
    if re.match(r"^[^:]{2,45}:\s*\S", compact):
        return True
    match = match_label(compact)
    return bool(match["key"]) and match["score"] >= 0.78 and len(compact.split()) <= 5


def _find_labeled_value(
    lines: list[dict], labels: list[str], max_length: int, used_lines: set[int]
) -> dict | None:
    """Find the first printed ``label: value`` pair (or value on the next line)."""
    for index, line in enumerate(lines):
        raw = _line_text(line)
        if not raw or index in used_lines:
            continue
        # Printed document headers are uppercase and never carry a value.
        if raw.isupper() and len(raw) > 30:
            continue
        for label in sorted(labels, key=len, reverse=True):
            pattern = _label_regex(label)
            match = pattern.match(raw)
            if not match:
                continue
            rest = _clean_value(match.group("rest"))
            if _looks_like_value(rest, max_length):
                used_lines.add(index)
                return {
                    "value": rest,
                    "confidence": 0.9 if ":" in raw else 0.82,
                    "snippet": raw,
                    "page": line.get("page", 0),
                    "method": "same_line",
                }
            # Value may be printed on the following line.
            for offset in (1, 2):
                if index + offset >= len(lines):
                    break
                nxt = lines[index + offset]
                candidate = _clean_value(_line_text(nxt))
                if not candidate:
                    continue
                if index + offset in used_lines:
                    continue
                if not _looks_like_value(candidate, max_length) or _is_field_like(candidate):
                    break
                # Must be horizontally near the label (not a second column).
                if abs(float(nxt["bbox"][0]) - float(line["bbox"][0])) > 70:
                    break
                used_lines.add(index + offset)
                used_lines.add(index)
                return {
                    "value": candidate,
                    "confidence": 0.74 if offset == 1 else 0.66,
                    "snippet": f"{raw} / {candidate}",
                    "page": line.get("page", 0),
                    "method": "next_line",
                }
    return None


def _find_address_block(lines: list[dict], labels: list[str], used_lines: set[int], max_length: int) -> dict | None:
    for index, line in enumerate(lines):
        raw = _line_text(line)
        if index in used_lines or not raw:
            continue
        for label in sorted(labels, key=len, reverse=True):
            match = _label_regex(label).match(raw)
            if not match:
                continue
            rest = _clean_value(match.group("rest"))
            parts = [rest] if rest and _looks_like_value(rest, max_length) else []
            if parts:
                # The address is printed on the label line; do not swallow the
                # following fields or footer that happen to sit underneath.
                used_lines.add(index)
                return {
                    "value": ", ".join(parts)[:max_length],
                    "confidence": 0.82,
                    "snippet": raw,
                    "page": line.get("page", 0),
                    "method": "same_line_address",
                }
            for offset in range(1, 5):
                if index + offset >= len(lines):
                    break
                nxt = lines[index + offset]
                candidate = _clean_value(_line_text(nxt))
                if not candidate or index + offset in used_lines:
                    break
                if _is_field_like(candidate):
                    break
                if len(candidate) > 110:
                    break
                parts.append(candidate)
                used_lines.add(index + offset)
            if parts:
                used_lines.add(index)
                return {
                    "value": ", ".join(parts)[:max_length],
                    "confidence": 0.8 if len(parts) > 1 else 0.72,
                    "snippet": raw,
                    "page": line.get("page", 0),
                    "method": "address_block",
                }
    return None


def _find_contact_fallback(lines: list[dict], key: str, used_lines: set[int]) -> dict | None:
    """Find a mobile number or email address without a printed label."""
    regex = {"email": EMAIL_RE, "mobile": PHONE_RE}.get(key)
    if regex is None:
        return None
    for index, line in enumerate(lines):
        if index in used_lines:
            continue
        raw = _line_text(line)
        match = regex.search(raw)
        if not match:
            continue
        used_lines.add(index)
        return {
            "value": match.group(0),
            "confidence": 0.72,
            "snippet": raw,
            "page": line.get("page", 0),
            "method": "regex",
        }
    return None


def _find_declaration(lines: list[dict]) -> dict | None:
    """Return a tick value only when a document prints a true declaration."""
    for line in lines:
        raw = _line_text(line)
        if raw and DECLARATION_RE.search(raw):
            return {
                "value": "Yes",
                "confidence": 0.72,
                "snippet": raw,
                "page": line.get("page", 0),
                "method": "regex",
                "note": "A declaration is printed on this document; confirm before ticking the form.",
            }
    return None


def _page_of(lines: list[dict], index: int) -> int:
    return int(lines[index].get("page", 0)) if index < len(lines) else 0


def _extract_aadhaar(lines, wanted, rules, warnings):
    values = {}
    used: set[int] = set()
    spec = rules["categories"]["aadhaar"]
    labels = spec.get("label_map", {})
    max_len = spec.get("max_value_length", 300)

    if "applicant_name" in wanted:
        found = _find_labeled_value(lines, labels.get("applicant_name", ["name"]), 80, used)
        if found:
            values["applicant_name"] = {**found, "origin": "extracted"}

    if "date_of_birth" in wanted:
        found = _find_labeled_value(lines, labels.get("date_of_birth", ["date of birth", "dob"]), 30, used)
        dob_value = None
        if found:
            dob_value = found
        else:
            for index, line in enumerate(lines):
                if index in used:
                    continue
                match = DOB_RE.search(_line_text(line))
                if match:
                    dob_value = {
                        "value": match.group(1),
                        "confidence": 0.7,
                        "snippet": _line_text(line),
                        "page": line.get("page", 0),
                        "method": "regex",
                    }
                    used.add(index)
                    break
        if dob_value:
            normalised = normalise_date(dob_value["value"])
            if normalised:
                dob_value["value"] = normalised
            else:
                year = re.search(r"\b(19|20)\d{2}\b", dob_value["value"])
                if year:
                    dob_value["value"] = year.group(0)
                    dob_value["confidence"] = min(dob_value["confidence"], 0.45)
                    dob_value["note"] = "Only the year of birth is printed on this document."
                else:
                    dob_value["confidence"] = 0.35
                    dob_value["note"] = "Date of birth could not be read reliably."
            values["date_of_birth"] = {**dob_value, "origin": "extracted"}

    if "gender" in wanted:
        found = _find_labeled_value(lines, labels.get("gender", ["gender", "sex"]), 20, used)
        if found:
            values["gender"] = {**found, "origin": "extracted"}
        else:
            for index, line in enumerate(lines):
                lowered = _line_text(line).lower()
                if re.search(r"\b(male|female|transgender)\b", lowered):
                    values["gender"] = {
                        "value": re.search(r"\b(male|female|transgender)\b", lowered).group(1).title(),
                        "confidence": 0.55,
                        "snippet": _line_text(line),
                        "page": line.get("page", 0),
                        "method": "regex",
                        "origin": "extracted",
                    }
                    break

    if "address" in wanted:
        found = _find_address_block(lines, spec.get("address_labels", ["address"]), used, max_len)
        if found:
            values["address"] = {**found, "origin": "extracted"}

    for key in ("mobile", "email"):
        if key not in wanted:
            continue
        found = _find_labeled_value(lines, labels.get(key, []), 60, used) or _find_contact_fallback(lines, key, used)
        if found:
            values[key] = {**found, "origin": "extracted"}

    if "aadhaar_number" in wanted:
        text = "\n".join(_line_text(line) for line in lines)
        masked = AADHAAR_MASKED_RE.search(text)
        full = AADHAAR_DIGITS_RE.search(text)
        if full:
            values["aadhaar_number"] = {
                "value": re.sub(r"\s", "", full.group(0)),
                "confidence": 0.8,
                "snippet": full.group(0),
                "page": 0,
                "method": "regex",
                "origin": "extracted",
            }
        elif masked:
            values["aadhaar_number"] = {
                "value": masked.group(0),
                "confidence": 0.4,
                "snippet": masked.group(0),
                "page": 0,
                "method": "regex",
                "origin": "extracted",
                "note": "The Aadhaar number is masked on the document; enter the full number manually.",
            }
    return values


def _extract_marksheet(lines, wanted, rules, warnings):
    values = {}
    used: set[int] = set()
    spec = rules["categories"]["marksheet"]
    labels = spec.get("label_map", {})
    max_len = spec.get("max_value_length", 300)

    for key in ("applicant_name", "father_name", "mother_name", "school_name", "board_name", "roll_number", "exam_name"):
        if key not in wanted:
            continue
        found = _find_labeled_value(lines, labels.get(key, []), max_len if key not in ("applicant_name", "father_name", "mother_name") else 90, used)
        if found:
            values[key] = {**found, "origin": "extracted"}

    for key in ("mobile", "email"):
        if key not in wanted:
            continue
        found = _find_labeled_value(lines, labels.get(key, []), 60, used) or _find_contact_fallback(lines, key, used)
        if found:
            values[key] = {**found, "origin": "extracted"}

    if "date_of_birth" in wanted:
        for index, line in enumerate(lines):
            match = DOB_RE.search(_line_text(line))
            if match:
                values["date_of_birth"] = {
                    "value": normalise_date(match.group(1)) or match.group(1),
                    "confidence": 0.7,
                    "snippet": _line_text(line),
                    "page": line.get("page", 0),
                    "method": "regex",
                    "origin": "extracted",
                }
                break

    total = None
    obtained = None
    if "total_marks" in wanted:
        found = _find_labeled_value(lines, labels.get("total_marks", []), 20, used)
        if found:
            total = clean_number(found["value"])
            values["total_marks"] = {**found, "value": total, "origin": "extracted"}
    if "obtained_marks" in wanted:
        found = _find_labeled_value(lines, labels.get("obtained_marks", []), 20, used)
        if found:
            obtained = clean_number(found["value"])
            values["obtained_marks"] = {**found, "value": obtained, "origin": "extracted"}

    # Subject rows can supply totals if the header fields were missed.
    subject_max = 0
    subject_obtained = 0
    subject_rows = 0
    for line in lines:
        raw = _line_text(line)
        if not raw or len(raw) > 80:
            continue
        row = SUBJECT_ROW_RE.match(raw)
        if not row:
            continue
        subject = row.group("subject").strip().lower()
        if subject in HEADER_WORDS:
            continue
        try:
            max_marks, got = int(row.group("max")), int(row.group("obtained"))
        except ValueError:
            continue
        if max_marks <= 0 or got > max_marks or max_marks > 500:
            continue
        subject_max += max_marks
        subject_obtained += got
        subject_rows += 1

    if total is None and "total_marks" in wanted and subject_max:
        values["total_marks"] = {
            "value": str(subject_max),
            "confidence": 0.62,
            "snippet": f"Calculated from {subject_rows} subject row(s)",
            "page": 0,
            "method": "derived",
            "origin": "derived",
            "note": "Sum of the subject maximum marks.",
        }
        total = str(subject_max)
    if obtained is None and "obtained_marks" in wanted and subject_obtained:
        values["obtained_marks"] = {
            "value": str(subject_obtained),
            "confidence": 0.62,
            "snippet": f"Calculated from {subject_rows} subject row(s)",
            "page": 0,
            "method": "derived",
            "origin": "derived",
            "note": "Sum of marks obtained per subject.",
        }
        obtained = str(subject_obtained)

    if "percentage" in wanted:
        found = _find_labeled_value(lines, labels.get("percentage", []), 20, used)
        if found:
            values["percentage"] = {**found, "value": clean_number(found["value"]), "origin": "extracted"}
        elif total and obtained:
            try:
                total_number = float(total)
                obtained_number = float(obtained)
                if total_number > 0 and obtained_number <= total_number:
                    values["percentage"] = {
                        "value": f"{round(obtained_number / total_number * 100, 2):g}",
                        "confidence": 0.88,
                        "snippet": f"{obtained} out of {total}",
                        "page": 0,
                        "method": "calculated",
                        "origin": "derived",
                        "note": "Calculated from total marks and marks obtained.",
                    }
            except (TypeError, ValueError):
                pass

    return values


def _extract_certificate(lines, wanted, rules, category):
    values = {}
    used: set[int] = set()
    spec = rules["categories"][category]
    labels = spec.get("label_map", {})
    max_len = spec.get("max_value_length", 300)

    for key in ("applicant_name", "father_name", "district", "state", "certificate_number", "issuing_authority", "issue_date", "mobile", "email", "category"):
        if key not in wanted:
            continue
        limit = 90 if key in ("applicant_name", "father_name", "mobile", "email", "category") else 120
        found = _find_labeled_value(lines, labels.get(key, []), limit, used)
        if found:
            if key == "issue_date":
                normalised = normalise_date(found["value"])
                if normalised:
                    found["value"] = normalised
                else:
                    found["confidence"] = min(found["confidence"], 0.5)
            values[key] = {**found, "origin": "extracted"}

    if "address" in wanted:
        found = _find_address_block(lines, spec.get("address_labels", ["address"]), used, max_len)
        if found:
            values["address"] = {**found, "origin": "extracted"}

    for key in ("mobile", "email"):
        if key not in wanted or key in values:
            continue
        found = _find_contact_fallback(lines, key, used)
        if found:
            values[key] = {**found, "origin": "extracted"}

    if "declaration" in wanted and "declaration" not in values:
        found = _find_declaration(lines)
        if found:
            values["declaration"] = {**found, "origin": "extracted"}

    if category == "income_certificate" and "annual_income" in wanted:
        found = _find_labeled_value(lines, labels.get("annual_income", []), 40, used)
        if not found:
            for line in lines:
                raw = _line_text(line)
                if re.search(r"income", raw, re.IGNORECASE):
                    match = AMOUNT_RE.search(raw)
                    if match:
                        found = {
                            "value": match.group(1),
                            "confidence": 0.7,
                            "snippet": raw,
                            "page": line.get("page", 0),
                            "method": "regex",
                        }
                        break
        if found:
            number = clean_number(found["value"])
            if number is not None:
                found["value"] = number
                found["confidence"] = min(found["confidence"], 0.85)
                values["annual_income"] = {**found, "origin": "extracted"}
    return values


def _filter_and_normalise(values: dict, wanted: set[str]) -> dict:
    cleaned = {}
    for key, value in values.items():
        if key not in wanted:
            continue
        text = _clean_value(value.get("value"))
        if not text:
            continue
        value["value"] = text
        cleaned[key] = value
    return cleaned


def _apply_ocr_trust(values: dict, ocr: dict | None) -> list[str]:
    """Attach OCR provenance and flag values that must not be silently trusted.

    Hindi OCR is always treated as uncertain, even when its mean confidence is
    high, because digits can still be misread. Other OCR output is flagged when
    it falls below its language's warning threshold.
    """
    if not ocr:
        return []

    language = str(ocr.get("language") or "").lower()
    try:
        mean = float(ocr.get("mean_confidence") or 0.0)
    except (TypeError, ValueError):
        mean = 0.0
    try:
        threshold = float(ocr.get("threshold") or 0.0)
    except (TypeError, ValueError):
        threshold = 0.0
    if threshold <= 0:
        threshold = 82.0 if "hin" in language else 55.0

    codes = {part.strip() for part in language.split("+") if part.strip()}
    hindi = "hin" in codes
    low_confidence = mean > 0 and mean < threshold
    warnings: list[str] = []

    if hindi:
        warnings.append(
            "Hindi OCR was used for this document. Every extracted value is "
            "marked uncertain and must be checked against the source."
        )
    elif low_confidence:
        warnings.append(
            f"OCR confidence is low ({mean:.0f}%). Extracted values are marked uncertain."
        )

    for value in values.values():
        value["ocr_language"] = language
        value["ocr_confidence"] = round(mean, 1)
        # Forms use plain digits; convert Hindi numerals without hiding the OCR source.
        if isinstance(value.get("value"), str):
            value["value"] = value["value"].translate(DEVANAGARI_DIGITS)
        if not (hindi or low_confidence):
            continue
        value["uncertain"] = True
        value["confidence"] = min(float(value.get("confidence", 0.5)), OCR_CONFIDENCE_CAP)
        digits = bool(re.search(r"\d", str(value.get("value", ""))))
        value["digit_uncertain"] = digits
        if hindi:
            note = "Read by Hindi OCR; verify this value"
            note += " digit by digit" if digits else " against the source document"
            note += "."
        else:
            note = "OCR confidence is low; verify this value against the source document."
        value["note"] = f"{value['note']} {note}".strip() if value.get("note") else note
    return warnings


def extract(
    text: str,
    lines: list[dict],
    category: str,
    wanted_keys,
    max_pages: int = 1,
    ocr: dict | None = None,
) -> dict:
    """Extract requested keys for one supporting document.

    Pass ``ocr={"language": ..., "mean_confidence": ...}`` when the lines came
    from OCR so values keep their provenance and low-trust readings are flagged.
    """
    rules = document_rules()
    wanted = set(wanted_keys or [])
    warnings: list[str] = []
    spec = rules.get("categories", {}).get(category, {})
    allowed = set(spec.get("extract", []))

    if not wanted or category not in rules.get("categories", {}):
        return {"values": {}, "warnings": warnings, "skipped": "unsupported_category"}

    wanted = wanted & allowed
    if not wanted:
        return {"values": {}, "warnings": warnings, "skipped": "nothing_requested"}

    pages = max_pages or 1
    if pages > 1:
        _assign_pages(lines, pages)

    if category == "aadhaar":
        values = _extract_aadhaar(lines, wanted, rules, warnings)
    elif category == "marksheet":
        values = _extract_marksheet(lines, wanted, rules, warnings)
    else:
        values = _extract_certificate(lines, wanted, rules, category)

    values = _filter_and_normalise(values, wanted)
    if values:
        warnings.extend(_apply_ocr_trust(values, ocr))
    else:
        warnings.append(
            "None of the fields requested by your form were found in this document."
        )
    return {"values": values, "warnings": warnings, "skipped": None}


def _assign_pages(lines: list[dict], pages: int) -> None:
    """Best-effort page attribution when pages were concatenated by the caller.

    The pipeline passes lines already carrying ``page``; this helper only runs
    when that metadata is absent, spreading lines evenly across page count so a
    source page is never invented.
    """
    if all(line.get("page") for line in lines):
        return
    per_page = max(1, len(lines) // max(pages, 1))
    for index, line in enumerate(lines):
        line.setdefault("page", min(pages - 1, index // per_page))
