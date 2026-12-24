"""Generate synthetic sample documents for FormSaathi AI.

All names, numbers and certificates are invented. These files are used for the
demonstration and the automated tests, and contain no real personal data.

Run:
    python scripts/make_samples.py
"""

from __future__ import annotations

from pathlib import Path

import fitz
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "sample_documents"
W, H = A4

STUDENT = "Aarav Sharma"
FATHER = "Rajesh Sharma"
MOTHER = "Sunita Sharma"
DOB = "15/08/2008"
ADDRESS = "42, Shanti Nagar, Kothrud, Pune, Maharashtra - 411038"
ADDRESS_SHORT = "42, Shanti Nagar, Kothrud, Pune - 411038"
AADHAAR = "1234 5678 9012"
INCOME = "1,20,000"


def _header(c: canvas.Canvas, title: str, subtitle: str) -> float:
    c.setFont("Helvetica-Bold", 15)
    c.drawCentredString(W / 2, H - 56, title)
    c.setFont("Helvetica", 10.5)
    c.drawCentredString(W / 2, H - 74, subtitle)
    c.setLineWidth(0.8)
    c.line(45, H - 86, W - 45, H - 86)
    return H - 112


def _section(c: canvas.Canvas, y: float, text: str) -> float:
    c.setFont("Helvetica-Bold", 10.5)
    c.drawString(45, y, text)
    return y - 23


def _label(c: canvas.Canvas, y: float, text: str) -> None:
    c.setFont("Helvetica", 10)
    c.drawString(50, y, text)


def blank_form() -> None:
    path = OUT / "blank_scholarship_form.pdf"
    c = canvas.Canvas(str(path), pagesize=A4)
    y = _header(
        c,
        "GOVERNMENT OF INDIA",
        "POST-MATRIC SCHOLARSHIP APPLICATION FORM  |  Academic Year 2025-26",
    )

    y = _section(c, y, "Section A - Applicant details")
    for label in (
        "1. Applicant Name",
        "2. Father's Name",
        "3. Mother's Name",
        "4. Date of Birth (DD/MM/YYYY)",
        "5. Gender",
        "6. Category",
        "7. Aadhaar Number",
        "8. Mobile Number",
        "9. Email Address",
        "10. Permanent Address",
        "11. District",
        "12. State",
        "13. PIN Code",
    ):
        _label(c, y, label + ":")
        y -= 23

    y = _section(c, y - 2, "Section B - Educational details")
    for label in (
        "14. Name of School/Institution",
        "15. Board/University",
        "16. Roll Number",
        "17. Examination Passed",
        "18. Total Marks",
        "19. Marks Obtained",
        "20. Percentage",
    ):
        _label(c, y, label + ":")
        y -= 23

    y = _section(c, y - 2, "Section C - Income and declaration")
    for label in (
        "21. Annual Family Income (Rs.)",
        "22. Income Certificate Number",
    ):
        _label(c, y, label + ":")
        y -= 23

    _label(c, y, "23. Declaration: I declare that the information given above is true. [ ]")
    y -= 23
    _label(c, y, "24. Signature of Applicant")
    y -= 26
    c.setFont("Helvetica-Oblique", 9)
    c.drawString(50, y, "25. Recent Photograph (affix a passport-size photograph)")
    y -= 30

    c.setFont("Helvetica-Oblique", 8)
    c.drawString(45, 60, "Synthetic sample form generated for the FormSaathi AI demonstration. Not a real government form.")
    c.showPage()
    c.save()


def fillable_form() -> None:
    path = OUT / "blank_scholarship_form_fillable.pdf"
    c = canvas.Canvas(str(path), pagesize=A4)
    y = _header(c, "GOVERNMENT OF INDIA", "SCHOLARSHIP APPLICATION - FILLABLE SAMPLE")
    fields = [
        ("1. Applicant Name", "applicant_name"),
        ("2. Father's Name", "father_name"),
        ("3. Date of Birth (DD/MM/YYYY)", "date_of_birth"),
        ("4. Mobile Number", "mobile"),
        ("5. Aadhaar Number", "aadhaar_number"),
        ("6. Permanent Address", "address"),
        ("7. Annual Family Income", "annual_income"),
        ("8. Percentage", "percentage"),
    ]
    c.setFont("Helvetica-Bold", 10.5)
    c.drawString(45, y, "Applicant and academic details")
    y -= 26
    for label, name in fields:
        _label(c, y, label + ":")
        c.acroForm.textfield(
            name=name,
            tooltip=label,
            x=240,
            y=y - 4,
            width=300,
            height=17,
            borderWidth=0.7,
            fontSize=9,
            forceBorder=True,
        )
        y -= 30

    c.setFont("Helvetica-Oblique", 8)
    c.drawString(45, 60, "Synthetic fillable sample for FormSaathi AI. Not a real government form.")
    c.showPage()
    c.save()


