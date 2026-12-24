"""Direct tests for blank-form field detection rules."""

from __future__ import annotations

from services.form_field_detector import detect_fields


def _detect(*lines, is_scanned: bool = False) -> list[dict]:
    """Run detection on one page. Each line is (text, bbox[, ocr_confidence])."""
    entries = [
        {
            "text": item[0],
            "bbox": item[1],
            "confidence": item[2] if len(item) > 2 else 95.0,
            "size": 10.0,
        }
        for item in lines
    ]
    page = {"index": 0, "width": 595, "height": 842, "lines": entries}
    return detect_fields([page], widgets=None, is_scanned=is_scanned)["fields"]


def test_colon_label_is_detected_with_its_key_and_fill_area():
    fields = _detect(("10. Permanent Address:", [60, 300, 180, 312]))
    assert len(fields) == 1
    field = fields[0]
    assert field["canonical_key"] == "address"
    assert field["label"] == "10. Permanent Address"
    assert field["source"] == "label"
    assert field["confidence"] == 0.9
    assert field["fill_rect"] == [186.0, 299.0, 446.0, 313.0]

    full_width = _detect(("7. आधार संख्या：", [60, 300, 180, 312]))
    assert [entry["canonical_key"] for entry in full_width] == ["aadhaar_number"]


def test_visarga_at_label_end_is_accepted_for_a_known_label():
    fields = _detect(("7. परीक्षा का नामः", [60, 300, 180, 312], 70.0), is_scanned=True)
    assert len(fields) == 1
    field = fields[0]
    assert field["canonical_key"] == "exam_name"
    assert field["label"] == "7. परीक्षा का नाम"
    assert field["source"] == "label"
    assert field["confidence"] == 0.63


def test_real_visarga_words_are_not_treated_as_labels():
    fields = _detect(
        ("अतः", [60, 300, 100, 312]),
        ("पुनः", [60, 320, 100, 332]),
        ("विशेषतः", [60, 340, 120, 352]),
    )
    assert fields == []


def test_underscore_label_places_the_value_on_the_run():
    text = "Applicant Name ____________"
    bbox = [60, 300, 260, 312]
    fields = _detect((text, bbox))
    assert len(fields) == 1
    field = fields[0]
    assert field["canonical_key"] == "applicant_name"
    assert field["source"] == "underline"
    char_width = (bbox[2] - bbox[0]) / len(text)
    assert field["fill_rect"][0] == round(bbox[0] + char_width * text.index("_") + 2, 2)
    assert field["fill_rect"][2] == round(bbox[2] - 2, 2)


def test_checkbox_row_marks_a_tick_box():
    text = "23. Declaration: I declare that the information is true [ ]"
    bbox = [60, 300, 400, 312]
    fields = _detect((text, bbox))
    assert len(fields) == 1
    field = fields[0]
    assert field["type"] == "checkbox"
    assert field["source"] == "checkbox"
    assert field["canonical_key"] == "declaration"
    char_width = (bbox[2] - bbox[0]) / len(text)
    assert field["fill_rect"][0] == round(bbox[0] + char_width * text.index("[ ]") + 2, 2)
    assert field["fill_rect"][1] == bbox[1]
    assert field["fill_rect"][3] == bbox[3]


def test_hindi_declaration_checkbox_is_matched():
    text = "10. घोषणा: मैं घोषित करता/करती हूँ कि ऊपर दी गई जानकारी सत्य है। [ ]"
    fields = _detect((text, [60, 300, 500, 312]))
    assert len(fields) == 1
    assert fields[0]["type"] == "checkbox"
    assert fields[0]["canonical_key"] == "declaration"


def test_section_headings_are_skipped_even_when_they_contain_a_label():
    fields = _detect(
        ("Section A: Applicant Name:", [60, 240, 260, 252]),
        ("भाग अ: आवेदक का नाम:", [60, 260, 260, 272]),
        ("Part B: Bank Details:", [60, 280, 260, 292]),
    )
    assert fields == []
