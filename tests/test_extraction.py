from __future__ import annotations

import pytest

from services import answer_validator, conflict_detector, information_extractor, pdf_extractor
from services.document_classifier import classify
from tests.conftest import SAMPLES

MARK_SHEET_KEYS = [
    "applicant_name",
    "father_name",
    "mother_name",
    "school_name",
    "board_name",
    "roll_number",
    "exam_name",
    "total_marks",
    "obtained_marks",
    "percentage",
    "date_of_birth",
]


def sample_lines(filename: str):
    pages = pdf_extractor.extract_pages(SAMPLES / filename)
    lines = []
    for page in pages:
        for line in page["lines"]:
            lines.append({**line, "page": page["index"]})
    return lines


def sample_text(filename: str) -> str:
    return "\n".join(line["text"] for line in sample_lines(filename))


def text_lines(text: str, page: int = 0):
    lines = []
    y = 80.0
    for raw in text.strip().splitlines():
        lines.append(
            {
                "text": raw,
                "bbox": [40.0, y, 540.0, y + 12],
                "size": 10,
                "confidence": 100,
                "page": page,
            }
        )
        y += 16
    return lines


@pytest.mark.parametrize(
    "filename, expected",
    [
        ("marksheet_10th.pdf", "marksheet"),
        ("income_certificate.pdf", "income_certificate"),
        ("residence_certificate.pdf", "residence_certificate"),
        ("aadhaar_synthetic.pdf", "aadhaar"),
    ],
)
def test_document_classification(filename, expected):
    result = classify(sample_text(filename))
    assert result["category"] == expected
    assert result["confidence"] > 0.6


def test_unknown_document_is_not_forced_into_a_category():
    result = classify("Shopping list: milk, bread, eggs")
    assert result["category"] == "unknown"


def test_marksheet_extraction():
    lines = sample_lines("marksheet_10th.pdf")
    text = "\n".join(line["text"] for line in lines)
    result = information_extractor.extract(text, lines, "marksheet", MARK_SHEET_KEYS)
    values = result["values"]

    assert values["applicant_name"]["value"] == "Aarav Sharma"
    assert values["father_name"]["value"] == "Rajesh Sharma"
    assert values["mother_name"]["value"] == "Sunita Sharma"
    assert values["roll_number"]["value"] == "1234567"
    assert values["total_marks"]["value"] == "500"
    assert values["obtained_marks"]["value"] == "437"
    assert values["percentage"]["value"] == "87.4"
    assert values["percentage"]["origin"] == "extracted"
    assert values["school_name"]["value"].startswith("Greenwood")


def test_percentage_is_derived_when_not_printed():
    lines = [line for line in sample_lines("marksheet_10th.pdf") if "Percentage:" not in line["text"]]
    text = "\n".join(line["text"] for line in lines)
    result = information_extractor.extract(text, lines, "marksheet", MARK_SHEET_KEYS)
    percentage = result["values"]["percentage"]
    assert percentage["origin"] == "derived"
    assert percentage["value"] == "87.4"


def test_income_certificate_extraction():
    lines = sample_lines("income_certificate.pdf")
    text = "\n".join(line["text"] for line in lines)
    result = information_extractor.extract(
        text, lines, "income_certificate",
        ["annual_income", "certificate_number", "issue_date", "issuing_authority"],
    )
    values = result["values"]
    assert values["annual_income"]["value"] == "120000"
    assert values["certificate_number"]["value"] == "INC/2025/10842"
    assert values["issue_date"]["value"] == "12/04/2025"
    assert values["issuing_authority"]["value"] == "Tehsildar, Pune"


def test_residence_certificate_extraction():
    lines = sample_lines("residence_certificate.pdf")
    text = "\n".join(line["text"] for line in lines)
    result = information_extractor.extract(
        text, lines, "residence_certificate",
        ["address", "district", "state", "certificate_number"],
    )
    values = result["values"]
    assert "Kothrud" in values["address"]["value"]
    assert values["district"]["value"] == "Pune"
    assert values["state"]["value"] == "Maharashtra"


def test_only_requested_keys_are_extracted():
    lines = sample_lines("marksheet_10th.pdf")
    text = "\n".join(line["text"] for line in lines)
    result = information_extractor.extract(text, lines, "marksheet", ["applicant_name"])
    assert set(result["values"].keys()) == {"applicant_name"}


def test_aadhaar_masked_number_is_flagged_not_invented():
    text = "Name: Test Person\nAadhaar Number: XXXX XXXX 9012\n"
    lines = text_lines(text)
    result = information_extractor.extract(text, lines, "aadhaar", ["aadhaar_number"])
    value = result["values"]["aadhaar_number"]
    assert value["value"] == "XXXX XXXX 9012"
    assert "masked" in value["note"].lower()

    validation = answer_validator.validate("aadhaar", value["value"])
    assert validation["valid"] is False
    assert "masked" in validation["message"].lower()


def test_unwanted_aadhaar_fields_are_not_collected():
    text = "Name: Test Person\nGender: Female\nAadhaar Number: XXXX XXXX 9012\n"
    lines = text_lines(text)
    result = information_extractor.extract(text, lines, "aadhaar", ["applicant_name"])
    assert set(result["values"].keys()) == {"applicant_name"}


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("15/08/2008", "15/08/2008"),
        ("15-08-2008", "15/08/2008"),
        ("2008-08-15", "15/08/2008"),
        ("15 August 2008", "15/08/2008"),
    ],
)
def test_date_normalisation(raw, expected):
    assert answer_validator.validate("date", raw)["normalized"] == expected


