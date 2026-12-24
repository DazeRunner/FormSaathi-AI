"""Check Hindi OCR trust handling on synthetic printed samples."""

from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from services import field_mapper, information_extractor, ocr_engine  # noqa: E402

FONT = ROOT / "static" / "fonts" / "NotoSansDevanagari-Regular.ttf"


def render(lines: list[str], size: int = 48) -> Image.Image:
    font = ImageFont.truetype(str(FONT), size)
    image = Image.new("RGB", (1500, 90 * len(lines) + 80), "white")
    draw = ImageDraw.Draw(image)
    for index, line in enumerate(lines):
        draw.text((40, 40 + index * 90), line, fill="black", font=font)
    return image


def run_case(
    title: str,
    lines: list[str],
    category: str,
    wanted: list[str],
    ocr_request: str = "hi",
) -> dict:
    print(f"\n=== {title} ===")
    image = render(lines)
    result = ocr_engine.ocr_image(image, ocr_request, scale=1.0)
    threshold = ocr_engine.confidence_threshold(result["language"])
    print("OCR language:", result["language"], "| mean confidence:", result["mean_confidence"])
    print("Hindi threshold:", threshold, "| below threshold:", result["mean_confidence"] < threshold)
    print("OCR text:")
    print(result["text"])

    ocr_lines = [dict(line, page=0) for line in result["lines"]]
    extraction = information_extractor.extract(
        result["text"],
        ocr_lines,
        category,
        wanted,
        ocr={
            "language": result["language"],
            "mean_confidence": result["mean_confidence"],
            "threshold": threshold,
        },
    )
    print("Extraction warnings:")
    for warning in extraction["warnings"]:
        print("  -", warning)
    print("Values:")
    for key, value in extraction["values"].items():
        print(
            f"  {key}: {value['value']!r} | confidence={value['confidence']:.2f}"
            f" | uncertain={value.get('uncertain', False)}"
            f" | digits={value.get('digit_uncertain', False)}"
            f" | ocr={value.get('ocr_language')}/{value.get('ocr_confidence')}"
        )
        print("    note:", value.get("note", ""))
    if not extraction["values"]:
        print("  (no values extracted)")
    return extraction


def mapping_demo(values: dict) -> None:
    print("\n=== Mapping result for an OCR-flagged Hindi value ===")
    if "aadhaar_number" in values:
        key, label, field_type = "aadhaar_number", "Aadhaar Number", "aadhaar"
    elif "applicant_name" in values:
        key, label, field_type = "applicant_name", "Applicant Name", "text"
    else:
        print("(no extracted value to map)")
        return
    form = {
        "fields": [
            {
                "id": "f1",
                "label": label,
                "label_raw": label,
                "canonical_key": key,
                "type": field_type,
                "page": 0,
                "fill_rect": [100.0, 100.0, 300.0, 110.0],
                "font_size": 9.0,
                "confidence": 0.9,
                "match_score": 0.95,
                "source": "label",
                "widget_name": None,
                "non_fillable": False,
            }
        ]
    }
    document = {
        "id": "d1",
        "filename": "hindi_sample.png",
        "category": "aadhaar",
        "category_label_en": "Identity Document (Aadhaar)",
        "category_label_hi": "पहचान पत्र (आधार)",
        "extracted": {"values": values},
    }
    item = field_mapper.build_mapping(form, [document])["mapping"][0]
    print("status:", item["status"])
    print("confidence:", item["confidence"], f"({item['confidence_percent']}%)")
    print("note:", item["note"])
    print("source uncertain flag:", item["source"]["uncertain"])
    print("source digit flag:", item["source"]["digit_uncertain"])


def main() -> None:
    original = run_case(
        "Original Hindi sample (name + income)",
        ["आवेदक का नाम: आरव शर्मा", "वार्षिक आय: 120000"],
        "income_certificate",
        ["applicant_name", "annual_income"],
    )
    digits = run_case(
        "Hindi digit sample (name + Aadhaar number)",
        ["नाम: आरव शर्मा", "आधार संख्या: 1234 5678 9012"],
        "aadhaar",
        ["applicant_name", "aadhaar_number"],
    )
    digits_only = run_case(
        "Hindi OCR digits only (Aadhaar pattern, English + Hindi model)",
        ["1234 5678 9012"],
        "aadhaar",
        ["aadhaar_number"],
        ocr_request="both",
    )
    # The mapping demo uses the first run that actually extracted a value.
    mapping_demo(
        digits_only["values"] or digits["values"] or original["values"]
    )


if __name__ == "__main__":
    main()
