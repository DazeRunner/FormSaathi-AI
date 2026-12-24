from __future__ import annotations

from services import field_mapper
from services.label_matcher import NON_FILLABLE_KEY, match_label


def form_field(field_id, label, key, field_type="text", **extra):
    field = {
        "id": field_id,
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
    field.update(extra)
    return field


def document(doc_id, category, values, label="Document"):
    return {
        "id": doc_id,
        "filename": f"{doc_id}.pdf",
        "category": category,
        "category_label_en": label,
        "category_label_hi": label,
        "extracted": {"values": values},
    }


def test_high_confidence_value_needs_review_not_auto_confirm():
    form = {"fields": [form_field("f1", "Applicant Name", "applicant_name")]}
    docs = [
        document(
            "d1",
            "marksheet",
            {"applicant_name": {"value": "Aarav Sharma", "confidence": 0.9, "origin": "extracted"}},
        )
    ]
    result = field_mapper.build_mapping(form, docs)
    item = result["mapping"][0]
    assert item["value"] == "Aarav Sharma"
    assert item["status"] == "review"
    assert item["source"]["doc_id"] == "d1"
    assert result["summary"]["mapped"] == 1


def test_conflicting_documents_are_flagged_with_alternatives():
    form = {"fields": [form_field("f1", "Permanent Address", "address", "address")]}
    docs = [
        document("d1", "residence_certificate", {"address": {"value": "42, Shanti Nagar, Pune", "confidence": 0.85}}),
        document("d2", "aadhaar", {"address": {"value": "42, Shanti Nagar, Kothrud, Pune", "confidence": 0.8}}),
    ]
    item = field_mapper.build_mapping(form, docs)["mapping"][0]
    assert item["status"] == "conflict"
    assert len(item["alternatives"]) == 2
    assert {alternative["value"] for alternative in item["alternatives"]} == {
        "42, Shanti Nagar, Pune",
        "42, Shanti Nagar, Kothrud, Pune",
    }


def test_missing_value_is_not_invented():
    form = {"fields": [form_field("f1", "Annual Family Income", "annual_income", "number")]}
    item = field_mapper.build_mapping(form, [])["mapping"][0]
    assert item["status"] == "missing"
    assert item["value"] == ""


def test_signature_and_photo_are_skipped():
    form = {
        "fields": [
            form_field("f1", "Signature of Applicant", NON_FILLABLE_KEY, non_fillable=True),
            form_field("f2", "Photograph", NON_FILLABLE_KEY, non_fillable=True),
        ]
    }
    result = field_mapper.build_mapping(form, [])
    assert [item["status"] for item in result["mapping"]] == ["skip", "skip"]
    assert result["summary"]["skipped"] == 2


def test_certificate_number_uses_document_context():
    form = {"fields": [form_field("f1", "Income Certificate Number", "certificate_number")]}
    docs = [
        document("d1", "residence_certificate", {"certificate_number": {"value": "RES/2025/4471", "confidence": 0.9}}),
        document("d2", "income_certificate", {"certificate_number": {"value": "INC/2025/10842", "confidence": 0.9}}),
    ]
    item = field_mapper.build_mapping(form, docs)["mapping"][0]
    assert item["value"] == "INC/2025/10842"
    assert item["status"] == "review"
    assert item["source"]["doc_category"] == "income_certificate"


def test_missing_pincode_is_derived_from_the_address_and_still_needs_review():
    form = {
        "fields": [
            form_field("f1", "PIN Code", "pincode", "pincode"),
            form_field("f2", "Permanent Address", "address", "address"),
        ]
    }
    docs = [
        document(
            "d1",
            "residence_certificate",
            {
                "address": {
                    "value": "42, Shanti Nagar, Kothrud, Pune, Maharashtra - 411038",
                    "confidence": 0.85,
                    "snippet": "Address: 42, Shanti Nagar, Kothrud, Pune, Maharashtra - 411038",
                }
            },
            label="Residence Certificate",
        )
    ]
    result = field_mapper.build_mapping(form, docs)
    pincode = result["mapping"][0]
    assert pincode["value"] == "411038"
    assert pincode["origin"] == "derived"
    assert pincode["status"] == "review"
    assert pincode["validation"]["valid"] is True
    assert pincode["source"]["doc_id"] == "d1"
    assert pincode["source"]["doc_label_en"] == "Residence Certificate"
    assert "derived from the address" in pincode["source"]["note"].lower()
    assert result["summary"]["derived"] == 1


def test_pincode_is_not_derived_when_address_candidates_disagree():
    form = {
        "fields": [
            form_field("f1", "PIN Code", "pincode", "pincode"),
            form_field("f2", "Permanent Address", "address", "address"),
        ]
    }
    docs = [
        document(
            "d1",
            "residence_certificate",
            {"address": {"value": "42, Shanti Nagar, Pune, Maharashtra - 411038", "confidence": 0.85}},
        ),
        document(
            "d2",
            "aadhaar",
            {"address": {"value": "42, Shanti Nagar, Nashik, Maharashtra - 422001", "confidence": 0.8}},
        ),
    ]
    result = field_mapper.build_mapping(form, docs)
    pincode = result["mapping"][0]
    assert pincode["status"] == "missing"
    assert pincode["value"] == ""
    assert result["summary"]["derived"] == 0


def test_extracted_pincode_is_not_replaced_by_derived_value():
    form = {
        "fields": [
            form_field("f1", "PIN Code", "pincode", "pincode"),
            form_field("f2", "Permanent Address", "address", "address"),
        ]
    }
    docs = [
        document(
            "d1",
            "residence_certificate",
            {
                "address": {"value": "42, Shanti Nagar, Pune, Maharashtra - 411038", "confidence": 0.85},
                "pincode": {"value": "422001", "confidence": 0.9},
            },
        )
    ]
    result = field_mapper.build_mapping(form, docs)
    pincode = result["mapping"][0]
    assert pincode["value"] == "422001"
    assert pincode["origin"] == "extracted"
    assert result["summary"]["derived"] == 0


def test_mobile_email_category_and_declaration_are_mapped_and_normalised():
    form = {
        "fields": [
            form_field("f1", "Mobile Number", "mobile", "phone"),
            form_field("f2", "Email Address", "email", "email"),
            form_field("f3", "Category", "category", "choice"),
            form_field("f4", "Declaration", "declaration", "checkbox"),
        ]
    }
    docs = [
        document(
            "d1",
            "income_certificate",
            {
                "mobile": {"value": "+91 98765 43210", "confidence": 0.9},
                "email": {"value": "aarav.sharma@example.com", "confidence": 0.9},
                "category": {"value": "General", "confidence": 0.9},
                "declaration": {"value": "Yes", "confidence": 0.72},
            },
            label="Income Certificate",
        )
    ]
    mapping = {
        item["canonical_key"]: item
        for item in field_mapper.build_mapping(form, docs)["mapping"]
    }
    assert mapping["mobile"]["value"] == "9876543210"
    assert mapping["email"]["value"] == "aarav.sharma@example.com"
    assert mapping["category"]["value"] == "General"
    assert mapping["declaration"]["value"] == "Yes"
    assert mapping["declaration"]["field_type"] == "checkbox"
    assert all(
        mapping[key]["status"] == "review"
        for key in ("mobile", "email", "category", "declaration")
    )


def test_invalid_value_marks_field_uncertain():
    form = {"fields": [form_field("f1", "PIN Code", "pincode", "pincode")]}
    docs = [
        document(
            "d1",
            "residence_certificate",
            {"pincode": {"value": "4110", "confidence": 0.95}},
        )
    ]
    item = field_mapper.build_mapping(form, docs)["mapping"][0]
    assert item["status"] == "uncertain"
    assert item["validation"]["valid"] is False


def test_explicit_ocr_uncertainty_marks_field_uncertain_and_caps_confidence():
    form = {"fields": [form_field("f1", "Annual Family Income", "annual_income", "number")]}
    docs = [
        document(
            "d1",
            "income_certificate",
            {
                "annual_income": {
                    "value": "420000",
                    "confidence": 0.9,
                    "uncertain": True,
                    "digit_uncertain": True,
                    "note": "Read by Hindi OCR; verify this value digit by digit.",
                    "ocr_language": "hin",
                    "ocr_confidence": 91.0,
                }
            },
        )
    ]
    item = field_mapper.build_mapping(form, docs)["mapping"][0]
    assert item["status"] == "uncertain"
    assert item["confidence"] <= 0.55
    assert item["source"]["uncertain"] is True
    assert item["source"]["digit_uncertain"] is True
    assert "Hindi OCR" in item["note"]


def test_label_matching_distinguishes_family_members():
    assert match_label("Father's Name")["key"] == "father_name"
    assert match_label("Mother's Name")["key"] == "mother_name"
    assert match_label("Applicant Name")["key"] == "applicant_name"
    assert match_label("Name of School/Institution")["key"] == "school_name"
    assert match_label("Signature of Applicant")["key"] == NON_FILLABLE_KEY
    assert match_label("Date of Birth (DD/MM/YYYY)")["key"] == "date_of_birth"


def test_wanted_keys_excludes_non_fillable_fields():
    form = {
        "fields": [
            form_field("f1", "Applicant Name", "applicant_name"),
            form_field("f2", "Signature", NON_FILLABLE_KEY, non_fillable=True),
            form_field("f3", "Photograph", NON_FILLABLE_KEY, non_fillable=True),
        ]
    }
    assert field_mapper.wanted_keys(form) == ["applicant_name"]
