"""Safe untrusted Import & Export converters for CSV, Excel, Word (DOCX),
Moodle XML, GIFT, and 1EdTech QTI 2.1 / 3.0 ZIP packages (with manifest + assets).

Security controls:
- Uses defusedxml for all XML parsing (blocks XXE, entity expansion, DTD retrieval).
- Enforces file size, entry count, and uncompressed byte limits on ZIP/DOCX/XLSX (blocks zip bombs).
- Rejects macro-enabled Office formats (.xlsm, .docm).
- Strips dangerous HTML tags/scripts from imported text.
"""

from __future__ import annotations

import base64
import csv
import html
import io
import re
import uuid
import zipfile
from typing import Any, Literal, Optional
from xml.etree import ElementTree as StdET

import defusedxml.ElementTree as SafeET
from docx import Document
from openpyxl import Workbook, load_workbook

from vinaa_vangi.models.question import (
    BilingualText,
    CognitiveLevel,
    DifficultyLevel,
    QuestionCreate,
    QuestionOption,
    QuestionRecord,
    QuestionType,
    SourceType,
)

MAX_UPLOAD_BYTES = 15 * 1024 * 1024
MAX_ZIP_UNCOMPRESSED_BYTES = 40 * 1024 * 1024
MAX_ZIP_ENTRIES = 500


def sanitize_text(val: str) -> str:
    txt = str(val or "").strip()
    txt = re.sub(r"<script[^>]*>.*?</script>", "", txt, flags=re.IGNORECASE | re.DOTALL)
    txt = re.sub(r"<[^>]+>", " ", txt)
    return re.sub(r"\s+", " ", txt).strip()


def _check_zip_safety(raw_bytes: bytes) -> None:
    if len(raw_bytes) > MAX_UPLOAD_BYTES:
        raise ValueError("Uploaded file exceeds 15 MB limit.")
    with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
        infos = zf.infolist()
        if len(infos) > MAX_ZIP_ENTRIES:
            raise ValueError("ZIP archive contains too many entries.")
        total_uncompressed = sum(info.file_size for info in infos)
        if total_uncompressed > MAX_ZIP_UNCOMPRESSED_BYTES:
            raise ValueError("ZIP archive exceeds safe uncompressed size limit (possible zip bomb).")
        for info in infos:
            if ".." in info.filename or info.filename.startswith("/"):
                raise ValueError("Unsafe path traversal entry detected in archive.")
            if info.filename.lower().endswith("vbaproject.bin"):
                raise ValueError("Macro-enabled Office files are blocked for security.")


# ---------------------------------------------------------------------------
# EXPORTS: CSV, Excel, Moodle XML, GIFT, QTI 2.1, QTI 3.0
# ---------------------------------------------------------------------------

def export_questions_csv(questions: list[QuestionRecord]) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([
        "id", "subject", "grade", "chapter", "topic", "question_type",
        "cognitive_level", "difficulty", "marks", "stem_en", "stem_ta",
        "options_en", "correct_answer_en", "correct_answer_ta", "source_type", "tags",
    ])
    for q in questions:
        opts = " | ".join(f"{o.key}:{o.en}{'*' if o.is_correct else ''}" for o in q.options)
        writer.writerow([
            q.id, q.subject, q.grade, q.chapter, q.topic, q.question_type.value,
            q.cognitive_level.value, q.difficulty.value, q.marks, q.stem.en, q.stem.ta,
            opts, q.correct_answer.en, q.correct_answer.ta, q.source_type.value, ",".join(q.free_tags),
        ])
    # UTF-8 with BOM so Excel renders Tamil Unicode properly
    return ("\ufeff" + buf.getvalue()).encode("utf-8")


