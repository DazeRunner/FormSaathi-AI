from __future__ import annotations

import io
import time

import fitz
import pytest

from tests.conftest import csrf_token, upload_many, upload_pdf


def wait_for_analysis(app, token: str, timeout: float = 40.0):
    storage = app.extensions["storage"]
    deadline = time.time() + timeout
    while time.time() < deadline:
        meta = storage.load_meta(token)
        if not (meta.get("progress") or {}).get("running"):
            return meta
        time.sleep(0.1)
    pytest.fail("analysis did not finish in time")


def analyse(client, form_filename: str, doc_filenames: list[str]):
    token = csrf_token(client)
    response = upload_pdf(client, token, "/upload/form", "form_file", form_filename)
    assert response.status_code == 302

    token = csrf_token(client)
    response = upload_many(client, token, "/upload/documents", "documents", doc_filenames)
    assert response.status_code == 302

    response = client.post("/analyse", data={"csrf_token": token})
    assert response.status_code == 302

    session = client.get_cookie("fs_session")
    meta = wait_for_analysis(client.application, session.value)
    assert meta["status"] == "analysed", meta.get("progress")
    return session.value


def confirm_every_field(client, token: str, mapping: list[dict], choice_overrides=None):
    choice_overrides = choice_overrides or {}
    data = {"csrf_token": csrf_token(client)}
    for item in mapping:
        field_id = item["field_id"]
        if item["status"] == "skip":
            continue
        value = choice_overrides.get(item["label"], item.get("value") or "")
        if value:
            data[f"value_{field_id}"] = value
            data[f"confirm_{field_id}"] = "on"
        else:
            data[f"blank_{field_id}"] = "on"
    response = client.post("/review", data=data)
    assert response.status_code == 302
    return response


def test_full_workflow_with_digital_form(client):
    app = client.application
    token = analyse(
        client,
        "blank_scholarship_form.pdf",
        ["marksheet_10th.pdf", "income_certificate.pdf", "residence_certificate.pdf", "aadhaar_synthetic.pdf"],
    )
    storage = app.extensions["storage"]
    analysis = storage.load_json(token, "analysis.json")

    assert analysis["form"]["method"] == "digital"
    assert analysis["summary"]["total"] >= 20
    assert analysis["summary"]["conflicts"] == 1  # the two printed addresses differ
    pincode = next(item for item in analysis["mapping"] if item["canonical_key"] == "pincode")
    assert pincode["value"] == "411038"
    assert pincode["origin"] == "derived"
    assert pincode["status"] == "review"
    by_key = {
        item["canonical_key"]: item
        for item in analysis["mapping"]
        if item["canonical_key"]
    }
    assert by_key["mobile"]["value"] == "9876543210"
    assert by_key["email"]["value"] == "aarav.sharma@example.com"
    assert by_key["category"]["value"] == "General"
    assert by_key["declaration"]["value"] == "Yes"
    assert analysis["summary"]["missing"] == 0

    results = client.get("/results")
    assert results.status_code == 200
    assert "Aarav Sharma" in results.get_data(as_text=True)

    review = client.get("/review")
    assert review.status_code == 200
    review_html = review.get_data(as_text=True)
    assert "Aarav Sharma" in review_html
    assert "Signature of Applicant" in review_html

    # Nothing may be generated before every field is confirmed or marked blank.
    early = client.post("/generate", data={"csrf_token": csrf_token(client)})
    assert early.status_code == 302
    assert client.get("/preview").status_code == 302

    confirm_every_field(client, token, analysis["mapping"])

    generated = client.post("/generate", data={"csrf_token": csrf_token(client)})
    assert generated.status_code == 302
    preview = client.get("/preview")
    assert preview.status_code == 200

    meta = storage.load_meta(token)
    output = meta["output"]
    assert output["completed"] == "completed_form.pdf"
    assert output["method"] in ("coordinates", "mixed")
    assert len(output["placed"]) > 10
    declaration_id = by_key["declaration"]["field_id"]
    assert any(
        item.get("field_id") == declaration_id and item.get("value") == "Yes"
        for item in output["placed"]
    ), "The declaration check box was not ticked."

    completed = client.get("/download/form")
    assert completed.status_code == 200
    assert completed.data.startswith(b"%PDF-")
    with fitz.open(stream=completed.data, filetype="pdf") as doc:
        text = "".join(page.get_text() for page in doc)
    assert "Aarav Sharma" in text
    assert "120000" in text
    assert "Signature of Applicant" in text  # label preserved, area left blank

    finished = client.post("/finish", data={"csrf_token": csrf_token(client)})
    assert finished.status_code == 302
    assert not storage.exists(token)
    assert client.get("/done").status_code == 200


