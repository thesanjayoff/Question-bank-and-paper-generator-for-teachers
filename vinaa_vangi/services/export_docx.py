"""Word (DOCX) export for bilingual Tamil + English papers, editable OMML math equations,
diagrams, tables, answer keys, and step-wise marking schemes.
"""

from __future__ import annotations

import base64
import io
import re
from typing import Optional

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Inches, Pt, RGBColor

from vinaa_vangi.config import APP_NAME
from vinaa_vangi.models.paper import ExportOptions, GeneratedPaper, PaperQuestionSlot
from vinaa_vangi.models.question import QuestionRecord
from vinaa_vangi.services.math_verifier import latex_to_omml_xml

MATH_SEGMENT_RE = re.compile(r"(\$\$.+?\$\$|\$.+?\$)", re.DOTALL)


def _set_run_tamil_font(run, font_name: str = "Noto Sans Tamil", size_pt: int = 10, bold: bool = False) -> None:
    run.font.name = font_name
    run.font.size = Pt(size_pt)
    run.bold = bold
    rpr = run._r.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.insert(0, rfonts)
    rfonts.set(qn("w:ascii"), "Noto Sans")
    rfonts.set(qn("w:hAnsi"), "Noto Sans")
    rfonts.set(qn("w:cs"), font_name)


def _append_rich_math_text(paragraph, text: str, font_size: int = 10, bold: bool = False) -> None:
    """Append text with $...$ LaTeX converted into real editable Word OMML equations."""
    if not text:
        return
    parts = MATH_SEGMENT_RE.split(text)
    for part in parts:
        if not part:
            continue
        if (part.startswith("$") and part.endswith("$")) and len(part) >= 2:
            latex = part.strip("$").strip()
            try:
                omml_str = latex_to_omml_xml(latex)
                # Ensure office math namespace is declared on fragment
                if "xmlns:m=" not in omml_str:
                    omml_str = omml_str.replace(
                        "<m:oMath",
                        '<m:oMath xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math"',
                        1,
                    )
                omml_el = parse_xml(omml_str)
                paragraph._p.append(omml_el)
                continue
            except Exception:
                pass
        run = paragraph.add_run(part)
        _set_run_tamil_font(run, size_pt=font_size, bold=bold)


def _svg_or_data_uri_to_png_stream(data_uri: str) -> Optional[io.BytesIO]:
    if not data_uri or "," not in data_uri:
        return None
    header, b64 = data_uri.split(",", 1)
    try:
        raw = base64.b64decode(b64)
    except Exception:
        return None
    if "svg" in header:
        try:
            import resvg_py

            png_bytes = resvg_py.svg_to_bytes(svg_string=raw.decode("utf-8"), zoom=2)
            return io.BytesIO(png_bytes)
        except Exception:
            return None
    return io.BytesIO(raw)


