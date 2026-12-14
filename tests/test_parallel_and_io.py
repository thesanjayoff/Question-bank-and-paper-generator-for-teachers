"""Tests for parallel paper sets, emergency alternate paper, Moodle/GIFT/QTI/Excel/Word I/O,
and untrusted document security (XXE & zip-bomb rejection).
"""

from __future__ import annotations

import io
import zipfile

import pytest
from docx import Document

from vinaa_vangi.database import init_db
from vinaa_vangi.services.blueprint_store import get_blueprint, seed_starter_blueprints_if_empty
from vinaa_vangi.services.import_export import (
    export_gift,
    export_moodle_xml,
    export_qti_package,
    export_questions_csv,
    export_questions_xlsx,
    parse_csv_import,
    parse_docx_import,
    parse_gift_import,
    parse_moodle_xml_import,
    parse_qti_import,
    parse_xlsx_import,
)
from vinaa_vangi.services.paper_solver import solve_paper
from vinaa_vangi.services.parallel_forms import (
    generate_emergency_alternate_paper,
    generate_parallel_sets,
)
from vinaa_vangi.services.question_store import list_questions
from vinaa_vangi.services.seed_data import seed_demo_bank_if_empty


def test_parallel_sets_and_emergency_alternate(tmp_path):
    db_file = tmp_path / "par.db"
    init_db(db_file)
    seed_demo_bank_if_empty(db_path=db_file)
    seed_starter_blueprints_if_empty(db_path=db_file)

    bp = get_blueprint("bp-cbse-c9-sci-40", db_path=db_file)
    bank = list_questions(subject="Science", grade="Class 9", limit=1000, db_path=db_file)
    base_res = solve_paper(bp, bank=bank, seed=42)
    assert base_res["feasible"] is True
    base_paper = base_res["paper"]

    par = generate_parallel_sets(base_paper, bp, bank, set_codes=["A", "B", "C"], seed=200)
    assert len(par["sets"]) == 3
    assert len(par["comparisons"]) == 3
    assert len(par["answer_mapping"]) >= 3 * len(base_paper.slots)
    # Parallel forms maintain close difficulty equivalence
    for comp in par["comparisons"]:
        assert abs(comp["difficulty_delta_vs_A"]) <= 0.15

    # Emergency alternate has 0 overlap with compromised paper
    alt_res = generate_emergency_alternate_paper(base_paper, bp, bank)
    assert alt_res["feasible"] is True
    alt_ids = {s.question.id for s in alt_res["paper"].slots}
    orig_ids = {s.question.id for s in base_paper.slots}
    assert len(alt_ids & orig_ids) == 0


def test_roundtrip_moodle_gift_qti_csv_xlsx_docx(tmp_path):
    db_file = tmp_path / "io.db"
    init_db(db_file)
    seed_demo_bank_if_empty(db_path=db_file)
    qs = list_questions(limit=25, db_path=db_file)
    # Include diagram items so QTI asset bundling is exercised
    diag_qs = [q for q in list_questions(limit=400, db_path=db_file) if q.diagrams][:2]
    seen_ids = set()
    sample = []
    for q in diag_qs + qs:
        if q.id not in seen_ids:
            seen_ids.add(q.id)
            sample.append(q)
        if len(sample) == 12:
            break

    # CSV round-trip
    csv_bytes = export_questions_csv(sample)
    csv_parsed = parse_csv_import(csv_bytes)
    assert len(csv_parsed["parsed"]) == len(sample)

    # Excel round-trip
    xlsx_bytes = export_questions_xlsx(sample)
    xlsx_parsed = parse_xlsx_import(xlsx_bytes)
    assert len(xlsx_parsed["parsed"]) == len(sample)

    # Moodle XML round-trip
    mxml = export_moodle_xml(sample)
    m_parsed = parse_moodle_xml_import(mxml)
    assert len(m_parsed) == len(sample)

    # GIFT round-trip
    gift_txt = export_gift(sample)
    g_parsed = parse_gift_import(gift_txt)
    assert len(g_parsed) == len(sample)

    # QTI 2.1 & 3.0 ZIP packages with manifest + diagram assets
    for ver in ("2.1", "3.0"):
        qti_zip = export_qti_package(sample, version=ver)
        with zipfile.ZipFile(io.BytesIO(qti_zip)) as zf:
            names = zf.namelist()
            assert "imsmanifest.xml" in names
            assert any(n.startswith("assets/") for n in names)
        qti_parsed = parse_qti_import(qti_zip)
        assert len(qti_parsed) == len(sample)

    # Word DOCX parser
    doc = Document()
    doc.add_paragraph("Q1. Define Newton's first law of motion.")
    doc.add_paragraph("நியூட்டனின் முதல் இயக்க விதியை வரையறு.")
    doc.add_paragraph("Ans: Law of inertia")
    buf = io.BytesIO()
    doc.save(buf)
    docx_parsed = parse_docx_import(buf.getvalue())
    assert len(docx_parsed) == 1
    assert "Newton" in docx_parsed[0]["stem"]["en"]
    assert "நியூட்டனின்" in docx_parsed[0]["stem"]["ta"]


def test_untrusted_xxe_and_path_traversal_blocked():
    xxe_payload = b"""<?xml version="1.0"?>
    <!DOCTYPE foo [ <!ENTITY xxe SYSTEM "file:///etc/passwd"> ]>
    <quiz><question type="shortanswer"><questiontext><text>&xxe;</text></questiontext></question></quiz>"""
    with pytest.raises(Exception):
        parse_moodle_xml_import(xxe_payload)

    # Path traversal inside ZIP blocked
    zbuf = io.BytesIO()
    with zipfile.ZipFile(zbuf, "w") as zf:
        zf.writestr("../../evil.xml", "<item/>")
    with pytest.raises(ValueError):
        parse_qti_import(zbuf.getvalue())