def marksheet() -> None:
    path = OUT / "marksheet_10th.pdf"
    c = canvas.Canvas(str(path), pagesize=A4)
    y = _header(
        c,
        "BOARD OF SCHOOL EDUCATION, MAHARASHTRA",
        "SECONDARY SCHOOL CERTIFICATE EXAMINATION (CLASS X) - STATEMENT OF MARKS",
    )
    lines = [
        "Roll No: 1234567",
        f"Student Name: {STUDENT}",
        f"Father's Name: {FATHER}",
        f"Mother's Name: {MOTHER}",
        f"Date of Birth: {DOB}",
        "School: Greenwood High School, Pune",
        "Board: Board of School Education, Maharashtra",
        "Examination: Secondary School Certificate (Class X)",
        "Session: 2024-2025",
    ]
    c.setFont("Helvetica", 10)
    for line in lines:
        c.drawString(50, y, line)
        y -= 21

    y -= 4
    c.setFont("Helvetica-Bold", 10)
    c.drawString(50, y, "Subject                 Maximum Marks        Marks Obtained")
    y -= 18
    c.setFont("Helvetica", 10)
    subjects = [
        ("English", 100, 88),
        ("Mathematics", 100, 95),
        ("Science", 100, 91),
        ("Social Science", 100, 84),
        ("Hindi", 100, 79),
    ]
    for name, maximum, obtained in subjects:
        c.drawString(50, y, f"{name:<24}{maximum:>8}{obtained:>18}")
        y -= 18

    y -= 8
    for line in ("Total Marks: 500", "Marks Obtained: 437", "Percentage: 87.4"):
        c.setFont("Helvetica-Bold", 10)
        c.drawString(50, y, line)
        y -= 20

    c.setFont("Helvetica-Oblique", 8)
    c.drawString(45, 60, "Synthetic marksheet for the FormSaathi AI demonstration.")
    c.showPage()
    c.save()


def income_certificate() -> None:
    path = OUT / "income_certificate.pdf"
    c = canvas.Canvas(str(path), pagesize=A4)
    y = _header(c, "GOVERNMENT OF MAHARASHTRA", "REVENUE DEPARTMENT - INCOME CERTIFICATE")
    lines = [
        "Certificate No: INC/2025/10842",
        "Date of Issue: 12/04/2025",
        "Issuing Authority: Tehsildar, Pune",
        "Category: General",
        "Mobile Number: +91 98765 43210",
        "Email Address: aarav.sharma@example.com",
        "",
        f"This is to certify that Shri {STUDENT}, son of Shri {FATHER},",
        f"resident of {ADDRESS},",
        f"has an annual family income of Rs. {INCOME} (Rupees One Lakh Twenty Thousand Only).",
        "",
        "This certificate is valid for 12 months from the date of issue.",
        "Declaration: I declare that the information given above is true.",
    ]
    c.setFont("Helvetica", 10.5)
    for line in lines:
        if line:
            c.drawString(50, y, line)
        y -= 22
    c.setFont("Helvetica-Oblique", 8)
    c.drawString(45, 60, "Synthetic income certificate. Not a real government document.")
    c.showPage()
    c.save()


def residence_certificate() -> None:
    path = OUT / "residence_certificate.pdf"
    c = canvas.Canvas(str(path), pagesize=A4)
    y = _header(c, "GOVERNMENT OF MAHARASHTRA", "REVENUE DEPARTMENT - RESIDENCE CERTIFICATE")
    lines = [
        "Certificate No: RES/2025/4471",
        "Date of Issue: 10/04/2025",
        "Issuing Authority: Tehsildar, Pune",
        f"Address: {ADDRESS}",
        "District: Pune",
        "State: Maharashtra",
        "",
        f"This is to certify that {STUDENT} is a permanent resident of the above address.",
    ]
    c.setFont("Helvetica", 10.5)
    for line in lines:
        if line:
            c.drawString(50, y, line)
        y -= 22
    c.setFont("Helvetica-Oblique", 8)
    c.drawString(45, 60, "Synthetic residence certificate. Not a real government document.")
    c.showPage()
    c.save()


def aadhaar_sample() -> None:
    path = OUT / "aadhaar_synthetic.pdf"
    c = canvas.Canvas(str(path), pagesize=A4)
    y = _header(c, "GOVERNMENT OF INDIA", "UNIQUE IDENTIFICATION AUTHORITY OF INDIA - AADHAAR")
    lines = [
        f"Name: {STUDENT}",
        f"Date of Birth: {DOB}",
        "Gender: Male",
        f"Address: {ADDRESS_SHORT}",
        f"Aadhaar Number: {AADHAAR}",
    ]
    c.setFont("Helvetica", 10.5)
    for line in lines:
        c.drawString(50, y, line)
        y -= 24
    c.setFont("Helvetica-Oblique", 8)
    c.drawString(45, 60, "Synthetic identity sample with an invalid Aadhaar number. Not a real document.")
    c.showPage()
    c.save()


def scanned_form() -> None:
    """Rasterise the digital form to create an image-only PDF for OCR demos."""
    source = OUT / "blank_scholarship_form.pdf"
    target = OUT / "blank_scholarship_form_scanned.pdf"
    with fitz.open(source) as doc:
        pix = doc[0].get_pixmap(matrix=fitz.Matrix(150 / 72, 150 / 72), alpha=False)
        image_path = OUT / "_scan_page.jpg"
        pix.save(str(image_path), jpg_quality=55)
    with fitz.open() as new_doc:
        page = new_doc.new_page(width=W, height=H)
        page.insert_image(page.rect, filename=str(image_path))
        new_doc.save(str(target))
    image_path.unlink(missing_ok=True)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    blank_form()
    fillable_form()
    marksheet()
    income_certificate()
    residence_certificate()
    aadhaar_sample()
    scanned_form()
    print(f"Sample documents written to {OUT}")


if __name__ == "__main__":
    main()