def _add_question_content(
    container_para_factory,
    q: QuestionRecord,
    lang: str,
    font_size: int,
    variant: str = "standard",
    add_diagram_fn=None,
) -> None:
    if q.passage.en or q.passage.ta:
        p_txt = q.passage.ta if lang == "ta" else q.passage.en
        if p_txt:
            p = container_para_factory()
            _append_rich_math_text(p, p_txt, font_size=font_size)

    stem_txt = q.stem.ta if lang == "ta" else q.stem.en
    if not stem_txt:
        stem_txt = q.stem.en or q.stem.ta
    p_stem = container_para_factory()
    p_stem.paragraph_format.keep_with_next = True
    _append_rich_math_text(p_stem, stem_txt, font_size=font_size)

    if q.assertion.en or q.reason.en:
        a_txt = q.assertion.ta if lang == "ta" else q.assertion.en
        r_txt = q.reason.ta if lang == "ta" else q.reason.en
        pa = container_para_factory()
        pa.paragraph_format.keep_with_next = True
        _append_rich_math_text(pa, f"{'கூற்று (A)' if lang == 'ta' else 'Assertion (A)'}: {a_txt}", font_size=font_size)
        pr = container_para_factory()
        pr.paragraph_format.keep_with_next = True
        _append_rich_math_text(pr, f"{'காரணம் (R)' if lang == 'ta' else 'Reason (R)'}: {r_txt}", font_size=font_size)

    if q.code_block:
        pc = container_para_factory()
        r = pc.add_run(q.code_block)
        r.font.name = "Consolas"
        r.font.size = Pt(max(9, font_size - 1))

    for diag in q.diagrams:
        if variant == "accessible_alt":
            alt = diag.alt_ta if lang == "ta" else diag.alt_en
            pa = container_para_factory()
            _append_rich_math_text(pa, f"[Diagram description: {alt or diag.alt_en}]", font_size=font_size)
        if add_diagram_fn is not None:
            stream = _svg_or_data_uri_to_png_stream(diag.data_uri)
            if stream:
                add_diagram_fn(stream, diag.width_percent)

    if q.options:
        for opt in q.options:
            o_txt = opt.ta if lang == "ta" else opt.en
            o_txt = o_txt or opt.en or opt.ta
            po = container_para_factory()
            po.paragraph_format.left_indent = Inches(0.2)
            po.paragraph_format.keep_together = True
            _append_rich_math_text(po, f"({opt.key}) {o_txt}", font_size=font_size)

    if q.match_pairs:
        for idx, mp in enumerate(q.match_pairs, 1):
            l_txt = mp.left_ta if lang == "ta" else mp.left_en
            r_txt = mp.right_ta if lang == "ta" else mp.right_en
            pm = container_para_factory()
            pm.paragraph_format.left_indent = Inches(0.2)
            _append_rich_math_text(pm, f"{idx}. {l_txt}  —  {r_txt}", font_size=font_size)

    if q.sub_parts:
        for sp in q.sub_parts:
            st = sp.stem.ta if lang == "ta" else sp.stem.en
            ps = container_para_factory()
            ps.paragraph_format.left_indent = Inches(0.2)
            _append_rich_math_text(ps, f"({sp.label}) {st} [{sp.marks:g}M]", font_size=font_size)


