"""Map extracted document values onto blank-form fields.

The mapper never chooses between conflicting documents: it records every
candidate and marks the field ``conflict`` so the user decides. Statuses:

``review``     normal mapped value, waiting for user confirmation
``uncertain``  low confidence, invalid data type, or a masked/partial value
``conflict``   two documents disagree
``missing``    no document supplied this field
``skip``       signature/photograph area (must stay blank)
"""

from __future__ import annotations

import re

from services import answer_validator, conflict_detector
from services.document_classifier import category_label
from services.label_matcher import NON_FILLABLE_KEY
from services.rules import document_rules, field_rules


# Values explicitly flagged by OCR trust checks must never display as confident.
OCR_UNCERTAIN_CONFIDENCE_CAP = 0.55
PIN_RE = re.compile(r"\b(\d{6})\b")
DERIVED_PIN_CONFIDENCE = 0.62

# A field label may name its document context ("Income Certificate Number").
# When it does, values from that document type win over other documents.
CONTEXT_HINTS = {
    "income": "income_certificate",
    "residence": "residence_certificate",
    "domicile": "residence_certificate",
    "aadhaar": "aadhaar",
    "marksheet": "marksheet",
    "school": "marksheet",
    "board": "marksheet",
    "university": "marksheet",
}


def _candidate_score(value: dict, category: str, allowed_sources: list[str]) -> float:
    confidence = float(value.get("confidence", 0.0))
    if category in allowed_sources:
        confidence += 0.06
    return confidence


def _candidate_record(value: dict, doc: dict) -> dict:
    return {
        "value": value.get("value", ""),
        "confidence": round(float(value.get("confidence", 0.0)), 3),
        "confidence_percent": int(round(float(value.get("confidence", 0.0)) * 100)),
        "origin": value.get("origin", "extracted"),
        "doc_id": doc.get("id"),
        "doc_filename": doc.get("filename"),
        "doc_category": doc.get("category"),
        "doc_label_en": doc.get("category_label_en") or category_label(doc.get("category", ""), "en"),
        "doc_label_hi": doc.get("category_label_hi") or category_label(doc.get("category", ""), "hi"),
        "page": value.get("page", 0),
        "snippet": value.get("snippet", ""),
        "note": value.get("note", ""),
        "method": value.get("method", "extracted"),
        "uncertain": bool(value.get("uncertain")),
        "digit_uncertain": bool(value.get("digit_uncertain")),
        "ocr_language": value.get("ocr_language"),
        "ocr_confidence": value.get("ocr_confidence"),
    }


