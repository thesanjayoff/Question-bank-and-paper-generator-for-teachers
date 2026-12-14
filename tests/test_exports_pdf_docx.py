"""Tests for DOCX (OMML equations + Tamil), PDF (embedded Tamil + math + forensic watermark),
accessibility variants, printable OMR sheet, and self-contained HTML quiz exports.
"""

from __future__ import annotations

import io
import zipfile

import pymupdf

from vinaa_vangi.database import init_db
from vinaa_vangi.models.paper import ExportOptions, GeneratedPaper, PaperQuestionSlot
from vinaa_vangi.services.accessibility import export_self_contained_html_quiz
from vinaa_vangi.services.export_docx import export_answer_key_docx, export_paper_docx
from vinaa_vangi.services.export_pdf import (
    export_answer_key_pdf,
    export_omr_sheet_pdf,
    export_paper_pdf,
    verify_pdf_watermark,
)
from vinaa_vangi.services.question_store import list_questions
from vinaa_vangi.services.seed_data import seed_demo_bank_if_empty


def _sample_paper(tmp_path) -> GeneratedPaper:
    db_file = tmp_path / "exp.db"
    init_db(db_file)
    seed_demo_bank_if_empty(db_path=db_file)
    qs = list_questions(status="approved", limit=15, db_path=db_file)
    # Ensure we include a diagram question and math LaTeX question
    diag_qs = [q for q in list_questions(limit=400, db_path=db_file) if q.diagrams][:2]
    chosen = (diag_qs + qs)[:10]
    slots = [
        PaperQuestionSlot(
            q_number=str(i),
            section_code="A" if q.marks <= 1 else "B",
            question=q,
            selection_reason="Blueprint slot",
        )
        for i, q in enumerate(chosen, 1)
    ]
    return GeneratedPaper(
        id="P-TEST-01",
        title="Class 9 Term 1 Test",
        subject="Mathematics & Science",
        grade="Class 9",
        total_marks=sum(s.question.marks for s in slots),
        duration_minutes=90,
        slots=slots,
    )


def test_docx_export_editable_omml_and_tamil(tmp_path):
    paper = _sample_paper(tmp_path)
    docx_bytes = export_paper_docx(paper, ExportOptions(layout="bilingual_side_by_side"))
    assert len(docx_bytes) > 5000

    with zipfile.ZipFile(io.BytesIO(docx_bytes)) as zf:
        doc_xml = zf.read("word/document.xml").decode("utf-8")
        assert "oMath" in doc_xml
        assert "Noto Sans Tamil" in doc_xml
        assert any(name.startswith("word/media/") for name in zf.namelist())

    key_docx = export_answer_key_docx(paper)
    assert len(key_docx) > 4000


def test_pdf_export_tamil_fonts_and_watermark_traceability(tmp_path):
    paper = _sample_paper(tmp_path)
    opts = ExportOptions(
        layout="bilingual_side_by_side",
        watermark_user_id="exam-cell-99",
        watermark_user_name="Meena K.",
        watermark_device="Office-Printer-01",
    )
    pdf_bytes, wm_id = export_paper_pdf(paper, opts)
    assert pdf_bytes.startswith(b"%PDF")

    doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    assert len(doc) >= 1
    font_names = {f[3] for p in doc for f in p.get_fonts()}
    assert any("Tamil" in fn for fn in font_names)

    # Verify invisible forensic watermark identifies exact user & device
    check = verify_pdf_watermark(pdf_bytes)
    assert check["found"] is True
    assert check["verified"] is True
    assert check["payload"]["wm_id"] == wm_id
    assert check["payload"]["user_id"] == "exam-cell-99"
    assert check["payload"]["device"] == "Office-Printer-01"

    # Answer key PDF
    key_pdf, _ = export_answer_key_pdf(paper, opts)
    assert key_pdf.startswith(b"%PDF")


def test_accessibility_variants_omr_and_html_quiz(tmp_path):
    paper = _sample_paper(tmp_path)
    for variant in ("large_print", "accessible_alt", "scribe_friendly"):
        pdf_bytes, _ = export_paper_pdf(paper, ExportOptions(variant=variant))
        assert pdf_bytes.startswith(b"%PDF")

    omr_bytes = export_omr_sheet_pdf(paper)
    assert omr_bytes.startswith(b"%PDF")

    quiz_html = export_self_contained_html_quiz(paper)
    assert "gradeQuiz" in quiz_html
    assert "Class 9 Term 1 Test" in quiz_html