def export_questions_xlsx(questions: list[QuestionRecord]) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Question Bank"
    headers = [
        "id", "subject", "grade", "chapter", "topic", "question_type",
        "cognitive_level", "difficulty", "marks", "stem_en", "stem_ta",
        "option_a", "option_b", "option_c", "option_d", "correct_option",
        "correct_answer_en", "correct_answer_ta", "source_type", "tags",
    ]
    ws.append(headers)
    for q in questions:
        opt_map = {o.key: o.en for o in q.options}
        corr_keys = ",".join(o.key for o in q.options if o.is_correct)
        ws.append([
            q.id, q.subject, q.grade, q.chapter, q.topic, q.question_type.value,
            q.cognitive_level.value, q.difficulty.value, q.marks, q.stem.en, q.stem.ta,
            opt_map.get("A", ""), opt_map.get("B", ""), opt_map.get("C", ""), opt_map.get("D", ""),
            corr_keys, q.correct_answer.en, q.correct_answer.ta, q.source_type.value, ",".join(q.free_tags),
        ])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _latex_for_moodle(text: str) -> str:
    # Convert $x^2$ to \(x^2\) for Moodle MathJax compatibility
    return re.sub(r"\$(.+?)\$", r"\\(\1\\)", text or "")


def export_moodle_xml(questions: list[QuestionRecord]) -> bytes:
    quiz = StdET.Element("quiz")
    for q in questions:
        q_el = StdET.SubElement(quiz, "question")
        if q.question_type in (QuestionType.MCQ_SINGLE, QuestionType.MCQ_MULTI, QuestionType.ASSERTION_REASON):
            q_el.set("type", "multichoice")
        elif q.question_type == QuestionType.TRUE_FALSE:
            q_el.set("type", "truefalse")
        elif q.question_type == QuestionType.NUMERICAL:
            q_el.set("type", "numerical")
        elif q.question_type in (QuestionType.ONE_WORD, QuestionType.FILL_BLANK):
            q_el.set("type", "shortanswer")
        else:
            q_el.set("type", "essay")

        name_el = StdET.SubElement(q_el, "name")
        StdET.SubElement(name_el, "text").text = f"{q.id} - {q.chapter}"

        qtext_el = StdET.SubElement(q_el, "questiontext", {"format": "html"})
        stem_html = f"<p>{html.escape(_latex_for_moodle(q.stem.en))}</p>"
        if q.stem.ta:
            stem_html += f"<p lang='ta'>{html.escape(_latex_for_moodle(q.stem.ta))}</p>"
        StdET.SubElement(qtext_el, "text").text = stem_html

        StdET.SubElement(q_el, "defaultgrade").text = f"{q.marks:g}"
        StdET.SubElement(q_el, "penalty").text = "0.0"

        if q_el.get("type") == "multichoice":
            is_single = q.question_type != QuestionType.MCQ_MULTI
            StdET.SubElement(q_el, "single").text = "true" if is_single else "false"
            correct_cnt = max(1, sum(1 for o in q.options if o.is_correct))
            for opt in q.options:
                frac = f"{100.0 / correct_cnt:g}" if opt.is_correct else "0"
                ans_el = StdET.SubElement(q_el, "answer", {"fraction": frac, "format": "html"})
                txt = f"{opt.en}" + (f" / {opt.ta}" if opt.ta else "")
                StdET.SubElement(ans_el, "text").text = txt
        elif q_el.get("type") == "truefalse":
            is_true = "true" in q.correct_answer.en.lower()
            for val, ok in [("true", is_true), ("false", not is_true)]:
                ans_el = StdET.SubElement(q_el, "answer", {"fraction": "100" if ok else "0"})
                StdET.SubElement(ans_el, "text").text = val
        elif q_el.get("type") == "numerical":
            ans_el = StdET.SubElement(q_el, "answer", {"fraction": "100"})
            val = q.numerical_spec.expected_value if q.numerical_spec else q.correct_answer.en
            tol = q.numerical_spec.tolerance if q.numerical_spec else 0.01
            StdET.SubElement(ans_el, "text").text = str(val)
            StdET.SubElement(ans_el, "tolerance").text = str(tol)
        elif q_el.get("type") == "shortanswer":
            ans_el = StdET.SubElement(q_el, "answer", {"fraction": "100"})
            StdET.SubElement(ans_el, "text").text = q.correct_answer.en or "answer"

        tags_el = StdET.SubElement(q_el, "tags")
        for tag in [q.subject, q.chapter, q.cognitive_level.value, *q.free_tags]:
            if tag:
                t_el = StdET.SubElement(tags_el, "tag")
                StdET.SubElement(t_el, "text").text = tag

    xml_bytes = StdET.tostring(quiz, encoding="utf-8", xml_declaration=True)
    return xml_bytes