def test_fillable_pdf_uses_acroform_widgets(client):
    app = client.application
    token = analyse(
        client,
        "blank_scholarship_form_fillable.pdf",
        ["marksheet_10th.pdf", "income_certificate.pdf", "residence_certificate.pdf", "aadhaar_synthetic.pdf"],
    )
    storage = app.extensions["storage"]
    analysis = storage.load_json(token, "analysis.json")
    assert analysis["form"]["strategy"] == "acroform"
    assert len(analysis["mapping"]) == 8

    confirm_every_field(client, token, analysis["mapping"])
    assert client.post("/generate", data={"csrf_token": csrf_token(client)}).status_code == 302

    meta = storage.load_meta(token)
    assert meta["output"]["method"] == "fillable"
    assert meta["output"]["completed"] == "completed_form.pdf"

    data = client.get("/download/form").data
    with fitz.open(stream=data, filetype="pdf") as doc:
        values = {}
        for page in doc:
            for widget in page.widgets() or []:
                values[widget.field_name] = widget.field_value
    assert values["applicant_name"] == "Aarav Sharma"
    assert values["mobile"] == "9876543210"
    assert values["percentage"] == "87.4"


def test_category_override_is_applied_on_reanalysis(client):
    app = client.application
    token = csrf_token(client)
    upload_pdf(client, token, "/upload/form", "form_file", "blank_scholarship_form.pdf")

    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((50, 80), "Address: 11, Test Road, Nashik, Maharashtra - 422001")
    page.insert_text((50, 100), "Name: Meera Patil")
    plain_pdf = doc.tobytes()
    doc.close()

    response = client.post(
        "/upload/documents",
        data={"csrf_token": token, "documents": [(io.BytesIO(plain_pdf), "plain.pdf")]},
        content_type="multipart/form-data",
    )
    assert response.status_code == 302
    client.post("/analyse", data={"csrf_token": csrf_token(client)})
    session = client.get_cookie("fs_session").value
    wait_for_analysis(app, session)

    storage = app.extensions["storage"]
    analysis = storage.load_json(session, "analysis.json")
    assert analysis["documents"][0]["category"] == "unknown"
    doc_id = analysis["documents"][0]["id"]

    response = client.post(
        f"/documents/{doc_id}/category",
        data={"csrf_token": csrf_token(client), "category": "residence_certificate"},
    )
    assert response.status_code == 302
    wait_for_analysis(app, session)

    analysis = storage.load_json(session, "analysis.json")
    document = analysis["documents"][0]
    assert document["category"] == "residence_certificate"
    assert document["category_confidence"] == 1.0
    assert document["extracted"]["values"]["address"]["value"] == (
        "11, Test Road, Nashik, Maharashtra - 422001"
    )

    # Choosing "unknown" must also be honoured: the document is skipped.
    response = client.post(
        f"/documents/{doc_id}/category",
        data={"csrf_token": csrf_token(client), "category": "unknown"},
    )
    assert response.status_code == 302
    wait_for_analysis(app, session)
    document = storage.load_json(session, "analysis.json")["documents"][0]
    assert document["category"] == "unknown"
    assert document["extracted"]["values"] == {}


def test_review_requires_a_decision_for_every_field(client):
    app = client.application
    token = analyse(
        client,
        "blank_scholarship_form.pdf",
        ["marksheet_10th.pdf", "income_certificate.pdf", "residence_certificate.pdf"],
    )
    storage = app.extensions["storage"]
    analysis = storage.load_json(token, "analysis.json")

    # Confirm only one field; the rest stay undecided.
    item = next(entry for entry in analysis["mapping"] if entry["status"] != "skip" and entry["value"])
    data = {
        "csrf_token": csrf_token(client),
        f"value_{item['field_id']}": item["value"],
        f"confirm_{item['field_id']}": "on",
    }
    response = client.post("/review", data=data)
    assert response.status_code == 302
    decisions = storage.load_json(token, "review.json")
    assert list(decisions.keys()) == [item["field_id"]]

    response = client.post("/generate", data={"csrf_token": csrf_token(client)})
    assert response.status_code == 302
    assert client.get("/preview").status_code == 302
    meta = storage.load_meta(token)
    assert meta.get("output") is None
