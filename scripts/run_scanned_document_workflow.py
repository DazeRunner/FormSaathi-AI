"""End-to-end run with a scanned supporting document through the real routes.

The marksheet is rasterised to a JPEG at runtime to simulate a scan or photo,
while the blank form and the other supporting documents stay digital.

Run:
    python scripts/run_scanned_document_workflow.py
"""

from __future__ import annotations

import io

import fitz

from e2e_harness import (
    ROOT,
    analyse,
    confirm_suggestions,
    csrf_token,
    fetch,
    finish,
    generate,
    report_documents,
    report_form,
    report_mapping,
    save_page_png,
    start_client,
    upload_pdf,
)

FORM = "blank_scholarship_form.pdf"
SCANNED_DOCUMENT = "marksheet_10th_scanned.jpg"
DIGITAL_DOCUMENTS = [
    "income_certificate.pdf",
    "residence_certificate.pdf",
    "aadhaar_synthetic.pdf",
]
EXPECTED = ("Aarav Sharma", "Greenwood High School, Pune", "87.4", "120000", "Kothrud")


def scanned_marksheet_jpeg(dpi: int = 200) -> bytes:
    """Rasterise the marksheet to JPEG bytes, as a scan or photo would look."""
    path = ROOT / "sample_documents" / "marksheet_10th.pdf"
    with fitz.open(path) as doc:
        pix = doc[0].get_pixmap(matrix=fitz.Matrix(dpi / 72.0, dpi / 72.0), alpha=False)
        return pix.tobytes("jpeg", jpg_quality=70)


def upload_documents(client, token: str) -> None:
    files = []
    handles = []
    try:
        for filename in DIGITAL_DOCUMENTS:
            handle = open(ROOT / "sample_documents" / filename, "rb")
            handles.append(handle)
            files.append((handle, filename))
        files.append((io.BytesIO(scanned_marksheet_jpeg()), SCANNED_DOCUMENT))
        response = client.post(
            "/upload/documents",
            data={"csrf_token": token, "documents": files},
            content_type="multipart/form-data",
        )
    finally:
        for handle in handles:
            handle.close()
    print("upload documents:", response.status_code, response.headers.get("Location"))
    assert response.status_code == 302


def main() -> None:
    client, storage = start_client("formsaathi-scanned-doc-e2e-")
    token = csrf_token(client)
    response = upload_pdf(client, token, "/upload/form", "form_file", FORM)
    print("upload form:", response.status_code, response.headers.get("Location"))
    assert response.status_code == 302

    token = csrf_token(client)
    upload_documents(client, token)

    session, analysis = analyse(client, storage)
    form = analysis.get("form", {})
    assert form.get("method") == "digital", "The blank form should stay a digital PDF here."
    report_form(form)
    documents = analysis.get("documents", [])
    report_documents(documents)
    print("\nSUMMARY:", analysis.get("summary"))
    report_mapping(analysis.get("mapping", []))

    scanned = next((doc for doc in documents if doc.get("filename") == SCANNED_DOCUMENT), None)
    assert scanned is not None, "The scanned marksheet was not analysed."
    assert scanned.get("method") == "ocr", "The scanned marksheet was not read by OCR."
    assert scanned.get("category") == "marksheet", "The scanned marksheet was not classified."
    values = (scanned.get("extracted") or {}).get("values", {})
    assert values.get("applicant_name", {}).get("value") == "Aarav Sharma"
    assert values.get("percentage", {}).get("value") == "87.4"

    results = client.get("/results")
    review = client.get("/review")
    print("\n/results:", results.status_code, "| /review:", review.status_code)
    assert results.status_code == 200 and review.status_code == 200

    confirm_suggestions(client, storage, session, analysis)
    output = generate(client, storage, session)

    preview = client.get("/preview")
    preview_html = preview.get_data(as_text=True)
    print("/preview:", preview.status_code, "| has iframe:", "download/form" in preview_html)
    assert preview.status_code == 200 and "download/form" in preview_html

    with fitz.open(stream=fetch(client, "/download/form"), filetype="pdf") as doc:
        text = "".join(page.get_text() for page in doc)
        print("pages:", doc.page_count, "| text chars:", len(text))
        for needle in EXPECTED:
            print(f"  contains {needle!r}:", needle in text)
        save_page_png(doc[0], "scanned_document_completed.png")
    missing = [needle for needle in EXPECTED if needle not in text]
    assert not missing, f"Values missing from the generated PDF: {missing}"
    assert output.get("placed"), "No value was placed on the form."

    finish(client, storage, session)
    assert not storage.exists(session), "The session was not deleted after finish."


if __name__ == "__main__":
    main()
