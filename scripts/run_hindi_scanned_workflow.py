"""Run the scanned Hindi scholarship form through the real HTTP workflow.

The run uses the Hindi interface and Hindi OCR, then inspects the generated
completed form and completion guide. Every step goes through Flask's own routes;
the session is deleted at the end exactly as "Finish and delete" would.

Run:
    python scripts/run_hindi_scanned_workflow.py
"""

from __future__ import annotations

import re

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
    upload_inputs,
)
from config import Config  # noqa: E402 - ROOT is on sys.path via e2e_harness
from services import image_processor, ocr_engine, pdf_extractor  # noqa: E402

FORM = "blank_scholarship_form_hindi_scanned.pdf"
DOCUMENTS = [
    "marksheet_10th.pdf",
    "income_certificate.pdf",
    "residence_certificate.pdf",
    "aadhaar_synthetic.pdf",
]
# Values that come from the English documents written by scripts/make_samples.py.
EXPECTED = ("Aarav Sharma", "15/08/2008", "120000", "INC/2025/10842", "Kothrud", "87.4")
DEVANAGARI = re.compile(r"[\u0900-\u097F]")


def ocr_preview() -> None:
    """Print what the pipeline's OCR sees, including per-line confidence."""
    image = pdf_extractor.render_page(ROOT / "sample_documents" / FORM, 0, dpi=Config.OCR_DPI)
    processed, notes = image_processor.preprocess_for_ocr(image)
    result = ocr_engine.ocr_image(processed, "hi", scale=Config.OCR_DPI / 72.0)
    print("=== OCR PREVIEW ===")
    print("preprocess:", notes)
    print("language:", result["language"], "| mean confidence:", result["mean_confidence"])
    print("threshold:", ocr_engine.confidence_threshold(result["language"]))
    print("raw text:")
    print(result["text"])
    print("lines:", len(result["lines"]))
    for line in result["lines"]:
        print(f"  {line['confidence']:>5.1f}  {line['text']}")


def main() -> None:
    ocr_preview()
    client, storage = start_client("formsaathi-hindi-e2e-")

    settings = client.post(
        "/settings",
        data={
            "csrf_token": csrf_token(client),
            "lang": "hi",
            "ocr_language": "hi",
            "next": "/upload",
        },
    )
    print("\n=== WORKFLOW ===")
    print("settings:", settings.status_code, settings.headers.get("Location"))

    upload_inputs(client, FORM, DOCUMENTS)
    session, analysis = analyse(client, storage)

    report_form(analysis.get("form", {}))
    report_documents(analysis.get("documents", []))
    print("\nSUMMARY:", analysis.get("summary"))
    report_mapping(analysis.get("mapping", []), label_key="doc_label_hi")

    results = client.get("/results")
    review = client.get("/review")
    print("\n/results:", results.status_code, "| /review:", review.status_code)

    confirm_suggestions(client, storage, session, analysis)
    output = generate(client, storage, session)

    preview = client.get("/preview")
    preview_html = preview.get_data(as_text=True)
    print("/preview:", preview.status_code, "| has iframe:", "download/form" in preview_html)
    for warning in re.findall(r'alert alert-warning[^>]*>(.*?)</div>', preview_html, re.S)[:5]:
        print("  PREVIEW WARNING:", re.sub(r"<[^>]+>", " ", warning).strip()[:240])

    with fitz.open(stream=fetch(client, "/download/form"), filetype="pdf") as doc:
        text = "".join(page.get_text() for page in doc)
        print("pages:", doc.page_count, "| inserted text chars:", len(text))
        for needle in EXPECTED:
            print(f"  contains {needle!r}:", needle in text)
        save_page_png(doc[0], "hindi_completed_form.png", zoom=1.8)

    if output.get("guide"):
        with fitz.open(stream=fetch(client, "/download/guide"), filetype="pdf") as doc:
            guide_text = "".join(page.get_text() for page in doc)
            print("guide pages:", doc.page_count, "| text chars:", len(guide_text))
            print("guide contains Hindi heading:", "मार्गदर्शन" in guide_text)
            print("guide contains Devanagari sample:", bool(DEVANAGARI.search(guide_text)))
            save_page_png(doc[0], "hindi_completion_guide.png", zoom=1.6)

    finish(client, storage, session)


if __name__ == "__main__":
    main()
