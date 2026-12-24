# FormSaathi AI

**An Intelligent Government Form Understanding and Automated Filling System Using OCR and Document Information Extraction**

A BTech Computer Science minor project built with **Python + Flask**, **PyMuPDF**, **Tesseract OCR**, **OpenCV**, **Pillow** and **ReportLab**.

FormSaathi AI reads a blank Indian government application form and the supporting documents it asks about, extracts only the information the form needs, maps it to the form's fields with confidence scores, flags missing or conflicting values, makes the user confirm every field, and then produces a completed PDF or a step-by-step completion guide. Everything happens in a temporary session that is deleted when the user finishes.

---

## What it does

1. **Upload a blank form** – PDF, JPG, JPEG or PNG. Fillable PDF fields are used when present.
2. **Upload supporting documents** – marksheets, income certificates, residence certificates, Aadhaar/identity documents, other printed certificates.
3. **Understand the form** – text and coordinates from digital PDFs, or OCR with bounding boxes for scans and photographs.
4. **Classify the documents** – rule-based scoring with English and Hindi keywords.
5. **Extract only what is required** – if the form does not ask for a field, it is never collected (including Aadhaar details).
6. **Map values to fields** – synonym matching, document-context rules, data-type validation and confidence scoring.
7. **Flag problems** – missing values, uncertain values, values that disagree between documents, masked Aadhaar numbers, year-only dates.
8. **Mandatory review** – every field must be confirmed or explicitly marked unavailable.
9. **Generate the output** – values are written into real PDF form fields, placed at detected coordinates, or listed in a completion guide when placement is unreliable.
10. **Delete everything** – “Finish and delete” removes the whole session; inactive sessions expire automatically.

There is **no chatbot**, no login, no database of personal data, and no external AI service.

---

## Demo scenario (synthetic data)

`sample_documents/` contains invented documents for a post-matric scholarship application:

| File | Purpose |
|---|---|
| `blank_scholarship_form.pdf` | Digital blank form (printed labels, no fillable fields) |
| `blank_scholarship_form_fillable.pdf` | Same form with real AcroForm fields |
| `blank_scholarship_form_scanned.pdf` | Image-only PDF for the OCR path |
| `marksheet_10th.pdf` | Marks, percentage, roll number, school, board |
| `income_certificate.pdf` | Annual income, certificate number, authority, category, mobile, email, declaration |
| `residence_certificate.pdf` | Address, district, state |
| `aadhaar_synthetic.pdf` | Name, DOB, gender, address, Aadhaar number |

The two documents intentionally print slightly different addresses, so the review screen demonstrates **conflict detection**. The form asks for a PIN code, but no document prints it as its own field; the app derives it from the address and keeps it in review. The declaration check box is ticked only because the income certificate prints a declaration that the information is true.

Regenerate the samples at any time:

```bash
python scripts/make_samples.py
```

---

## Requirements