def test_date_only_year_is_not_accepted_as_full_dob():
    result = answer_validator.validate("date", "2008")
    assert result["valid"] is False
    assert "year" in result["message"].lower()


def test_field_validators():
    assert answer_validator.validate("pincode", "411038")["valid"] is True
    assert answer_validator.validate("pincode", "4110")["valid"] is False
    assert answer_validator.validate("phone", "+91 98765 43210")["valid"] is True
    assert answer_validator.validate("aadhaar", "1234 5678 9012")["valid"] is True
    assert answer_validator.validate("percentage", "87.4", key="percentage")["valid"] is True
    assert answer_validator.validate("percentage", "187", key="percentage")["valid"] is False
    assert answer_validator.validate("email", "not-an-email")["valid"] is False


def test_hindi_ocr_values_are_flagged_uncertain_even_at_high_confidence():
    text = "Annual Income: 420000\n"
    lines = text_lines(text)
    result = information_extractor.extract(
        text,
        lines,
        "income_certificate",
        ["annual_income"],
        ocr={"language": "hin", "mean_confidence": 91, "threshold": 82},
    )
    value = result["values"]["annual_income"]
    assert value["value"] == "420000"
    assert value["uncertain"] is True
    assert value["digit_uncertain"] is True
    assert value["confidence"] <= 0.55
    assert "Hindi OCR" in value["note"]
    assert any("Hindi OCR" in warning for warning in result["warnings"])


def test_hindi_ocr_devanagari_digits_are_converted_and_stay_uncertain():
    text = "Annual Income: १२००००\n"
    lines = text_lines(text)
    result = information_extractor.extract(
        text,
        lines,
        "income_certificate",
        ["annual_income"],
        ocr={"language": "hin", "mean_confidence": 91, "threshold": 82},
    )
    value = result["values"]["annual_income"]
    assert value["value"] == "120000"
    assert value["uncertain"] is True
    assert value["digit_uncertain"] is True
    assert value["confidence"] <= 0.55


def test_low_confidence_english_ocr_values_are_flagged():
    text = "Annual Income: 120000\n"
    lines = text_lines(text)
    result = information_extractor.extract(
        text,
        lines,
        "income_certificate",
        ["annual_income"],
        ocr={"language": "eng", "mean_confidence": 40, "threshold": 55},
    )
    value = result["values"]["annual_income"]
    assert value["uncertain"] is True
    assert value["digit_uncertain"] is True
    assert "low" in value["note"].lower()


def test_english_ocr_above_threshold_is_not_flagged():
    text = "Annual Income: 120000\n"
    lines = text_lines(text)
    result = information_extractor.extract(
        text,
        lines,
        "income_certificate",
        ["annual_income"],
        ocr={"language": "eng", "mean_confidence": 94, "threshold": 55},
    )
    value = result["values"]["annual_income"]
    assert not value.get("uncertain")
    assert value["confidence"] > 0.6


def test_contact_category_and_declaration_are_extracted_from_income_certificate():
    lines = sample_lines("income_certificate.pdf")
    text = "\n".join(line["text"] for line in lines)
    result = information_extractor.extract(
        text, lines, "income_certificate", ["mobile", "email", "category", "declaration"]
    )
    values = result["values"]
    assert values["mobile"]["value"] == "+91 98765 43210"
    assert values["email"]["value"] == "aarav.sharma@example.com"
    assert values["category"]["value"] == "General"
    assert values["declaration"]["value"] == "Yes"
    assert values["declaration"]["origin"] == "extracted"
    assert "confirm" in values["declaration"]["note"].lower()
    assert all(value["origin"] == "extracted" for value in values.values())


def test_mobile_and_email_are_found_without_labels():
    text = "Contact +91 98765 43210\nWrite to aarav.sharma@example.com\n"
    lines = text_lines(text)
    result = information_extractor.extract(text, lines, "income_certificate", ["mobile", "email"])
    values = result["values"]
    assert values["mobile"]["value"] == "+91 98765 43210"
    assert values["mobile"]["method"] == "regex"
    assert values["email"]["value"] == "aarav.sharma@example.com"
    assert values["email"]["method"] == "regex"


def test_declaration_is_not_ticked_without_a_declaration_on_the_document():
    text = "Annual Income: 120000\n"
    lines = text_lines(text)
    result = information_extractor.extract(text, lines, "income_certificate", ["declaration"])
    assert "declaration" not in result["values"]


def test_conflict_detection_ignores_formatting_only():
    candidates = [
        {"value": "15/08/2008", "doc_id": "a"},
        {"value": "15-08-2008", "doc_id": "b"},
    ]
    assert conflict_detector.detect("date_of_birth", candidates)["conflict"] is False

    conflicting = [
        {"value": "42, Shanti Nagar, Pune - 411038", "doc_id": "a"},
        {"value": "42, Shanti Nagar, Pune, Maharashtra - 411038", "doc_id": "b"},
    ]
    assert conflict_detector.detect("address", conflicting)["conflict"] is True