def _gift_escape(text: str) -> str:
    return (
        (text or "")
        .replace("~", "\\~")
        .replace("=", "\\=")
        .replace("#", "\\#")
        .replace("{", "\\{")
        .replace("}", "\\}")
    )


def export_gift(questions: list[QuestionRecord]) -> str:
    lines: list[str] = ["// Exported from Vinaa Vangi Question Bank"]
    for q in questions:
        stem = _gift_escape(q.stem.en) + (f" [TA: {_gift_escape(q.stem.ta)}]" if q.stem.ta else "")
        title = f"::{q.id} [{q.chapter}]::"
        if q.question_type == QuestionType.TRUE_FALSE:
            ans = "T" if "true" in q.correct_answer.en.lower() else "F"
            lines.append(f"{title} {stem} {{{ans}}}")
        elif q.options:
            opts_str = " ".join(
                f"{'=' if o.is_correct else '~'}{_gift_escape(o.en)}" for o in q.options
            )
            lines.append(f"{title} {stem} {{ {opts_str} }}")
        elif q.question_type == QuestionType.NUMERICAL and q.numerical_spec:
            lines.append(f"{title} {stem} {{#{q.numerical_spec.expected_value}:{q.numerical_spec.tolerance}}}")
        elif q.question_type in (QuestionType.ONE_WORD, QuestionType.FILL_BLANK):
            lines.append(f"{title} {stem} {{={_gift_escape(q.correct_answer.en)}}}")
        else:
            lines.append(f"{title} {stem} {{}}")
        lines.append("")
    return "\n".join(lines)