def export_paper_docx(paper: GeneratedPaper, options: Optional[ExportOptions] = None) -> bytes:
    opts = options or ExportOptions()
    font_size = 14 if opts.variant == "large_print" else opts.font_size_pt
    doc = Document()

    normal = doc.styles["Normal"]
    normal.font.name = "Noto Sans"
    normal.font.size = Pt(font_size)

    # Header & Letterhead
    h1 = doc.add_paragraph()
    h1.alignment = 1
    _append_rich_math_text(h1, f"{paper.header.school_name_en}\n{paper.header.school_name_ta}", font_size=font_size + 3, bold=True)

    h2 = doc.add_paragraph()
    h2.alignment = 1
    _append_rich_math_text(
        h2,
        f"{paper.title} (Set {paper.set_code}) | {paper.grade} — {paper.subject}\n"
        f"Max Marks: {paper.total_marks:g}   |   Duration: {paper.duration_minutes} mins",
        font_size=font_size + 1,
        bold=True,
    )

    if opts.include_watermark:
        wm = doc.add_paragraph()
        wm.alignment = 1
        r = wm.add_run(
            f"CONFIDENTIAL TRACEABLE COPY • User: {opts.watermark_user_name} • Device: {opts.watermark_device} • {APP_NAME}"
        )
        r.font.size = Pt(8)
        r.font.color.rgb = RGBColor(0x27, 0x87, 0x6D)

    doc.add_paragraph("_" * 72)

    current_sec = None
    for slot in paper.slots:
        if slot.section_code != current_sec:
            current_sec = slot.section_code
            sec_h = doc.add_paragraph()
            sec_h.paragraph_format.keep_with_next = True
            _append_rich_math_text(sec_h, f"SECTION {current_sec}", font_size=font_size + 1, bold=True)

        def render_single(q: QuestionRecord, label: str):
            if opts.layout == "bilingual_side_by_side":
                tbl = doc.add_table(rows=1, cols=2)
                tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
                tbl.autofit = True
                row = tbl.rows[0]
                # Keep question row together across page breaks
                tr_pr = row._tr.get_or_add_trPr()
                tr_pr.append(OxmlElement("w:cantSplit"))
                c_en, c_ta = row.cells[0], row.cells[1]

                p0 = c_en.paragraphs[0]
                _append_rich_math_text(p0, f"Q{label}. [{q.marks:g}M]", font_size=font_size, bold=True)
                _add_question_content(
                    c_en.add_paragraph,
                    q,
                    "en",
                    font_size,
                    opts.variant,
                    add_diagram_fn=lambda s, w: c_en.add_paragraph().add_run().add_picture(s, width=Inches(2.4)),
                )

                p1 = c_ta.paragraphs[0]
                _append_rich_math_text(p1, f"வினா {label}. [{q.marks:g} மதி.]", font_size=font_size, bold=True)
                _add_question_content(c_ta.add_paragraph, q, "ta", font_size, opts.variant)
                doc.add_paragraph()
            else:
                p_head = doc.add_paragraph()
                p_head.paragraph_format.keep_with_next = True
                _append_rich_math_text(p_head, f"Q{label}. [{q.marks:g} Marks]", font_size=font_size, bold=True)
                if opts.layout in ("en", "bilingual_stacked"):
                    _add_question_content(
                        doc.add_paragraph,
                        q,
                        "en",
                        font_size,
                        opts.variant,
                        add_diagram_fn=lambda s, w: doc.add_paragraph().add_run().add_picture(s, width=Inches(3.0)),
                    )
                if opts.layout in ("ta", "bilingual_stacked"):
                    _add_question_content(doc.add_paragraph, q, "ta", font_size, opts.variant)

        render_single(slot.question, slot.q_number)
        if slot.or_alternative is not None:
            p_or = doc.add_paragraph()
            p_or.alignment = 1
            _append_rich_math_text(p_or, "— OR / அல்லது —", font_size=font_size, bold=True)
            render_single(slot.or_alternative, f"{slot.q_number} (OR)")

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def export_answer_key_docx(paper: GeneratedPaper) -> bytes:
    """Export restricted Answer Key, Step-Wise Marking Scheme, and MCQ Quick-Check Sheet."""
    doc = Document()
    h = doc.add_paragraph()
    h.alignment = 1
    _append_rich_math_text(
        h,
        f"CONFIDENTIAL — ANSWER KEY & MARKING SCHEME\n{paper.title} (Set {paper.set_code}) • {paper.grade} {paper.subject}",
        font_size=13,
        bold=True,
    )

    mcq_rows: list[tuple[str, str]] = []
    for slot in paper.slots:
        for label, q in [(slot.q_number, slot.question)] + (
            [(f"{slot.q_number} (OR)", slot.or_alternative)] if slot.or_alternative else []
        ):
            p = doc.add_paragraph()
            _append_rich_math_text(p, f"Q{label} [{q.marks:g}M] — {q.chapter} ({q.cognitive_level.value}):", font_size=10, bold=True)
            pa = doc.add_paragraph()
            _append_rich_math_text(pa, f"Answer (EN): {q.correct_answer.en}", font_size=10)
            if q.correct_answer.ta:
                pt = doc.add_paragraph()
                _append_rich_math_text(pt, f"விடை (தமிழ்): {q.correct_answer.ta}", font_size=10)
            if q.marking_steps:
                for st in q.marking_steps:
                    ps = doc.add_paragraph()
                    ps.paragraph_format.left_indent = Inches(0.25)
                    _append_rich_math_text(ps, f"Step {st.step_no} ({st.marks:g}M): {st.description_en} / {st.description_ta}", font_size=9)
            correct_keys = [o.key for o in q.options if o.is_correct]
            if correct_keys:
                mcq_rows.append((label, ", ".join(correct_keys)))

    if mcq_rows:
        doc.add_page_break()
        qh = doc.add_paragraph()
        _append_rich_math_text(qh, "MCQ Quick-Check Answer Sheet", font_size=12, bold=True)
        tbl = doc.add_table(rows=len(mcq_rows) + 1, cols=2)
        tbl.rows[0].cells[0].text = "Question #"
        tbl.rows[0].cells[1].text = "Correct Option(s)"
        for idx, (lbl, ans) in enumerate(mcq_rows, 1):
            tbl.rows[idx].cells[0].text = lbl
            tbl.rows[idx].cells[1].text = ans

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
