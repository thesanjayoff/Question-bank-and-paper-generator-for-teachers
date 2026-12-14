"""Paper assembly & export API routes (PDF, DOCX, Answer Key, OMR, HTML Quiz, Watermark check)."""

from __future__ import annotations

import uuid
from typing import Any, Literal, Optional

from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel

from vinaa_vangi.models.paper import (
    ExportOptions,
    GeneratedPaper,
    PaperHeaderConfig,
    PaperQuestionSlot,
)
from vinaa_vangi.api.routes_blueprints import get_generated_paper
from vinaa_vangi.services.accessibility import export_self_contained_html_quiz
from vinaa_vangi.services.export_docx import export_answer_key_docx, export_paper_docx
from vinaa_vangi.services.export_pdf import (
    export_answer_key_pdf,
    export_omr_sheet_pdf,
    export_paper_pdf,
    verify_pdf_watermark,
)
from vinaa_vangi.services.question_store import get_question
from vinaa_vangi.services.security import append_audit_log, check_time_lock_access, require_permission

router = APIRouter(prefix="/api/papers", tags=["papers"])


class QuickExportRequest(BaseModel):
    title: str = "Class 9 Assessment"
    question_ids: list[str]
    format: Literal["pdf", "docx", "answer_key_pdf", "answer_key_docx", "omr_pdf", "html_quiz"] = "pdf"
    layout: Literal["bilingual_side_by_side", "bilingual_stacked", "en", "ta"] = "bilingual_side_by_side"
    variant: Literal["standard", "large_print", "accessible_alt", "scribe_friendly"] = "standard"
    user_id: str = "exam-1"
    user_name: str = "Meena K. (Exam Cell)"
    device: str = "Browser"
    pdf_password: Optional[str] = None
    header: Optional[PaperHeaderConfig] = None


def build_paper_from_ids(req: QuickExportRequest) -> GeneratedPaper:
    slots: list[PaperQuestionSlot] = []
    total_marks = 0.0
    total_time = 0.0
    subject = "Mixed"
    grade = "Class 9"

    for idx, qid in enumerate(req.question_ids, 1):
        q = get_question(qid)
        if not q:
            continue
        if idx == 1:
            subject = q.subject
            grade = q.grade
        total_marks += q.marks
        total_time += q.expected_time_min
        sec = "A" if q.marks <= 1 else ("B" if q.marks <= 3 else "C")
        slots.append(
            PaperQuestionSlot(
                q_number=str(idx),
                section_code=sec,
                question=q,
                selection_reason="Teacher manual selection",
                blueprint_cell=f"{q.chapter} / {q.cognitive_level.value}",
            )
        )

    if not slots:
        raise HTTPException(status_code=400, detail="No valid questions selected for export.")

    return GeneratedPaper(
        id=f"P-{uuid.uuid4().hex[:8].upper()}",
        title=req.title,
        subject=subject,
        grade=grade,
        total_marks=total_marks,
        duration_minutes=max(30, int(round(total_time))),
        header=req.header or PaperHeaderConfig(),
        slots=slots,
    )


