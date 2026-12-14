"""Bank Import & Export API routes (CSV, Excel, Word DOCX, Moodle XML, GIFT, QTI 2.1/3.0)."""

from __future__ import annotations

from typing import Any, Literal, Optional

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel

from vinaa_vangi.models.question import QuestionCreate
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
from vinaa_vangi.services.question_store import create_question, list_questions

router = APIRouter(prefix="/api/io", tags=["import-export"])


class CommitImportRequest(BaseModel):
    items: list[QuestionCreate]
    author_id: str = "teacher-1"
    author_name: str = "Teacher"
    copyright_confirmed: bool = False


@router.get("/export")
def api_export_bank(
    format: Literal["csv", "xlsx", "moodle_xml", "gift", "qti21", "qti30"] = "csv",
    subject: Optional[str] = None,
    status: Optional[str] = None,
) -> Response:
    qs = list_questions(subject=subject, status=status, limit=2000)
    if format == "csv":
        return Response(
            content=export_questions_csv(qs),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="vinaa-vangi-bank.csv"'},
        )
    if format == "xlsx":
        return Response(
            content=export_questions_xlsx(qs),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": 'attachment; filename="vinaa-vangi-bank.xlsx"'},
        )
    if format == "moodle_xml":
        return Response(
            content=export_moodle_xml(qs),
            media_type="application/xml",
            headers={"Content-Disposition": 'attachment; filename="vinaa-vangi-moodle.xml"'},
        )
    if format == "gift":
        return Response(
            content=export_gift(qs).encode("utf-8"),
            media_type="text/plain; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="vinaa-vangi.gift.txt"'},
        )
    ver = "2.1" if format == "qti21" else "3.0"
    return Response(
        content=export_qti_package(qs, version=ver),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="vinaa-vangi-qti-{ver}.zip"'},
    )


@router.post("/import/preview")
async def api_import_preview(
    format: Literal["csv", "xlsx", "docx", "moodle_xml", "gift", "qti"] = Form(...),
    subject: str = Form("Mathematics"),
    grade: str = Form("Class 9"),
    file: UploadFile = File(...),
) -> dict[str, Any]:
    raw = await file.read()
    try:
        if format == "csv":
            out = parse_csv_import(raw)
            return {"format": format, "copyright_reminder": True, **out}
        if format == "xlsx":
            out = parse_xlsx_import(raw)
            return {"format": format, "copyright_reminder": True, **out}
        if format == "docx":
            return {"format": format, "copyright_reminder": True, "parsed": parse_docx_import(raw, subject, grade)}
        if format == "moodle_xml":
            return {"format": format, "copyright_reminder": True, "parsed": parse_moodle_xml_import(raw)}
        if format == "gift":
            return {"format": format, "copyright_reminder": True, "parsed": parse_gift_import(raw.decode("utf-8", errors="replace"))}
        return {"format": format, "copyright_reminder": True, "parsed": parse_qti_import(raw)}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Safe import rejected file: {exc}")


@router.post("/import/commit")
def api_import_commit(req: CommitImportRequest) -> dict[str, Any]:
    if not req.copyright_confirmed:
        raise HTTPException(
            status_code=400,
            detail="Teacher copyright responsibility confirmation is required before saving imported questions.",
        )
    saved_ids = []
    for item in req.items:
        item.teacher_copyright_confirmed = True
        rec = create_question(item, author_id=req.author_id, author_name=req.author_name)
        saved_ids.append(rec.id)
    return {"imported_count": len(saved_ids), "question_ids": saved_ids}