* **Python 3.9+** (tested on Python 3.9)
* **Tesseract OCR 5.x** – optional for digital PDFs, required for scanned PDFs and photographs.
  * The development machine used for the verification below has **Tesseract 5.4.0** at `%LOCALAPPDATA%\Programs\Tesseract-OCR`, with `eng`, `hin` and `osd` data. The app finds that per-user path automatically.
  * Verify an installation with `tesseract --list-langs`; it must list `eng`, `hin` and `osd`.
  * English data (`eng.traineddata`) is normally included. Hindi data (`hin.traineddata`) is required for Hindi OCR.
  * **Windows:** install from the [UB Mannheim Tesseract build](https://github.com/UB-Mannheim/tesseract/wiki) and tick the Hindi language pack during installation. If you install elsewhere, set `TESSERACT_CMD`.
  * **Ubuntu/Debian:** `sudo apt install tesseract-ocr tesseract-ocr-hin`
  * If Tesseract is installed but not on `PATH`, set `TESSERACT_CMD` to the full executable path.
* All Python packages are listed in `requirements.txt`. No paid APIs or external AI services are used.

---

## Setup

### Windows (PowerShell / Git Bash)

```bash
python -m venv .venv
./.venv/Scripts/python.exe -m pip install -r requirements.txt
./.venv/Scripts/python.exe scripts/make_samples.py
./.venv/Scripts/python.exe app.py
```

Then open **http://127.0.0.1:5000**. If the `PORT` environment variable is set (some IDEs and hosts set it), the startup log prints the address actually used — check the console line `Running on http://127.0.0.1:<port>`.

### macOS / Linux

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python scripts/make_samples.py
python app.py
```

The server binds to `127.0.0.1` only. For a real deployment, put it behind HTTPS (set `FORMSAATHI_SECURE_COOKIES=1`) and a production WSGI server.

---

## Walkthrough

1. Open `/upload`.
2. Upload `sample_documents/blank_scholarship_form.pdf` as the blank form.
3. Add `marksheet_10th.pdf`, `income_certificate.pdf`, `residence_certificate.pdf` and `aadhaar_synthetic.pdf` as supporting documents.
4. Choose the interface and OCR languages, then click **Analyse form and documents**.
5. On **Analysis results**, check the detected document types and extracted values. You can correct a document type and re-analyse.
6. On **Review**, confirm each value against its source. Resolve the address conflict. The derived PIN code and the declaration tick also need your confirmation.
7. Click **Generate completed form**. Preview the PDF and download it, plus the completion guide if one was produced.
8. Click **Finish and delete my data** to remove the entire session.

The fillable sample demonstrates strategy A (real PDF form fields). Use the scanned sample only when Tesseract is installed.

---

## How the pipeline works

```
Upload → validation → temporary session
                     │
Blank form ──────────┼─► pdf_extractor / ocr_engine ─► form_field_detector
                     │                                   │
Supporting docs ─────┴─► image_processor / ocr_engine ─► document_classifier
                                                         │
                                                         ▼
                                              information_extractor
                                                         │
                                                         ▼
                            field_mapper + answer_validator + conflict_detector
                                                         │
                                                         ▼
                                              user review (mandatory)
                                                         │
                                                         ▼
                                  pdf_generator: fillable / coordinates / guide
```

### Form understanding

* Digital PDFs: PyMuPDF text lines with bounding boxes, page size, fillable widgets.
* Scans and photos: render at 300 DPI, OpenCV grayscale/denoise/deskew/adaptive threshold, Tesseract OCR with word and line boxes.
* Labels are detected from colons, underscore runs, checkbox tokens and known field synonyms. Signature and photograph areas are marked non-fillable.
* Section headings are ignored so they do not become fields.

### Document classification

`data/document_rules.json` gives each category weighted strong/weak/negative keywords in English and Hindi. A category is accepted only above its minimum score; otherwise the document is reported as unrecognised and is not used for extraction. The user can override the detected type and re-run analysis.

### Information extraction

`information_extractor.py` uses document-specific label maps plus regular expressions (dates, amounts, Aadhaar formats, subject rows). Rules:

* Only keys required by the blank form are extracted.
* Missing data stays missing.
* Masked Aadhaar numbers stay masked and are flagged.
* A percentage is marked **derived** when calculated from total and obtained marks.
* Every value keeps its source document, page, printed snippet and confidence.

### Field mapping

`field_mapper.py` matches each form field to a canonical field using bilingual synonyms (`data/field_rules.json`), excludes disqualifying words (`father`, `school`, …), applies document-context hints (“Income Certificate Number” only uses income certificates), validates the data type, and combines label-match and extraction confidence.

Statuses shown in the UI:

| Status | Meaning |
|---|---|
| Review | Normal mapped value, awaiting confirmation |
| Uncertain | Low confidence, invalid type, masked or partial value |
| Conflict | Two documents disagree; the user must choose |
| Missing | No document supplied this value |
| Left blank | Signature/photograph area, never filled |
| Confirmed / Will stay blank | User decision |

Conflicting values are **never** chosen automatically.

### Output strategies

* **A – Fillable PDF:** values are written into the PDF's own widgets.
* **B – Coordinates:** values are placed at the detected label coordinates. Font size shrinks to fit; text that still does not fit is not truncated or overlapped – it moves to the completion guide.
* **C – Completion guide:** a ReportLab table lists every field, value, source document and where to write it, for unreliable placements or handwritten completion.

Hindi values are rendered with the bundled **Noto Sans Devanagari** font; PyMuPDF's HTML writer shapes Devanagari correctly, and ReportLab paragraphs switch fonts per Devanagari run. Signature and photograph areas are always left blank. The generated form is never presented as an officially accepted document.

### OCR confidence and Hindi safeguards

OCR output is never treated as equivalent to a digital text layer.

* Mean OCR confidence is compared with a **per-language threshold**: 55% for English and 82% for Hindi (`FORMSAATHI_OCR_WARNING_THRESHOLD` and `FORMSAATHI_OCR_HINDI_WARNING_THRESHOLD`).
* Every value read by Hindi OCR is marked **uncertain** and capped at 55% confidence, even when the page mean is high. Digit-bearing values also get a digit-specific note.
* English and other OCR values below their threshold receive the same treatment.
* Mapped fields inherit the flag, so review shows **Uncertain** with the OCR note instead of a confident value. The document panel shows the OCR language and mean confidence.
* A page or document warning is added when confidence is below the threshold, and a Hindi-specific warning is always added for a Hindi-scanned form.

Flagging does not repair a corrupted label: if OCR mangles a Hindi label beyond recognition, the value may be missing rather than wrong, and the user must enter it.

---

## Privacy model

* No registration or login.
* The browser receives only a random, opaque session token (`fs_session`, HttpOnly, SameSite=Lax; Secure when `FORMSAATHI_SECURE_COOKIES=1`).
* Files live in `temporary_storage/<random-token>/`; access is resolved by document ID and checked against the session directory.
* No personal data is written to SQLite or any database, and no document text or extracted value is logged.
* Nothing personal is stored in `localStorage` or `sessionStorage`.
* Uploads are validated by file signature (PDF/JPEG/PNG magic bytes), page count and size — not only by extension.
* Password-protected PDFs are rejected.
* Path traversal is blocked; uploaded filenames are sanitised.
* Anti-CSRF tokens protect every state-changing form.
* Sessions expire after **30 minutes** of inactivity; sessions that are never finished are also removed after **30 minutes** even while active. A background thread sweeps every 5 minutes.
* **Finish and delete** removes the uploaded form, supporting documents, previews, extracted values, review decisions and generated PDFs.
* No external AI or paid APIs receive the documents; OCR and extraction run locally.

**Honest limits:** deletion is best-effort, not forensic erasure. A PDF you have downloaded is outside the application's control. The demo should use synthetic documents.

---

## Configuration

Environment variables (all optional):

| Variable | Default | Meaning |
|---|---|---|
| `FORMSAATHI_SECRET_KEY` | random per process | Flask signing key for the anti-CSRF token |
| `FORMSAATHI_TEMP_DIR` | `temporary_storage/` | Where session folders are created |
| `FORMSAATHI_SESSION_TTL_MINUTES` | `30` | Idle session lifetime |
| `FORMSAATHI_UNFINISHED_SESSION_TTL_MINUTES` | `30` | Maximum lifetime of a session that never finishes (even while active) |
| `FORMSAATHI_CLEANUP_INTERVAL` | `300` | Cleanup thread interval (seconds) |
| `FORMSAATHI_MAX_FILE_BYTES` | `15728640` (15 MB) | Per-file upload limit |
| `FORMSAATHI_MAX_REQUEST_BYTES` | `31457280` (30 MB) | Whole-request limit |
| `FORMSAATHI_MAX_DOCUMENTS` | `6` | Supporting documents per session |
| `FORMSAATHI_MAX_PDF_PAGES` | `20` | Pages per PDF |
| `FORMSAATHI_MAX_OCR_PAGES` | `6` | Form pages sent to OCR |
| `FORMSAATHI_OCR_DPI` | `300` | Rasterisation DPI for OCR |
| `FORMSAATHI_OCR_WARNING_THRESHOLD` | `55` | Mean OCR confidence below which English/other OCR values are flagged |
| `FORMSAATHI_OCR_HINDI_WARNING_THRESHOLD` | `82` | Stricter Hindi OCR threshold; Hindi values are always flagged |
| `TESSERACT_CMD` | auto-detect | Full path to `tesseract` |
| `FORMSAATHI_SECURE_COOKIES` | `0` | Set to `1` behind HTTPS |
| `FORMSAATHI_DEBUG` | `0` | Flask debug mode (local development only) |

---

## Project structure

```
FormSaathi-AI/
├── app.py                      # application factory, CSRF, expiry, security headers
├── config.py                   # limits, paths, OCR settings
├── requirements.txt
├── README.md
├── routes/
│   ├── upload.py               # home, language, uploads, settings, status API
│   ├── form_analysis.py        # analysis thread + processing page
│   ├── document_analysis.py    # source/preview files, category correction
│   ├── mapping.py              # results page
│   ├── review.py               # mandatory confirmation table
│   └── generate.py             # generation, preview, download, finish/delete
├── services/
│   ├── pdf_extractor.py        # PyMuPDF text, coordinates, widgets, previews
│   ├── ocr_engine.py           # Tesseract wrapper + language handling
│   ├── image_processor.py      # OpenCV preprocessing with Pillow fallback
│   ├── form_field_detector.py  # label/field detection
│   ├── document_classifier.py  # rule-based document typing
│   ├── information_extractor.py# document-specific extraction
│   ├── label_matcher.py        # bilingual synonym matching
│   ├── field_mapper.py         # mapping, confidence, context
│   ├── conflict_detector.py    # document disagreement detection
│   ├── answer_validator.py     # type-aware validation
│   ├── pdf_generator.py        # fillable, coordinate, guide generation
│   ├── pipeline.py             # end-to-end analysis orchestration
│   ├── temp_storage.py         # session-scoped temporary storage
│   ├── cleanup_service.py      # abandoned-session sweeper
│   ├── web_session.py          # request-scoped session helpers
│   ├── rules.py                # cached JSON rule loaders
│   └── i18n.py                 # English/Hindi translation
├── data/
│   ├── field_rules.json        # canonical fields, synonyms, exclusions
│   ├── document_rules.json     # classification + extraction labels
│   └── translations.json       # full interface translations
├── templates/                  # base, index, upload, processing, results,
│                               # review, preview, complete, error
├── static/
│   ├── css/style.css
│   ├── js/                     # main, processing, review
│   ├── vendor/                 # Bootstrap 5.3.3 (self-hosted)
│   ├── fonts/                  # Noto Sans Devanagari (SIL OFL)
│   └── images/logo.svg
├── sample_documents/           # synthetic demo PDFs
├── scripts/
│   ├── make_samples.py
│   ├── smoke_test.py           # pipeline diagnostic without Flask
│   ├── run_scanned_workflow.py # scanned-form end-to-end diagnostic
│   └── hindi_ocr_check.py      # Hindi OCR confidence and flagging diagnostic
├── temporary_storage/          # runtime only, git-ignored
└── tests/                      # 73 pytest tests
```

---

## Testing

```bash
python -m pytest -q
```

73 tests cover:

* upload validation (magic bytes, extension mismatch, size, unsafe names, traversal),
* session expiry and deletion,
* document classification on all sample documents,
* marksheet/income/residence/Aadhaar extraction, including derived percentage, masked Aadhaar, mobile/email (also without labels), category and declaration,
* date/number/phone/PIN/email/Aadhaar validation,
* conflict detection, mapping statuses, and PIN code derivation from the address,
* per-language OCR thresholds, Hindi uncertainty and digit flags, Devanagari-to-plain digit conversion, and mapping of flagged OCR values,
* bilingual label matching and document-context mapping,
* form field detection rules (colon labels, visarga accents, checkboxes, underscores, headings) and checkbox tick placement,
* the complete HTTP workflow on a digital form and on a fillable form,
* user category correction being applied on re-analysis,
* mandatory review enforcement,
* English/Hindi translation coverage and the Hindi interface.

`python scripts/smoke_test.py` prints field detection, classification, extraction and mapping results against the samples without starting Flask.

`python scripts/run_scanned_workflow.py` runs the scanned form and all four supporting documents through the real HTTP routes: upload, background analysis, results, review, generation, preview, PDF download and session deletion. It prints timings, OCR confidence, detected fields, mapping statuses, placement counts and downloads.

**OCR verification (development machine, Tesseract 5.4.0):** the scanned sample completes the full workflow in about 9 seconds. OCR reached 94% mean confidence, detected all 25 form lines, mapped 23 values, reported no missing fields and 1 address conflict, skipped the signature and photograph, placed all 23 values (including the derived PIN code and the declaration tick) on the original scan without overlap, and deleted the session at Finish. No completion guide was needed because every field was placed.

Hindi reruns: the original Hindi sample scored 74.4% mean confidence, below the 82% Hindi threshold, and its extracted applicant name was marked uncertain at 55% with a Hindi-specific note. A clean Aadhaar-number sample read through English+Hindi OCR scored 95.3%, yet the digit value was still marked uncertain, capped at 55% and annotated digit by digit. Pure Hindi OCR misread digits and a label (`वार्षिक आय` became `वारषकि आय`), so Hindi values can also be missed entirely; flagging is a safety net, not a correction.

---

## Known limitations

* **Printed text only.** Handwriting, stamps and heavily skewed photos are not recognised reliably.
* **Hindi OCR needs `hin.traineddata`.** Without it, Hindi scans fall back to English recognition and produce poor text. Even with it, printed Hindi was measurably less accurate than English in testing. Every Hindi OCR value is now flagged uncertain and Hindi results use the stricter 82% threshold, but OCR can still misread digits or mangle a label so badly that the value is missed; the user must check the source.
* **Rule-based extraction** covers the documented categories and common layouts. Unusual certificates are classified as `unknown` and skipped rather than guessed.
* **Coordinate placement depends on printed labels.** Complex multi-column tables, split cells and checkbox groups may be left for the completion guide.
* **Conflicts require a human decision.** The application deliberately does not pick one automatically.
* **Masked Aadhaar numbers are never reconstructed.** The user must enter them.
* **Hindi PDF rendering** was verified visually with the bundled Noto Sans Devanagari font. Always check the generated PDF before use.
* **Deletion is best-effort**, not forensic. Downloaded copies remain on the user's device.
* **Not an official submission channel.** The application never claims government acceptance.

---

## Troubleshooting

| Problem | Fix |
|---|---|
| “Tesseract OCR is not installed” on the upload page | Install Tesseract, add it to `PATH`, or set `TESSERACT_CMD`. Digital PDFs still work without it. |
| Hindi OCR produces garbage | Install `hin.traineddata` and select Hindi (or English + Hindi). |
| Upload rejected as unsupported | The file content must match its extension and be a real PDF/JPEG/PNG. |
| PDF preview area is blank | Some browsers block embedded PDFs; use the download button instead. |
| “Your temporary session expired” | Sessions last 30 idle minutes; start again. |
| Hindi text appears as boxes in a terminal | Set `PYTHONIOENCODING=utf-8` for console output; PDF output is unaffected. |

---

## Academic notes

Suggested evaluation, matching the project brief:

* **PDF text extraction accuracy** – compare extracted lines with known digital forms.
* **OCR accuracy** – character/word accuracy for printed English and Hindi scans.
* **Classification accuracy** – per-category confusion on a labelled sample set.
* **Field detection** – labels/fields correctly identified, including false positives.
* **Extraction and mapping accuracy** – correct value and correct source document.
* **Conflict detection** – conflicts found vs. conflicts missed.
* **Placement accuracy** – values inside the intended field, no overlaps.
* **Deletion reliability** – session folder gone after Finish, after TTL, and after cleanup.

The sample documents and tests provide a reproducible starting point; replace them with additional synthetic scans/photos to widen coverage.

---

## Third-party assets

* **Bootstrap 5.3.3** – MIT licence, self-hosted under `static/vendor/`.
* **Noto Sans Devanagari** – SIL Open Font License 1.1, from the Google Noto fonts project.
* All sample documents are synthetic and were generated by `scripts/make_samples.py`. No real person's data is included.
