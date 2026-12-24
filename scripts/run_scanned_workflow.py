"""End-to-end run of the scanned English sample through the real HTTP routes.

Run:
    python scripts/run_scanned_workflow.py
"""

from __future__ import annotations

import re

import fitz

from e2e_harness import (
    analyse,
    confirm_suggestions,
    fetch,
    finish,
    generate,
    report_documents,
    report_form,
    report_mapping,
    save_page_png,
    start_client,
    upload_inputs,
)

FORM = "blank_scholarship_form_scanned.pdf"
DOCUMENTS = [
    "marksheet_10th.pdf",
    "income_certificate.pdf",
    "residence_certificate.pdf",
    "aadhaar_synthetic.pdf",
]
# Values that come from the documents written by scripts/make_samples.py.
EXPECTED = ("Aarav Sharma", "15/08/2008", "120000", "INC/2025/10842", "Kothrud")
DERIVED_PIN = "411038"


def main() -> None:
    client, storage = start_client("formsaathi-scanned-e2e-")
    upload_inputs(client, FORM, DOCUMENTS)
    session, analysis = analyse(client, storage)
    form = analysis.get("form", {})
    assert form.get("method") == "ocr" and form.get("scanned") is True, (
        "The scanned form was not read by OCR."
    )

    report_form(form)
    report_documents(analysis.get("documents", []))
    print("\nSUMMARY:", analysis.get("summary"))
    report_mapping(analysis.get("mapping", []))

    pincode = next(
        (item for item in analysis.get("mapping", []) if item.get("canonical_key") == "pincode"),
        None,
    )
    assert pincode, "The PIN code field is missing."
    assert pincode.get("value") == DERIVED_PIN, (
        f"The derived PIN {DERIVED_PIN} is missing; got {pincode.get('value')!r}."
    )
    assert pincode.get("origin") == "derived", (
        f"The PIN code is not marked derived; origin is {pincode.get('origin')!r}."
    )
    assert pincode.get("status") == "review", (
        f"The derived PIN must need review; status is {pincode.get('status')!r}."
    )

    results = client.get("/results")
    review = client.get("/review")
    print("\n/results:", results.status_code, "| /review:", review.status_code)
    assert results.status_code == 200 and review.status_code == 200

    confirm_suggestions(client, storage, session, analysis)
    output = generate(client, storage, session)
    placed_pins = [
        item for item in output.get("placed", [])
        if item.get("field_id") == pincode["field_id"] and item.get("value") == DERIVED_PIN
    ]
    assert placed_pins, "The derived PIN code was not placed on the form."

    preview = client.get("/preview")
    preview_html = preview.get_data(as_text=True)
    print("/preview:", preview.status_code, "| has iframe:", "download/form" in preview_html)
    for warning in re.findall(r'alert alert-warning[^>]*>(.*?)</div>', preview_html, re.S)[:3]:
        print("  PREVIEW WARNING:", re.sub(r"<[^>]+>", " ", warning).strip()[:240])

    with fitz.open(stream=fetch(client, "/download/form"), filetype="pdf") as doc:
        text = "".join(page.get_text() for page in doc)
        print("pages:", doc.page_count, "| text chars:", len(text))
        for needle in EXPECTED:
            print(f"  contains {needle!r}:", needle in text)
        save_page_png(doc[0], "completed_scanned.png")
    missing = [needle for needle in EXPECTED if needle not in text]
    assert not missing, f"Values missing from the generated PDF: {missing}"
    assert output.get("placed"), "No value was placed on the form."

    if output.get("guide"):
        with fitz.open(stream=fetch(client, "/download/guide"), filetype="pdf") as doc:
            save_page_png(doc[0], "guide.png", zoom=1.4)

    finish(client, storage, session)
    assert not storage.exists(session), "The session was not deleted after finish."


if __name__ == "__main__":
    main()