def export_qti_package(questions: list[QuestionRecord], version: Literal["2.1", "3.0"] = "3.0") -> bytes:
    """Export 1EdTech QTI 2.1 or 3.0 compliant ZIP package with imsmanifest.xml and diagram assets."""
    buf = io.BytesIO()
    manifest_resources: list[str] = []
    seen_ids: set[str] = set()

    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for q in questions:
            if q.id in seen_ids:
                continue
            seen_ids.add(q.id)
            item_path = f"items/{q.id}.xml"
            asset_refs: list[str] = []
            img_tags: list[str] = []

            for d_idx, diag in enumerate(q.diagrams):
                if "," in diag.data_uri:
                    ext = "svg" if "svg" in diag.mime_type else "png"
                    asset_rel = f"assets/{q.id}_{d_idx}.{ext}"
                    raw_asset = base64.b64decode(diag.data_uri.split(",", 1)[1])
                    zf.writestr(asset_rel, raw_asset)
                    asset_refs.append(f'<file href="{asset_rel}"/>')
                    img_tags.append(f'<img src="../{asset_rel}" alt="{html.escape(diag.alt_en or "Diagram")}"/>')

            stem_body = f"<p>{html.escape(q.stem.en)}</p>"
            if q.stem.ta:
                stem_body += f'<p xml:lang="ta">{html.escape(q.stem.ta)}</p>'
            stem_body += "".join(img_tags)

            if version == "3.0":
                corr_keys = [o.key for o in q.options if o.is_correct]
                card = "multiple" if q.question_type == QuestionType.MCQ_MULTI else "single"
                if q.options:
                    corr_xml = "".join(f"<qti-value>{html.escape(k)}</qti-value>" for k in corr_keys)
                    choices_xml = "".join(
                        f'<qti-simple-choice identifier="{html.escape(o.key)}">{html.escape(o.en)}'
                        + (f" / {html.escape(o.ta)}" if o.ta else "")
                        + "</qti-simple-choice>"
                        for o in q.options
                    )
                    item_xml = (
                        f'<?xml version="1.0" encoding="UTF-8"?>\n'
                        f'<qti-assessment-item xmlns="http://www.imsglobal.org/xsd/imsqtiasi_v3p0" '
                        f'identifier="{html.escape(q.id)}" title="{html.escape(q.chapter)}" adaptive="false" time-dependent="false">\n'
                        f'  <qti-response-declaration identifier="RESPONSE" cardinality="{card}" base-type="identifier">\n'
                        f'    <qti-correct-response>{corr_xml}</qti-correct-response>\n'
                        f'  </qti-response-declaration>\n'
                        f'  <qti-outcome-declaration identifier="SCORE" cardinality="single" base-type="float">\n'
                        f'    <qti-default-value><qti-value>{q.marks:g}</qti-value></qti-default-value>\n'
                        f'  </qti-outcome-declaration>\n'
                        f'  <qti-item-body>\n'
                        f'    {stem_body}\n'
                        f'    <qti-choice-interaction response-identifier="RESPONSE" max-choices="{"0" if card == "multiple" else "1"}">\n'
                        f'      {choices_xml}\n'
                        f'    </qti-choice-interaction>\n'
                        f'  </qti-item-body>\n'
                        f'  <qti-response-processing template="https://purl.imsglobal.org/spec/qti/v3p0/rptemplates/match_correct"/>\n'
                        f'</qti-assessment-item>\n'
                    )
                else:
                    item_xml = (
                        f'<?xml version="1.0" encoding="UTF-8"?>\n'
                        f'<qti-assessment-item xmlns="http://www.imsglobal.org/xsd/imsqtiasi_v3p0" '
                        f'identifier="{html.escape(q.id)}" title="{html.escape(q.chapter)}" adaptive="false" time-dependent="false">\n'
                        f'  <qti-response-declaration identifier="RESPONSE" cardinality="single" base-type="string"/>\n'
                        f'  <qti-outcome-declaration identifier="SCORE" cardinality="single" base-type="float"/>\n'
                        f'  <qti-item-body>\n'
                        f'    {stem_body}\n'
                        f'    <qti-extended-text-interaction response-identifier="RESPONSE"/>\n'
                        f'  </qti-item-body>\n'
                        f'</qti-assessment-item>\n'
                    )
                res_type = "imsqti_item_xmlv3p0"
            else:
                corr_keys = [o.key for o in q.options if o.is_correct]
                card = "multiple" if q.question_type == QuestionType.MCQ_MULTI else "single"
                if q.options:
                    corr_xml = "".join(f"<value>{html.escape(k)}</value>" for k in corr_keys)
                    choices_xml = "".join(
                        f'<simpleChoice identifier="{html.escape(o.key)}">{html.escape(o.en)}'
                        + (f" / {html.escape(o.ta)}" if o.ta else "")
                        + "</simpleChoice>"
                        for o in q.options
                    )
                    interaction = f'<choiceInteraction responseIdentifier="RESPONSE" maxChoices="{"0" if card == "multiple" else "1"}">{choices_xml}</choiceInteraction>'
                else:
                    corr_xml = f"<value>{html.escape(q.correct_answer.en)}</value>"
                    interaction = '<extendedTextInteraction responseIdentifier="RESPONSE"/>'
                item_xml = (
                    f'<?xml version="1.0" encoding="UTF-8"?>\n'
                    f'<assessmentItem xmlns="http://www.imsglobal.org/xsd/imsqti_v2p1" '
                    f'identifier="{html.escape(q.id)}" title="{html.escape(q.chapter)}" adaptive="false" timeDependent="false">\n'
                    f'  <responseDeclaration identifier="RESPONSE" cardinality="{card}" baseType="{"identifier" if q.options else "string"}">\n'
                    f'    <correctResponse>{corr_xml}</correctResponse>\n'
                    f'  </responseDeclaration>\n'
                    f'  <outcomeDeclaration identifier="SCORE" cardinality="single" baseType="float"/>\n'
                    f'  <itemBody>{stem_body}{interaction}</itemBody>\n'
                    f'</assessmentItem>\n'
                )
                res_type = "imsqti_item_xmlv2p1"

            zf.writestr(item_path, item_xml.encode("utf-8"))
            files_block = f'<file href="{item_path}"/>' + "".join(asset_refs)
            manifest_resources.append(
                f'    <resource identifier="res_{html.escape(q.id)}" type="{res_type}" href="{item_path}">{files_block}</resource>'
            )

        manifest = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<manifest xmlns="http://www.imsglobal.org/xsd/imscp_v1p1" identifier="vinaa_vangi_qti">\n'
            '  <metadata><schema>QTI</schema><schemaversion>' + version + '</schemaversion></metadata>\n'
            '  <organizations/>\n'
            '  <resources>\n'
            + "\n".join(manifest_resources)
            + "\n  </resources>\n</manifest>\n"
        )
        zf.writestr("imsmanifest.xml", manifest.encode("utf-8"))

    return buf.getvalue()