@router.post("/quick-export")
def api_quick_export(req: QuickExportRequest) -> Response:
    paper = build_paper_from_ids(req)
    opts = ExportOptions(
        layout=req.layout,
        variant=req.variant,
        watermark_user_id=req.user_id,
        watermark_user_name=req.user_name,
        watermark_device=req.device,
        pdf_password=req.pdf_password,
    )
    if req.format == "pdf":
        data, wm_id = export_paper_pdf(paper, opts)
        return Response(
            content=data,
            media_type="application/pdf",
            headers={
                "Content-Disposition": f'attachment; filename="{paper.id}.pdf"',
                "X-Watermark-Id": wm_id,
            },
        )
    if req.format == "docx":
        data = export_paper_docx(paper, opts)
        return Response(
            content=data,
            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            headers={"Content-Disposition": f'attachment; filename="{paper.id}.docx"'},
        )
    if req.format == "answer_key_pdf":
        data, wm_id = export_answer_key_pdf(paper, opts)
        return Response(
            content=data,
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="{paper.id}-KEY.pdf"', "X-Watermark-Id": wm_id},
        )
    if req.format == "answer_key_docx":
        data = export_answer_key_docx(paper)
        return Response(
            content=data,
            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            headers={"Content-Disposition": f'attachment; filename="{paper.id}-KEY.docx"'},
        )
    if req.format == "omr_pdf":
        data = export_omr_sheet_pdf(paper)
        return Response(
            content=data,
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="{paper.id}-OMR.pdf"'},
        )
    html_str = export_self_contained_html_quiz(paper)
    return HTMLResponse(
        content=html_str,
        headers={"Content-Disposition": f'attachment; filename="{paper.id}-quiz.html"'},
    )


@router.get("/{paper_id}/export")
def api_export_saved_paper(
    paper_id: str,
    format: Literal["pdf", "docx", "answer_key_pdf", "answer_key_docx", "omr_pdf", "html_quiz"] = "pdf",
    layout: Literal["bilingual_side_by_side", "bilingual_stacked", "en", "ta"] = "bilingual_side_by_side",
    variant: Literal["standard", "large_print", "accessible_alt", "scribe_friendly"] = "standard",
    user_id: str = "exam-1",
    user_name: str = "Meena K. (Exam Cell)",
    actor_role: str = "exam_cell",
    device: str = "Browser",
    pdf_password: Optional[str] = None,
) -> Response:
    try:
        perm = "paper:key_export" if "answer_key" in format else "paper:export"
        require_permission(actor_role, perm)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))

    paper = get_generated_paper(paper_id)
    if not paper:
        raise HTTPException(status_code=404, detail="Paper not found")
    lock = check_time_lock_access(paper)
    if not lock["unlocked"]:
        raise HTTPException(status_code=403, detail=lock["reason"])

    opts = ExportOptions(
        layout=layout,
        variant=variant,
        watermark_user_id=user_id,
        watermark_user_name=user_name,
        watermark_device=device,
        pdf_password=pdf_password,
    )
    append_audit_log(
        actor_id=user_id,
        actor_name=user_name,
        actor_role=actor_role,
        action="export_key" if "answer_key" in format else "export_paper",
        target_type="paper",
        target_id=paper.id,
        details={"format": format, "variant": variant, "layout": layout},
    )
    if format == "pdf":
        data, wm_id = export_paper_pdf(paper, opts)
        return Response(
            content=data,
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="{paper.id}.pdf"', "X-Watermark-Id": wm_id},
        )
    if format == "docx":
        data = export_paper_docx(paper, opts)
        return Response(
            content=data,
            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            headers={"Content-Disposition": f'attachment; filename="{paper.id}.docx"'},
        )
    if format == "answer_key_pdf":
        data, wm_id = export_answer_key_pdf(paper, opts)
        return Response(
            content=data,
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="{paper.id}-KEY.pdf"', "X-Watermark-Id": wm_id},
        )
    if format == "answer_key_docx":
        data = export_answer_key_docx(paper)
        return Response(
            content=data,
            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            headers={"Content-Disposition": f'attachment; filename="{paper.id}-KEY.docx"'},
        )
    if format == "omr_pdf":
        data = export_omr_sheet_pdf(paper)
        return Response(
            content=data,
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="{paper.id}-OMR.pdf"'},
        )
    html_str = export_self_contained_html_quiz(paper)
    return HTMLResponse(
        content=html_str,
        headers={"Content-Disposition": f'attachment; filename="{paper.id}-quiz.html"'},
    )


@router.post("/verify-watermark")
async def api_verify_watermark(file: UploadFile = File(...)) -> dict[str, Any]:
    raw = await file.read()
    if len(raw) > 15 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="PDF file too large.")
    return verify_pdf_watermark(raw)
