"""PDF export using PyMuPDF Story with embedded Noto Sans Tamil + Noto Sans fonts,
inline math rendering, orphan prevention, visible + invisible forensic watermarking,
answer keys, accessibility variants, and printable OMR sheets.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import html
import io
import json
import re
import uuid
from datetime import datetime, timezone
from functools import lru_cache
from typing import Any, Optional

import pymupdf

from vinaa_vangi.config import APP_NAME, BASE_DIR, settings
from vinaa_vangi.models.paper import ExportOptions, GeneratedPaper
from vinaa_vangi.models.question import QuestionRecord
from vinaa_vangi.services.math_verifier import latex_to_png_data_uri

FONTS_DIR = BASE_DIR / "app" / "static" / "vendor" / "fonts"
MATH_SEGMENT_RE = re.compile(r"(\$\$.+?\$\$|\$.+?\$)", re.DOTALL)


@lru_cache(maxsize=512)
def _cached_math_img_tag(latex: str, fontsize: int) -> str:
    try:
        uri = latex_to_png_data_uri(latex, fontsize=fontsize)
        return f"<img src='{uri}' style='vertical-align:middle;height:1.15em;' alt='{html.escape(latex)}'/>"
    except Exception:
        return f"<code>{html.escape(latex)}</code>"


def _render_rich_html(text: str, fontsize: int = 10) -> str:
    if not text:
        return ""
    parts = MATH_SEGMENT_RE.split(text)
    out = []
    for part in parts:
        if not part:
            continue
        if part.startswith("$") and part.endswith("$") and len(part) >= 2:
            out.append(_cached_math_img_tag(part.strip("$").strip(), fontsize))
        else:
            out.append(html.escape(part).replace("\n", "<br/>"))
    return "".join(out)


def _diagram_to_img_html(data_uri: str, width_percent: int, alt: str, show_alt_box: bool) -> str:
    if not data_uri:
        return ""
    img_uri = data_uri
    if "svg+xml" in data_uri and "," in data_uri:
        try:
            import resvg_py

            raw_svg = base64.b64decode(data_uri.split(",", 1)[1]).decode("utf-8")
            png = resvg_py.svg_to_bytes(svg_string=raw_svg, zoom=2)
            img_uri = "data:image/png;base64," + base64.b64encode(png).decode("ascii")
        except Exception:
            pass
    alt_html = (
        f"<div class='alt-box'><strong>Diagram description:</strong> {html.escape(alt)}</div>"
        if show_alt_box and alt
        else ""
    )
    return (
        f"<div style='margin:4px 0;'>"
        f"<img src='{img_uri}' style='width:{min(width_percent, 80)}%;max-width:260px;' alt='{html.escape(alt)}'/>"
        f"{alt_html}</div>"
    )


def _sign_watermark_payload(payload: dict[str, str]) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    sig = hmac.new(settings.jwt_secret.encode("utf-8"), canonical.encode("utf-8"), hashlib.sha256).hexdigest()[:24]
    envelope = json.dumps({**payload, "sig": sig}, separators=(",", ":"))
    return base64.urlsafe_b64encode(envelope.encode("utf-8")).decode("ascii")


def verify_pdf_watermark(pdf_bytes: bytes) -> dict[str, Any]:
    """Extract and verify invisible forensic watermark from a PDF copy."""
    doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    candidates: list[str] = []

    meta = doc.metadata or {}
    if meta.get("keywords") and "VVWM:" in meta["keywords"]:
        for part in meta["keywords"].split():
            if part.startswith("VVWM:"):
                candidates.append(part.split("VVWM:", 1)[1])

    # Also scan page text / hidden annotations in case metadata was stripped
    for page in doc:
        txt = page.get_text("text") or ""
        for m in re.findall(r"VVWM:([A-Za-z0-9_=-]+)", txt):
            candidates.append(m)

    for token in candidates:
        try:
            raw = json.loads(base64.urlsafe_b64decode(token.encode("ascii")).decode("utf-8"))
            sig = raw.pop("sig", "")
            canonical = json.dumps(raw, sort_keys=True, separators=(",", ":"))
            expected = hmac.new(
                settings.jwt_secret.encode("utf-8"), canonical.encode("utf-8"), hashlib.sha256
            ).hexdigest()[:24]
            if hmac.compare_digest(sig, expected):
                return {"found": True, "verified": True, "payload": raw}
            return {"found": True, "verified": False, "payload": raw}
        except Exception:
            continue
    return {"found": False, "verified": False, "payload": None}


def _story_to_pdf_bytes(html_body: str, font_size_pt: int = 10) -> bytes:
    arch = pymupdf.Archive(str(FONTS_DIR))
    css = f"""
    @font-face {{ font-family: 'NotoBase'; src: url('NotoSans-Regular.ttf'); font-weight: normal; }}
    @font-face {{ font-family: 'NotoBase'; src: url('NotoSans-Bold.ttf'); font-weight: bold; }}
    @font-face {{ font-family: 'NotoTamil'; src: url('NotoSansTamil-Regular.ttf'); font-weight: normal; }}
    @font-face {{ font-family: 'NotoTamil'; src: url('NotoSansTamil-Bold.ttf'); font-weight: bold; }}
    body {{
        font-family: 'NotoBase', 'NotoTamil', sans-serif;
        font-size: {font_size_pt}pt;
        line-height: 1.45;
        color: #050505;
    }}
    .ta {{ font-family: 'NotoTamil', 'NotoBase', sans-serif; }}
    .hdr {{ text-align: center; border-bottom: 1.5px solid #050505; padding-bottom: 8px; margin-bottom: 10px; }}
    .hdr-title {{ font-size: {font_size_pt + 3}pt; font-weight: bold; }}
    .hdr-sub {{ font-size: {font_size_pt + 1}pt; font-weight: bold; margin-top: 2px; }}
    .sec-title {{
        font-size: {font_size_pt + 1}pt;
        font-weight: bold;
        background-color: #f5f5f5;
        padding: 4px 8px;
        margin-top: 10px;
        margin-bottom: 6px;
        border-left: 3px solid #050505;
        break-after: avoid;
    }}
    .q-block {{
        break-inside: avoid;
        margin-bottom: 9px;
        padding-bottom: 7px;
        border-bottom: 0.5px solid #dddddd;
    }}
    table.bi {{ width: 100%; border-collapse: collapse; }}
    table.bi td {{ width: 50%; vertical-align: top; padding: 3px 6px; }}
    table.bi td.en-col {{ border-right: 0.5px solid #dddddd; }}
    .opts {{ margin-left: 12px; margin-top: 3px; }}
    .alt-box {{ font-size: {max(8, font_size_pt - 1)}pt; background-color: #f0f8ff; padding: 3px 6px; margin-top: 3px; }}
    .or-sep {{ text-align: center; font-weight: bold; margin: 4px 0; }}
    .notice {{ font-size: {max(8, font_size_pt - 2)}pt; color: #27876d; text-align: center; margin-bottom: 6px; }}
    """
    story = pymupdf.Story(html=f"<html><body>{html_body}</body></html>", user_css=css, archive=arch)
    buf = io.BytesIO()
    writer = pymupdf.DocumentWriter(buf)
    mediabox = pymupdf.paper_rect("a4")
    where = mediabox + (34, 38, -34, -42)
    more = 1
    while more:
        dev = writer.begin_page(mediabox)
        more, _ = story.place(where)
        story.draw(dev, None)
        writer.end_page()
    writer.close()
    return buf.getvalue()


def _apply_watermarks_and_security(
    pdf_bytes: bytes,
    opts: ExportOptions,
    paper_id: str,
    watermark_id: Optional[str] = None,
) -> tuple[bytes, str]:
    wm_id = watermark_id or f"WM-{uuid.uuid4().hex[:10].upper()}"
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    payload = {
        "wm_id": wm_id,
        "paper_id": paper_id,
        "user_id": opts.watermark_user_id,
        "user_name": opts.watermark_user_name,
        "device": opts.watermark_device,
        "ts": ts,
    }
    token = _sign_watermark_payload(payload)
    doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")

    if opts.include_watermark:
        doc.set_metadata(
            {
                "title": f"{APP_NAME} Exam Paper ({paper_id})",
                "author": opts.watermark_user_name,
                "subject": f"Paper {paper_id}",
                "keywords": f"VVWM:{token}",
            }
        )
        visible_text = f"TRACEABLE COPY • {wm_id} • {opts.watermark_user_name} • {ts}"
        for idx, page in enumerate(doc):
            rect = page.rect
            # Footer visible watermark
            page.insert_text(
                pymupdf.Point(34, rect.height - 18),
                f"{visible_text} • Page {idx + 1}/{len(doc)}",
                fontsize=7.5,
                color=(0.45, 0.45, 0.45),
            )
            # Subtle diagonal visible watermark
            page.insert_text(
                pymupdf.Point(rect.width * 0.18, rect.height * 0.55),
                f"{opts.watermark_user_name} ({wm_id})",
                fontsize=22,
                rotate=0,
                color=(0.91, 0.91, 0.91),
                overlay=False,
            )
            # Invisible traceable watermark token (micro-text in page margin)
            page.insert_text(
                pymupdf.Point(34, 10),
                f"VVWM:{token}",
                fontsize=1,
                color=(1.0, 1.0, 1.0),
                render_mode=3,  # PDF invisible text rendering mode
            )

    out_buf = io.BytesIO()
    if opts.pdf_password:
        perm = pymupdf.PDF_PERM_PRINT | pymupdf.PDF_PERM_ACCESSIBILITY
        doc.save(
            out_buf,
            encryption=pymupdf.PDF_ENCRYPT_AES_256,
            user_pw=opts.pdf_password,
            owner_pw=settings.jwt_secret[:24],
            permissions=perm,
        )
    else:
        doc.save(out_buf)
    return out_buf.getvalue(), wm_id


def _format_question_inner_html(q: QuestionRecord, lang: str, font_size: int, show_alt_box: bool) -> str:
    chunks: list[str] = []
    if q.passage.en or q.passage.ta:
        ptxt = q.passage.ta if lang == "ta" else q.passage.en
        if ptxt:
            chunks.append(f"<div><em>{_render_rich_html(ptxt, font_size)}</em></div>")

    stxt = (q.stem.ta if lang == "ta" else q.stem.en) or q.stem.en or q.stem.ta
    chunks.append(f"<div>{_render_rich_html(stxt, font_size)}</div>")

    if q.assertion.en or q.reason.en:
        atxt = q.assertion.ta if lang == "ta" else q.assertion.en
        rtxt = q.reason.ta if lang == "ta" else q.reason.en
        chunks.append(
            f"<div class='opts'><strong>{'கூற்று (A)' if lang == 'ta' else 'Assertion (A)'}:</strong> {_render_rich_html(atxt, font_size)}<br/>"
            f"<strong>{'காரணம் (R)' if lang == 'ta' else 'Reason (R)'}:</strong> {_render_rich_html(rtxt, font_size)}</div>"
        )

    if q.code_block:
        chunks.append(f"<pre style='font-size:8.5pt;background:#f5f5f5;padding:4px;'>{html.escape(q.code_block)}</pre>")

    for diag in q.diagrams:
        alt = (diag.alt_ta if lang == "ta" else diag.alt_en) or diag.alt_en
        chunks.append(_diagram_to_img_html(diag.data_uri, diag.width_percent, alt, show_alt_box))

    if q.options:
        opts_html = "".join(
            f"<div>({html.escape(o.key)}) {_render_rich_html((o.ta if lang == 'ta' else o.en) or o.en, font_size)}</div>"
            for o in q.options
        )
        chunks.append(f"<div class='opts'>{opts_html}</div>")

    if q.match_pairs:
        mp_html = "".join(
            f"<div>{idx}. {_render_rich_html(mp.left_ta if lang == 'ta' else mp.left_en, font_size)} — {_render_rich_html(mp.right_ta if lang == 'ta' else mp.right_en, font_size)}</div>"
            for idx, mp in enumerate(q.match_pairs, 1)
        )
        chunks.append(f"<div class='opts'>{mp_html}</div>")

    if q.sub_parts:
        sp_html = "".join(
            f"<div>({html.escape(sp.label)}) {_render_rich_html(sp.stem.ta if lang == 'ta' else sp.stem.en, font_size)} <strong>[{sp.marks:g}M]</strong></div>"
            for sp in q.sub_parts
        )
        chunks.append(f"<div class='opts'>{sp_html}</div>")

    return "".join(chunks)


def export_paper_pdf(
    paper: GeneratedPaper,
    options: Optional[ExportOptions] = None,
    watermark_id: Optional[str] = None,
) -> tuple[bytes, str]:
    opts = options or ExportOptions()
    font_size = 15 if opts.variant == "large_print" else (12 if opts.variant == "scribe_friendly" else opts.font_size_pt)
    show_alt = opts.variant in ("accessible_alt", "scribe_friendly")
    layout = "bilingual_stacked" if opts.variant in ("large_print", "scribe_friendly") and opts.layout == "bilingual_side_by_side" else opts.layout

    parts: list[str] = []
    parts.append(
        f"<div class='hdr'>"
        f"<div class='hdr-title'>{html.escape(paper.header.school_name_en)}</div>"
        f"<div class='hdr-title ta'>{html.escape(paper.header.school_name_ta)}</div>"
        f"<div class='hdr-sub'>{html.escape(paper.title)} (Set {html.escape(paper.set_code)}) — {html.escape(paper.grade)} {html.escape(paper.subject)}</div>"
        f"<div>Max Marks: {paper.total_marks:g} &nbsp;|&nbsp; Time: {paper.duration_minutes} mins</div>"
        f"</div>"
    )
    if opts.variant == "scribe_friendly":
        parts.append("<div class='notice'>SCRIBE-FRIENDLY EDITION: Read each question clearly; wait for student dictation before advancing.</div>")
    if opts.include_watermark:
        parts.append(f"<div class='notice'>Traceable Confidential Copy • {html.escape(opts.watermark_user_name)} • {APP_NAME}</div>")

    current_sec = None
    for slot in paper.slots:
        if slot.section_code != current_sec:
            current_sec = slot.section_code
            parts.append(f"<div class='sec-title'>SECTION {html.escape(current_sec)}</div>")

        def render_q_block(q: QuestionRecord, label: str) -> str:
            if layout == "bilingual_side_by_side":
                en_html = _format_question_inner_html(q, "en", font_size, show_alt)
                ta_html = _format_question_inner_html(q, "ta", font_size, show_alt)
                return (
                    f"<div class='q-block'>"
                    f"<table class='bi'><tr>"
                    f"<td class='en-col'><strong>Q{html.escape(label)}. [{q.marks:g}M]</strong>{en_html}</td>"
                    f"<td class='ta'><strong>வினா {html.escape(label)}. [{q.marks:g} மதி.]</strong>{ta_html}</td>"
                    f"</tr></table></div>"
                )
            inner = []
            if layout in ("en", "bilingual_stacked"):
                inner.append(f"<div><strong>Q{html.escape(label)}. [{q.marks:g}M]</strong>{_format_question_inner_html(q, 'en', font_size, show_alt)}</div>")
            if layout in ("ta", "bilingual_stacked"):
                inner.append(f"<div class='ta' style='margin-top:4px;'><strong>வினா {html.escape(label)}.</strong>{_format_question_inner_html(q, 'ta', font_size, show_alt)}</div>")
            return f"<div class='q-block'>{''.join(inner)}</div>"

        parts.append(render_q_block(slot.question, slot.q_number))
        if slot.or_alternative is not None:
            parts.append("<div class='or-sep'>— OR / அல்லது —</div>")
            parts.append(render_q_block(slot.or_alternative, f"{slot.q_number} (OR)"))

    raw_pdf = _story_to_pdf_bytes("".join(parts), font_size_pt=font_size)
    return _apply_watermarks_and_security(raw_pdf, opts, paper.id, watermark_id=watermark_id)


def export_answer_key_pdf(paper: GeneratedPaper, options: Optional[ExportOptions] = None) -> tuple[bytes, str]:
    opts = options or ExportOptions()
    parts = [
        f"<div class='hdr'><div class='hdr-title'>CONFIDENTIAL — ANSWER KEY &amp; MARKING SCHEME</div>"
        f"<div class='hdr-sub'>{html.escape(paper.title)} (Set {html.escape(paper.set_code)})</div></div>"
    ]
    for slot in paper.slots:
        for lbl, q in [(slot.q_number, slot.question)] + (
            [(f"{slot.q_number} (OR)", slot.or_alternative)] if slot.or_alternative else []
        ):
            steps = "".join(
                f"<div>• Step {s.step_no} ({s.marks:g}M): {_render_rich_html(s.description_en)} / <span class='ta'>{_render_rich_html(s.description_ta)}</span></div>"
                for s in q.marking_steps
            )
            parts.append(
                f"<div class='q-block'>"
                f"<strong>Q{html.escape(lbl)} [{q.marks:g}M]</strong> ({html.escape(q.chapter)} • {html.escape(q.cognitive_level.value)})<br/>"
                f"<div><strong>Answer:</strong> {_render_rich_html(q.correct_answer.en)}</div>"
                f"<div class='ta'><strong>விடை:</strong> {_render_rich_html(q.correct_answer.ta)}</div>"
                f"{steps}</div>"
            )
    raw_pdf = _story_to_pdf_bytes("".join(parts), font_size_pt=10)
    return _apply_watermarks_and_security(raw_pdf, opts, f"{paper.id}-KEY")


def export_omr_sheet_pdf(paper: GeneratedPaper) -> bytes:
    """Generate a clean printable OMR bubble sheet for MCQ items in the paper."""
    mcq_slots = [s for s in paper.slots if s.question.options]
    if not mcq_slots:
        mcq_slots = paper.slots[:20]

    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text(pymupdf.Point(40, 42), f"{APP_NAME} — Printable OMR Answer Sheet", fontsize=14)
    page.insert_text(pymupdf.Point(40, 62), f"{paper.title} (Set {paper.set_code})   |   Anonymized Roll ID: ______________", fontsize=10)

    y = 100
    for idx, slot in enumerate(mcq_slots):
        col = 0 if idx < 25 else 1
        row_idx = idx if idx < 25 else idx - 25
        x_base = 45 + col * 270
        cy = y + row_idx * 26
        if cy > 800:
            break
        page.insert_text(pymupdf.Point(x_base, cy + 4), f"Q{slot.q_number}", fontsize=10)
        for bi, letter in enumerate(["A", "B", "C", "D"]):
            cx = x_base + 52 + bi * 34
            page.draw_circle(pymupdf.Point(cx, cy), 8, color=(0.05, 0.05, 0.05), width=1.0)
            page.insert_text(pymupdf.Point(cx - 3.5, cy + 3.5), letter, fontsize=8)

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