# ---------------------------------------------------------------------------
# IMPORTS (Untrusted parsing -> review preview objects)
# ---------------------------------------------------------------------------

def _build_draft_from_dict(row: dict[str, Any], source_label: str) -> QuestionCreate:
    qtype_raw = str(row.get("question_type") or "short_answer").strip().lower()
    valid_types = {t.value for t in QuestionType}
    qtype = QuestionType(qtype_raw) if qtype_raw in valid_types else QuestionType.SHORT_ANSWER

    cog_raw = str(row.get("cognitive_level") or "understand").strip().lower()
    cog = CognitiveLevel(cog_raw) if cog_raw in {c.value for c in CognitiveLevel} else CognitiveLevel.UNDERSTAND

    diff_raw = str(row.get("difficulty") or "medium").strip().lower()
    diff = DifficultyLevel(diff_raw) if diff_raw in {d.value for d in DifficultyLevel} else DifficultyLevel.MEDIUM

    options: list[QuestionOption] = []
    corr_key = str(row.get("correct_option") or "").strip().upper()
    for key in ("A", "B", "C", "D"):
        val = sanitize_text(row.get(f"option_{key.lower()}") or "")
        if val:
            options.append(QuestionOption(key=key, en=val, is_correct=(key in corr_key.split(","))))
    if options and qtype == QuestionType.SHORT_ANSWER:
        qtype = QuestionType.MCQ_SINGLE

    try:
        marks = max(0.5, float(row.get("marks") or 1.0))
    except Exception:
        marks = 1.0

    return QuestionCreate(
        question_type=qtype,
        stem=BilingualText(
            en=sanitize_text(row.get("stem_en") or ""),
            ta=sanitize_text(row.get("stem_ta") or ""),
        ),
        options=options,
        correct_answer=BilingualText(
            en=sanitize_text(row.get("correct_answer_en") or ""),
            ta=sanitize_text(row.get("correct_answer_ta") or ""),
        ),
        subject=sanitize_text(row.get("subject") or "Mathematics") or "Mathematics",
        grade=sanitize_text(row.get("grade") or "Class 9") or "Class 9",
        chapter=sanitize_text(row.get("chapter") or "General") or "General",
        topic=sanitize_text(row.get("topic") or ""),
        cognitive_level=cog,
        difficulty=diff,
        marks=marks,
        source_type=SourceType.ADAPTED,
        source_detail=source_label,
        teacher_copyright_confirmed=False,  # Teacher must review & confirm copyright before saving!
    )


