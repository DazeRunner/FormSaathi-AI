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


def main() -> None:
    client, storage = start_client("formsaathi-scanned-e2e-")
    upload_inputs(client, FORM, DOCUMENTS)
    session, analysis = analyse(client, storage)

    report_form(analysis.get("form", {}))
    report_documents(analysis.get("documents", []))
    print("\nSUMMARY:", analysis.get("summary"))
    report_mapping(analysis.get("mapping", []))

    results = client.get("/results")
    review = client.get("/review")
    print("\n/results:", results.status_code, "| /review:", review.status_code)

    confirm_suggestions(client, storage, session, analysis)
    output = generate(client, storage, session)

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

    if output.get("guide"):
        with fitz.open(stream=fetch(client, "/download/guide"), filetype="pdf") as doc:
            save_page_png(doc[0], "guide.png", zoom=1.4)

    finish(client, storage, session)


if __name__ == "__main__":
    main()
