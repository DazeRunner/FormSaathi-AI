"""Shared plumbing for the end-to-end workflow scripts.

``run_scanned_workflow.py`` and ``run_hindi_scanned_workflow.py`` drive the real
Flask routes with a test client. Everything both runs do identically - upload,
analyse, review, generate, download, delete - lives here, so each script only
adds the checks that are specific to its sample.
"""

from __future__ import annotations

import sys
import tempfile
import time
from pathlib import Path

import fitz

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import create_app  # noqa: E402
from tests.conftest import (  # noqa: E402
    TestingConfig,
    csrf_token,
    upload_many,
    upload_pdf,
)

ANALYSIS_TIMEOUT_SECONDS = 240
RENDERS = ROOT / "temporary_storage" / "_inspect"


def start_client(prefix: str) -> tuple:
    """Return ``(client, storage)`` with session data in a throw-away folder."""
    work = Path(tempfile.mkdtemp(prefix=prefix))

    class E2EConfig(TestingConfig):
        TEMP_ROOT = str(work / "sessions")

    app = create_app(E2EConfig)
    return app.test_client(), app.extensions["storage"]


def upload_inputs(client, form_filename: str, document_filenames: list[str]) -> None:
    """Upload the blank form and the supporting documents."""
    token = csrf_token(client)
    response = upload_pdf(client, token, "/upload/form", "form_file", form_filename)
    print("upload form:", response.status_code, response.headers.get("Location"))

    token = csrf_token(client)
    response = upload_many(client, token, "/upload/documents", "documents", document_filenames)
    print("upload documents:", response.status_code, response.headers.get("Location"))


def analyse(client, storage) -> tuple:
    """Run /analyse, wait for the background worker, return session and analysis."""
    started = time.time()
    response = client.post("/analyse", data={"csrf_token": csrf_token(client)})
    print("analyse:", response.status_code, response.headers.get("Location"))
    session = client.get_cookie("fs_session").value

    deadline = time.time() + ANALYSIS_TIMEOUT_SECONDS
    meta = storage.load_meta(session)
    while (meta.get("progress") or {}).get("running") and time.time() < deadline:
        time.sleep(0.5)
        meta = storage.load_meta(session)
    print("analysis seconds:", round(time.time() - started, 2))
    print("status:", meta.get("status"), "| progress:", meta.get("progress"))
    if (meta.get("progress") or {}).get("running"):
        raise TimeoutError(f"analysis still running after {ANALYSIS_TIMEOUT_SECONDS} s")

    analysis = storage.load_json(session, "analysis.json")
    if not analysis:
        raise RuntimeError("analysis.json was not written; see the status above.")
    return session, analysis


def report_form(form: dict) -> None:
    print("\nFORM method:", form.get("method"), "| strategy:", form.get("strategy"))
    print(
        "scanned:", form.get("scanned"),
        "| OCR language:", form.get("ocr_language"),
        "| OCR confidence:", form.get("ocr_confidence"),
        "| fields:", len(form.get("fields", [])),
    )
    for warning in form.get("warnings", []):
        print("FORM WARNING:", warning)
    print("DETECTED FIELDS:")
    for field in form.get("fields", []):
        print(
            f"  {field['id']:>3} {field['label'][:44]:<44} -> {str(field['canonical_key']):<22}"
            f" conf={field['confidence']:.2f} match={field['match_score']:.2f}"
            f" fill={field['fill_rect']}"
        )


def report_documents(documents: list[dict]) -> None:
    print("\nDOCUMENTS:")
    for document in documents:
        print(
            f"  {document['filename']:<32} {document['method']:<8} {document['category']:<24}"
            f" values={len(document['extracted']['values'])}"
            f" ocr={document.get('ocr_language')}/{document.get('ocr_confidence')}"
            f" warnings={document['warnings']}"
        )


def report_mapping(mapping: list[dict], label_key: str = "doc_label_en") -> None:
    print("\nMAPPING:")
    for item in mapping:
        source = item.get("source") or {}
        print(
            f"  {item['field_id']:>3} {item['label'][:40]:<40} {str(item['value'])[:28]:<28}"
            f" {item['status']:<9} conf={item['confidence']:.2f}"
            f" src={source.get(label_key, '-')} key={item.get('canonical_key')}"
        )
        if item["status"] == "conflict":
            for alternative in item.get("alternatives", []):
                print(f"      candidate: {alternative['value']!r} from {alternative['doc_filename']}")


def confirm_suggestions(client, storage, session: str, analysis: dict) -> None:
    """Accept every suggested value and blank the rows that have none."""
    data = {"csrf_token": csrf_token(client)}
    for item in analysis.get("mapping", []):
        if item.get("status") == "skip":
            continue
        field_id = item["field_id"]
        if item.get("value"):
            data[f"value_{field_id}"] = item["value"]
            data[f"confirm_{field_id}"] = "on"
        else:
            data[f"blank_{field_id}"] = "on"

    response = client.post("/review", data=data)
    print("/review POST:", response.status_code)
    decisions = storage.load_json(session, "review.json", {})
    print("decisions:", len(decisions), "| status:", storage.load_meta(session).get("status"))


def generate(client, storage, session: str) -> dict:
    """Run /generate and report what was produced."""
    response = client.post("/generate", data={"csrf_token": csrf_token(client)})
    print("/generate:", response.status_code, response.headers.get("Location"))
    output = storage.load_meta(session).get("output") or {}
    print("output method:", output.get("method"))
    print("completed:", output.get("completed"), "| guide:", output.get("guide"))
    print("placed:", len(output.get("placed", [])), "| unplaced:", len(output.get("unplaced", [])))
    for item in output.get("unplaced", []):
        print("  UNPLACED:", item.get("label"), "-", item.get("reason"))
    return output


def fetch(client, url: str) -> bytes:
    """GET a generated PDF and report its status and size."""
    response = client.get(url)
    print(f"{url}:", response.status_code, "bytes:", len(response.data))
    return response.data


def save_page_png(page, filename: str, zoom: float = 1.6) -> None:
    """Save one page as a PNG for visual inspection."""
    path = RENDERS / filename
    path.parent.mkdir(parents=True, exist_ok=True)
    page.get_pixmap(matrix=fitz.Matrix(zoom, zoom)).save(str(path))
    print("rendered:", path)


def finish(client, storage, session: str) -> None:
    """Delete the session exactly as the user's finish button does."""
    response = client.post("/finish", data={"csrf_token": csrf_token(client)})
    print("/finish:", response.status_code, "| session exists after:", storage.exists(session))