def parse_csv_import(raw_bytes: bytes, column_map: Optional[dict[str, str]] = None) -> dict[str, Any]:
    if len(raw_bytes) > MAX_UPLOAD_BYTES:
        raise ValueError("CSV exceeds 15 MB limit.")
    text = raw_bytes.decode("utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(text))
    headers = list(reader.fieldnames or [])
    cmap = column_map or {}
    items = []
    for row in reader:
        mapped = {cmap.get(k, k): v for k, v in row.items()}
        if mapped.get("stem_en") or mapped.get("stem_ta"):
            items.append(_build_draft_from_dict(mapped, "Imported from CSV (review required)").model_dump())
    return {"headers": headers, "parsed": items}


def parse_xlsx_import(raw_bytes: bytes, column_map: Optional[dict[str, str]] = None) -> dict[str, Any]:
    _check_zip_safety(raw_bytes)
    wb = load_workbook(io.BytesIO(raw_bytes), read_only=True, data_only=True)
    ws = wb.active
    rows = list(ws.iter_rows(values_only=True))
    if not rows:
        return {"headers": [], "parsed": []}
    headers = [str(h or "").strip() for h in rows[0]]
    cmap = column_map or {}
    items = []
    for r in rows[1:]:
        raw_dict = {headers[i]: r[i] for i in range(min(len(headers), len(r)))}
        mapped = {cmap.get(k, k): v for k, v in raw_dict.items()}
        if mapped.get("stem_en") or mapped.get("stem_ta"):
            items.append(_build_draft_from_dict(mapped, "Imported from Excel (review required)").model_dump())
    return {"headers": headers, "parsed": items}


def parse_docx_import(raw_bytes: bytes, subject: str = "Mathematics", grade: str = "Class 9") -> list[dict[str, Any]]:
    _check_zip_safety(raw_bytes)
    doc = Document(io.BytesIO(raw_bytes))
    lines = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
    for tbl in doc.tables:
        for row in tbl.rows:
            row_txt = " | ".join(c.text.strip() for c in row.cells if c.text.strip())
            if row_txt:
                lines.append(row_txt)

    parsed: list[dict[str, Any]] = []
    cur: Optional[dict[str, Any]] = None
    for line in lines:
        if re.match(r"^(?:Q\d+[\.\):]|\d+[\.\)])\s+", line, re.I):
            if cur:
                parsed.append(_build_draft_from_dict(cur, "Imported from Word DOCX").model_dump())
            stem = re.sub(r"^(?:Q\d+[\.\):]|\d+[\.\)])\s+", "", line, flags=re.I)
            is_ta = any("\u0b80" <= ch <= "\u0bff" for ch in stem)
            cur = {
                "subject": subject,
                "grade": grade,
                "stem_en": "" if is_ta else stem,
                "stem_ta": stem if is_ta else "",
            }
        elif cur is not None:
            m_opt = re.match(r"^\(?([A-Da-d])\)?[\.\)]\s+(.+)$", line)
            if m_opt:
                cur[f"option_{m_opt.group(1).lower()}"] = m_opt.group(2)
            elif re.match(r"^(?:Ans|Answer|விடை)\s*[:\-]\s*(.+)$", line, re.I):
                ans = re.sub(r"^(?:Ans|Answer|விடை)\s*[:\-]\s*", "", line, flags=re.I).strip()
                if ans.upper() in {"A", "B", "C", "D"}:
                    cur["correct_option"] = ans.upper()
                cur["correct_answer_en"] = ans
            elif any("\u0b80" <= ch <= "\u0bff" for ch in line) and not cur.get("stem_ta"):
                cur["stem_ta"] = line
    if cur:
        parsed.append(_build_draft_from_dict(cur, "Imported from Word DOCX").model_dump())
    return parsed


def parse_moodle_xml_import(raw_bytes: bytes) -> list[dict[str, Any]]:
    if len(raw_bytes) > MAX_UPLOAD_BYTES:
        raise ValueError("XML file exceeds 15 MB limit.")
    root = SafeET.fromstring(raw_bytes)
    items: list[dict[str, Any]] = []
    for q_el in root.findall("question"):
        mtype = (q_el.get("type") or "").lower()
        if mtype == "category":
            continue
        qtext = sanitize_text(q_el.findtext("questiontext/text") or "")
        marks = float(q_el.findtext("defaultgrade") or "1")
        options: list[QuestionOption] = []
        ans_en = ""
        if mtype == "multichoice":
            for idx, ans in enumerate(q_el.findall("answer")):
                frac = float(ans.get("fraction") or "0")
                txt = sanitize_text(ans.findtext("text") or "")
                options.append(QuestionOption(key=chr(65 + idx), en=txt, is_correct=frac > 0))
            qtype = QuestionType.MCQ_MULTI if (q_el.findtext("single") or "true") == "false" else QuestionType.MCQ_SINGLE
            ans_en = ", ".join(o.key for o in options if o.is_correct)
        elif mtype == "truefalse":
            qtype = QuestionType.TRUE_FALSE
            for ans in q_el.findall("answer"):
                if float(ans.get("fraction") or "0") > 0:
                    ans_en = sanitize_text(ans.findtext("text") or "")
        elif mtype == "numerical":
            qtype = QuestionType.NUMERICAL
            ans_en = sanitize_text(q_el.findtext("answer/text") or "")
        elif mtype == "shortanswer":
            qtype = QuestionType.ONE_WORD
            ans_en = sanitize_text(q_el.findtext("answer/text") or "")
        else:
            qtype = QuestionType.LONG_ANSWER

        q = QuestionCreate(
            question_type=qtype,
            stem=BilingualText(en=qtext, ta=""),
            options=options,
            correct_answer=BilingualText(en=ans_en),
            marks=max(0.5, marks),
            source_type=SourceType.ADAPTED,
            source_detail="Imported from Moodle XML",
            teacher_copyright_confirmed=False,
        )
        items.append(q.model_dump())
    return items


def parse_gift_import(text: str) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for raw_block in re.split(r"\n\s*\n", text):
        block = "\n".join(l for l in raw_block.splitlines() if not l.strip().startswith("//")).strip()
        if not block or "{" not in block:
            continue
        m = re.match(r"^(?:::(.*?)::)?\s*(.+?)\s*\{(.*)\}\s*$", block, re.DOTALL)
        if not m:
            continue
        stem = sanitize_text(m.group(2))
        ans_body = m.group(3).strip()
        options: list[QuestionOption] = []
        ans_en = ""
        if ans_body.upper() in {"T", "TRUE", "F", "FALSE"}:
            qtype = QuestionType.TRUE_FALSE
            ans_en = "True" if ans_body.upper().startswith("T") else "False"
        elif ans_body.startswith("#"):
            qtype = QuestionType.NUMERICAL
            ans_en = ans_body[1:].split(":")[0].strip()
        elif "=" in ans_body or "~" in ans_body:
            tokens = re.findall(r"([=~])([^=~]+)", ans_body)
            if len(tokens) == 1 and tokens[0][0] == "=":
                qtype = QuestionType.ONE_WORD
                ans_en = sanitize_text(tokens[0][1])
            else:
                qtype = QuestionType.MCQ_SINGLE
                for idx, (prefix, val) in enumerate(tokens):
                    options.append(QuestionOption(key=chr(65 + idx), en=sanitize_text(val), is_correct=(prefix == "=")))
                ans_en = ", ".join(o.key for o in options if o.is_correct)
        else:
            qtype = QuestionType.LONG_ANSWER

        items.append(
            QuestionCreate(
                question_type=qtype,
                stem=BilingualText(en=stem),
                options=options,
                correct_answer=BilingualText(en=ans_en),
                source_type=SourceType.ADAPTED,
                source_detail="Imported from GIFT",
                teacher_copyright_confirmed=False,
            ).model_dump()
        )
    return items


def parse_qti_import(raw_bytes: bytes) -> list[dict[str, Any]]:
    """Parse QTI 2.1 or QTI 3.0 XML or ZIP package safely with defusedxml."""
    xml_blobs: list[bytes] = []
    if raw_bytes[:2] == b"PK":
        _check_zip_safety(raw_bytes)
        with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
            for name in zf.namelist():
                if name.lower().endswith(".xml") and "manifest" not in name.lower():
                    xml_blobs.append(zf.read(name))
    else:
        if len(raw_bytes) > MAX_UPLOAD_BYTES:
            raise ValueError("QTI XML exceeds 15 MB limit.")
        xml_blobs.append(raw_bytes)

    items: list[dict[str, Any]] = []
    for blob in xml_blobs:
        root = SafeET.fromstring(blob)
        correct_vals = {
            (el.text or "").strip()
            for el in root.iter()
            if el.tag.endswith("value") and el.text
        }
        # Collect prompt text inside itemBody / qti-item-body
        body_texts: list[str] = []
        options: list[QuestionOption] = []
        for el in root.iter():
            local = el.tag.split("}")[-1]
            if local in ("p", "prompt") and el.text:
                body_texts.append(sanitize_text(el.text))
            elif local in ("simpleChoice", "qti-simple-choice"):
                cid = el.get("identifier") or chr(65 + len(options))
                ctxt = sanitize_text("".join(el.itertext()))
                options.append(QuestionOption(key=cid, en=ctxt, is_correct=(cid in correct_vals)))

        qtype = QuestionType.MCQ_SINGLE if options else QuestionType.LONG_ANSWER
        items.append(
            QuestionCreate(
                question_type=qtype,
                stem=BilingualText(en=" ".join(body_texts) or "Imported QTI Item"),
                options=options,
                correct_answer=BilingualText(en=", ".join(o.key for o in options if o.is_correct)),
                source_type=SourceType.ADAPTED,
                source_detail="Imported from QTI package",
                teacher_copyright_confirmed=False,
            ).model_dump()
        )
    return items