def build_mapping(form: dict, documents: list[dict], rules: dict | None = None) -> dict:
    """Return ``{"mapping": [...], "summary": {...}}``."""
    rules = rules or field_rules()
    doc_rules = document_rules()
    matching = rules.get("matching", {})
    uncertain_threshold = float(matching.get("uncertain_confidence", 0.62))
    fields = form.get("fields", [])

    mapping: list[dict] = []
    for field in fields:
        key = field.get("canonical_key")
        spec = rules.get("canonical_fields", {}).get(key, {}) if key else {}
        allowed_sources = spec.get("allowed_sources", [])
        record = {
            "field_id": field["id"],
            "label": field.get("label") or field.get("label_raw") or "Field",
            "canonical_key": key,
            "field_type": field.get("type", "text"),
            "page": field.get("page", 0),
            "fill_rect": field.get("fill_rect"),
            "widget_name": field.get("widget_name"),
            "detection_confidence": field.get("confidence", 0.0),
            "field_source": field.get("source"),
            "non_fillable": bool(field.get("non_fillable")) or key == NON_FILLABLE_KEY,
            "value": "",
            "origin": "none",
            "confidence": 0.0,
            "confidence_percent": 0,
            "status": "missing",
            "source": None,
            "alternatives": [],
            "validation": {"valid": False, "message": ""},
            "note": "",
        }

        if record["non_fillable"]:
            record.update(
                status="skip",
                note="Signature and photograph areas are deliberately left blank.",
            )
            mapping.append(record)
            continue

        if not key:
            record.update(
                status="missing",
                note="This printed label could not be matched to a known document field.",
            )
            mapping.append(record)
            continue

        if not spec:
            record.update(
                status="missing",
                note="No extraction rule exists for this field.",
            )
            mapping.append(record)
            continue

        candidates: list[dict] = []
        for doc in documents:
            extracted = (doc.get("extracted") or {}).get("values", {})
            value = extracted.get(key)
            if not value:
                continue
            if not str(value.get("value", "")).strip():
                continue
            candidates.append(_candidate_record(value, doc))

        if not candidates:
            record.update(
                status="missing",
                note="None of the uploaded documents contained a reliable value for this field.",
            )
            mapping.append(record)
            continue

        label_lower = str(record["label"]).lower()
        hinted = {category for word, category in CONTEXT_HINTS.items() if word in label_lower}
        if hinted:
            contextual = [item for item in candidates if item.get("doc_category") in hinted]
            if contextual:
                candidates = contextual

        candidates.sort(
            key=lambda candidate: (
                _candidate_score(candidate, candidate.get("doc_category"), allowed_sources),
                candidate["confidence"],
            ),
            reverse=True,
        )
        primary = candidates[0]
        conflict = conflict_detector.detect(key, candidates)

        validation = answer_validator.validate(
            record["field_type"], primary["value"], spec.get("options"), key=key
        )
        value = validation.get("normalized") or primary["value"]

        name_score = float(field.get("match_score", 0.0))
        combined = 0.55 * name_score + 0.45 * primary["confidence"]
        if primary.get("uncertain"):
            # Do not let a confident label match hide a low-trust OCR value.
            combined = min(
                combined,
                float(primary.get("confidence", combined)),
                OCR_UNCERTAIN_CONFIDENCE_CAP,
            )
        if primary.get("doc_category") not in allowed_sources:
            combined -= 0.08
            record["note"] = "The source document type is unusual for this field; please verify."

        record.update(
            value=value,
            origin=primary.get("origin", "extracted"),
            source=primary,
            confidence=round(max(0.05, min(0.98, combined)), 3),
            confidence_percent=int(round(max(0.05, min(0.98, combined)) * 100)),
            alternatives=candidates,
            validation=validation,
        )

        if conflict["conflict"]:
            record["status"] = "conflict"
            record["note"] = "Uploaded documents give different values. Choose the correct one."
        elif not validation["valid"]:
            record["status"] = "uncertain"
            record["note"] = validation.get("message") or "This value needs verification."
        elif primary.get("uncertain"):
            record["status"] = "uncertain"
            record["note"] = primary.get("note") or (
                "This value was read by OCR; verify it against the source document."
            )
        elif combined < uncertain_threshold:
            record["status"] = "uncertain"
            record["note"] = record["note"] or "Low extraction confidence; please verify carefully."
        else:
            record["status"] = "review"
        mapping.append(record)

    _derive_pincode(mapping, fields)

    summary = {
        "total": len(mapping),
        "fillable": sum(1 for item in mapping if item["status"] != "skip"),
        "mapped": sum(1 for item in mapping if item["value"]),
        "missing": sum(1 for item in mapping if item["status"] == "missing"),
        "conflicts": sum(1 for item in mapping if item["status"] == "conflict"),
        "uncertain": sum(1 for item in mapping if item["status"] == "uncertain"),
        "skipped": sum(1 for item in mapping if item["status"] == "skip"),
        "review": sum(1 for item in mapping if item["status"] == "review"),
        "derived": sum(1 for item in mapping if item["origin"] == "derived"),
    }
    return {"mapping": mapping, "summary": summary}


def _derive_pincode(mapping: list[dict], fields: list[dict]) -> None:
    """Suggest a missing PIN code from the mapped address, for review."""
    pincode = next(
        (
            item for item in mapping
            if item.get("canonical_key") == "pincode" and item.get("status") == "missing"
        ),
        None,
    )
    if pincode is None:
        return
    address = next(
        (item for item in mapping if item.get("canonical_key") == "address" and item.get("value")),
        None,
    )
    if address is None:
        return
    # Do not guess when the address candidates name different PIN codes.
    values = [address.get("value")] + [alt.get("value") for alt in address.get("alternatives") or []]
    pins = {match[-1] for match in (PIN_RE.findall(str(value or "")) for value in values) if match}
    if len(pins) != 1:
        return
    validation = answer_validator.validate("pincode", pins.pop())
    if not validation["valid"]:
        return
    field = next((item for item in fields if item["id"] == pincode["field_id"]), {})
    name_score = float(field.get("match_score", 0.0))
    combined = 0.55 * name_score + 0.45 * DERIVED_PIN_CONFIDENCE
    source = dict(address.get("source") or {})
    source["note"] = "PIN code derived from the address; confirm it against the source."
    pincode.update(
        value=validation["normalized"],
        origin="derived",
        status="review",
        confidence=round(combined, 3),
        confidence_percent=int(round(combined * 100)),
        source=source,
        validation=validation,
        note="This PIN code was not printed as its own field; it comes from the address above.",
    )


def wanted_keys(form: dict) -> list[str]:
    """Canonical keys the blank form actually asks for."""
    keys = []
    for field in form.get("fields", []):
        key = field.get("canonical_key")
        if key and key != NON_FILLABLE_KEY and key not in keys:
            keys.append(key)
    return keys


def confirmable_fields(mapping: list[dict]) -> list[dict]:
    return [item for item in mapping if item["status"] != "skip"]
