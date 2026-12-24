"""Generate a synthetic scanned Hindi scholarship form.

Writes two files in ``sample_documents``:

* ``blank_scholarship_form_hindi.pdf`` - digital source. Devanagari is laid out
  by PyMuPDF's HTML engine so conjuncts and matras are shaped correctly. Its
  text layer is not a reliable Unicode extraction target, so treat it as print
  artwork, not as a searchable PDF.
* ``blank_scholarship_form_hindi_scanned.pdf`` - the same page rasterised at
  300 DPI into an image-only A4 PDF. This is the OCR test input, exactly like a
  flatbed scan of the printed form.

All text is invented. Run:
    python scripts/make_hindi_form.py
"""

from __future__ import annotations

from pathlib import Path

import fitz

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "sample_documents"
FONT = ROOT / "static" / "fonts" / "NotoSansDevanagari-Regular.ttf"
SOURCE = OUT / "blank_scholarship_form_hindi.pdf"
SCANNED = OUT / "blank_scholarship_form_hindi_scanned.pdf"

A4_WIDTH, A4_HEIGHT = 595.28, 841.89
SCAN_DPI = 300

# Row text after its number. Numbers are generated from list order, so adding or
# moving a field can never leave the form numbered out of sequence.
APPLICANT_FIELDS = [
    "आवेदक का नाम:",
    "पिता का नाम:",
    "माता का नाम:",
    "जन्म तिथि (दिनांक/माह/वर्ष):",
    "लिंग:",
    "वर्ग:",
    "आधार संख्या:",
    "मोबाइल नंबर:",
    "ईमेल पता:",
    "स्थायी पता:",
    "जिला:",
    "राज्य:",
    "पिन कोड:",
]

EDUCATION_FIELDS = [
    "विद्यालय / संस्थान का नाम:",
    "बोर्ड / विश्वविद्यालय:",
    "अनुक्रमांक:",
    "परीक्षा का नाम:",
    "कुल अंक:",
    "प्राप्तांक:",
    "प्रतिशत:",
]

INCOME_AND_DECLARATION_FIELDS = [
    "वार्षिक पारिवारिक आय (रु.):",
    "प्रमाण पत्र संख्या:",
    "घोषणा: मैं घोषित करता/करती हूँ कि ऊपर दी गई जानकारी सत्य है। [ ]",
    "आवेदक के हस्ताक्षर",
    "हाल का फोटोग्राफ (पासपोर्ट आकार का फोटो लगाएँ)",
]

CSS = """
@font-face { font-family: FormSaathiDeva; src: url(NotoSansDevanagari-Regular.ttf); }
* { font-family: FormSaathiDeva; color: #111111; }
.page { font-size: 9.6pt; line-height: 1.3; }
.title { font-size: 16pt; text-align: center; margin: 0 0 3pt 0; }
.subtitle { font-size: 9.4pt; text-align: center; margin: 0 0 6pt 0; }
.rule { border-top: 1.1pt solid #222222; margin: 0 0 8pt 0; }
.section { font-size: 10.2pt; margin: 9pt 0 3pt 0; }
table.fields { width: 100%; border-collapse: collapse; }
table.fields td { border-bottom: 0.55pt solid #555555; padding: 2.6pt 3pt 2.4pt 3pt; vertical-align: bottom; }
td.l { width: 47%; }
td.v { width: 53%; }
.footer { font-size: 7.4pt; color: #333333; margin-top: 10pt; }
"""


def _table(rows: list[str], start: int) -> str:
    """Numbered form rows, each with the empty right-hand cell to fill in."""
    cells = "".join(
        f'<tr><td class="l">{number}. {text}</td><td class="v"></td></tr>'
        for number, text in enumerate(rows, start=start)
    )
    return f'<table class="fields">{cells}</table>'


def _html() -> str:
    applicant = _table(APPLICANT_FIELDS, 1)
    education = _table(EDUCATION_FIELDS, 1 + len(APPLICANT_FIELDS))
    income = _table(
        INCOME_AND_DECLARATION_FIELDS,
        1 + len(APPLICANT_FIELDS) + len(EDUCATION_FIELDS),
    )
    return f"""
    <div class="page">
      <div class="title">भारत सरकार</div>
      <div class="subtitle">पोस्ट-मैट्रिक छात्रवृत्ति आवेदन पत्र &nbsp;|&nbsp; शैक्षणिक वर्ष 2025-26</div>
      <div class="rule"></div>

      <div class="section">खंड क - आवेदक का विवरण</div>
      {applicant}

      <div class="section">खंड ख - शैक्षणिक विवरण</div>
      {education}

      <div class="section">खंड ग - आय और घोषणा</div>
      {income}

      <div class="footer">
        यह FormSaathi AI प्रदर्शन के लिए बनाया गया काल्पनिक नमूना है। यह कोई वास्तविक सरकारी फॉर्म नहीं है।
      </div>
    </div>
    """


def build_source() -> None:
    """Render the digital form; fail loudly if the content does not fit."""
    OUT.mkdir(parents=True, exist_ok=True)
    with fitz.open() as doc:
        page = doc.new_page(width=A4_WIDTH, height=A4_HEIGHT)
        spare, _ = page.insert_htmlbox(
            fitz.Rect(38, 34, A4_WIDTH - 38, A4_HEIGHT - 34),
            _html(),
            css=CSS,
            archive=fitz.Archive(str(FONT.parent)),
            scale_low=1.0,
        )
        if spare is not None and spare < 0:
            raise RuntimeError(f"Hindi form content overflowed by {-spare:.1f} points")
        doc.save(str(SOURCE), garbage=3, deflate=True)
    print(f"Digital Hindi form: {SOURCE}")


def build_scan(dpi: int = SCAN_DPI) -> None:
    """Rasterise the form into an image-only PDF, as a flatbed scan would."""
    with fitz.open(SOURCE) as doc:
        pix = doc[0].get_pixmap(matrix=fitz.Matrix(dpi / 72.0, dpi / 72.0), alpha=False)
        jpeg = pix.tobytes("jpeg", jpg_quality=68)

    with fitz.open() as scan:
        page = scan.new_page(width=A4_WIDTH, height=A4_HEIGHT)
        page.insert_image(page.rect, stream=jpeg)
        scan.save(str(SCANNED), garbage=3, deflate=True)
    print(f"Scanned Hindi form: {SCANNED} ({dpi} DPI, image-only)")


def main() -> None:
    build_source()
    build_scan()


if __name__ == "__main__":
    main()
