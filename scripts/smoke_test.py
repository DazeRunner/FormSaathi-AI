"""Smoke-test the analysis pipeline against the synthetic sample documents.

Run:
    python scripts/smoke_test.py [--lang en]
Prints field detection, DOCUMENT CLASSIFICATION and field mapping summaries.
No server or Flask request is involved.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from services import (  # noqa: E402
    document_classifier,
    field_mapper,
    form_field_detector,
    information_extractor,
    pdf_extractor,
)

SAMPLES = ROOT / "sample_documents"


def load(path):
    pages = pdf_extractor.extract_pages(path)
    lines = []
    for page in pages:
        for line in page["lines"]:
            line["page"] = page["index"]
            lines.append(line)
    return pages, lines


def main() -> None:
    form_path = SAMPLES / "blank_scholarship_form.pdf"
    pages, _ = load(form_path)
    detection = form_field_detector.detect_fields(pages)
    print(f"Form method: digital | strategy: {detection['strategy']}")
    print(f"Detected fields: {len(detection['fields'])}")
    for field in detection["fields"]:
        print(
            f"  {field['id']:>3} {field['label'][:44]:<44} -> "
            f"{str(field['canonical_key']):<22} conf={field['confidence']:.2f} "
            f"rect={field['fill_rect']}"
        )

    wanted = field_mapper.wanted_keys({"fields": detection["fields"]})
    print(f"\nWanted keys: {wanted}\n")

    docs = []
    for name in (
        "marksheet_10th.pdf",
        "income_certificate.pdf",
        "residence_certificate.pdf",
        "aadhaar_synthetic.pdf",
    ):
        path = SAMPLES / name
        doc_pages, doc_lines = load(path)
        text = pdf_extractor.document_text(doc_pages)
        classification = document_classifier.classify(text)
        extraction = information_extractor.extract(text, doc_lines, classification["category"], wanted)
        print(f"{name}: {classification['category']} ({classification['confidence']:.2f})")
        for key, value in extraction["values"].items():
            print(f"   {key:<20} {value['value']!r:<58} conf={value['confidence']}")
        for warning in extraction["warnings"]:
            print(f"   ! {warning}")
        docs.append(
            {
                "id": name,
                "filename": name,
                "category": classification["category"],
                "category_confidence": classification["confidence"],
                "category_label_en": classification["label_en"],
                "category_label_hi": classification["label_hi"],
                "extracted": {"values": extraction["values"]},
            }
        )

    result = field_mapper.build_mapping(
        {"fields": detection["fields"]}, docs
    )
    print("\nMapping:")
    for item in result["mapping"]:
        print(
            f"  {item['label'][:36]:<36} {str(item['value'])[:30]:<30} "
            f"{item['status']:<10} src={(item['source'] or {}).get('doc_label_en', '-')}"
        )
    print("\nSummary:", result["summary"])

    fillable_pages, _ = load(SAMPLES / "blank_scholarship_form_fillable.pdf")
    widgets = pdf_extractor.extract_widgets(SAMPLES / "blank_scholarship_form_fillable.pdf")
    widget_fields = form_field_detector.detect_fields(fillable_pages, widgets=widgets)
    print(f"\nFillable widgets: {len(widgets)} | detected: {len(widget_fields['fields'])}")
    for field in widget_fields["fields"]:
        print(
            f"  {field['label'][:40]:<40} -> {field['canonical_key']} "
            f"widget={field['widget_name']}"
        )


if __name__ == "__main__":
    main()
