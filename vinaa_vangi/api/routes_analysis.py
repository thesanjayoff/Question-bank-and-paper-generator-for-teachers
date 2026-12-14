"""Post-exam Item Analysis & DPDP-compliant student score/response analytics API routes."""

from __future__ import annotations

import csv
import io
import random
from typing import Any, Optional

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel

from vinaa_vangi.api.routes_blueprints import get_generated_paper
from vinaa_vangi.services.item_analysis import (
    analyze_exam_responses,
    build_items_meta_from_paper,
    delete_item_analysis_run,
    get_item_analysis_run,
    list_item_analysis_runs,
    parse_student_responses_csv,
    purge_expired_item_analysis_runs,
)
from vinaa_vangi.services.security import append_audit_log, require_permission

router = APIRouter(prefix="/api/analysis", tags=["item-analysis"])


class ItemAnalysisJsonRequest(BaseModel):
    title: str = "Term Assessment Item Analysis"
    subject: str = "Mathematics"
    grade: str = "Class 9"
    paper_id: Optional[str] = None
    items_meta: list[dict[str, Any]] = []
    student_rows: list[dict[str, Any]]
    calibrate_bank: bool = True
    actor_id: str = "exam-1"
    actor_role: str = "exam_cell"


@router.get("/runs")
def api_list_runs() -> dict[str, Any]:
    return {"items": list_item_analysis_runs()}


@router.get("/runs/{run_id}")
def api_get_run(run_id: str) -> dict[str, Any]:
    run = get_item_analysis_run(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Item analysis run not found")
    return run


@router.delete("/runs/{run_id}")
def api_delete_run(run_id: str, actor_role: str = "exam_cell") -> dict[str, Any]:
    try:
        require_permission(actor_role, "analysis:run")
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    deleted = delete_item_analysis_run(run_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Item analysis run not found")
    return {"deleted": True, "run_id": run_id}


@router.post("/purge-expired")
def api_purge_expired(actor_role: str = "exam_cell") -> dict[str, Any]:
    try:
        require_permission(actor_role, "analysis:run")
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    purged = purge_expired_item_analysis_runs()
    return {"purged_count": purged}


@router.get("/sample-csv")
def api_sample_csv(paper_id: Optional[str] = None) -> Response:
    """Generate a realistic anonymized sample CSV for quick teacher testing."""
    rng = random.Random(2026)
    buf = io.StringIO()
    writer = csv.writer(buf)

    if paper_id:
        paper = get_generated_paper(paper_id)
        if not paper:
            raise HTTPException(status_code=404, detail="Paper not found")
        meta = build_items_meta_from_paper(paper)
        writer.writerow(["roll_id"] + [m["col"] for m in meta])
        for i in range(1, 31):
            ability = 0.25 + (i / 35.0) * 0.65
            row = [f"ROLL-{i:03d}"]
            for m in meta:
                if len(str(m["correct_key"])) == 1 and str(m["correct_key"]).upper() in ("A", "B", "C", "D"):
                    corr = str(m["correct_key"]).upper()
                    if rng.random() < ability:
                        row.append(corr)
                    else:
                        row.append(rng.choice(["A", "B", "C", "D"]))
                else:
                    max_m = float(m["max_marks"])
                    score = round(max_m * (1.0 if rng.random() < ability else rng.choice([0.0, 0.5])), 1)
                    row.append(str(score))
            writer.writerow(row)
    else:
        writer.writerow(["roll_id", "Q1", "Q2", "Q3", "Q4", "Q5"])
        keys = ["A", "B", "C", "D", "A"]
        for i in range(1, 31):
            ability = 0.25 + (i / 35.0) * 0.65
            row = [f"ROLL-{i:03d}"]
            for k in keys:
                row.append(k if rng.random() < ability else rng.choice(["A", "B", "C", "D"]))
            writer.writerow(row)

    return Response(
        content=buf.getvalue().encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="sample-item-analysis.csv"'},
    )


@router.post("/run")
def api_run_analysis(req: ItemAnalysisJsonRequest) -> dict[str, Any]:
    try:
        require_permission(req.actor_role, "analysis:run")
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))

    items_meta = req.items_meta
    if req.paper_id and not items_meta:
        paper = get_generated_paper(req.paper_id)
        if not paper:
            raise HTTPException(status_code=404, detail="Paper not found")
        items_meta = build_items_meta_from_paper(paper)

    try:
        report = analyze_exam_responses(
            title=req.title,
            subject=req.subject,
            grade=req.grade,
            items_meta=items_meta,
            student_rows=req.student_rows,
            paper_id=req.paper_id,
            created_by=req.actor_id,
            calibrate_bank=req.calibrate_bank,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    append_audit_log(
        actor_id=req.actor_id,
        actor_name=req.actor_id,
        actor_role=req.actor_role,
        action="run_item_analysis",
        target_type="item_analysis",
        target_id=report["run_id"],
        details={"sample_size": report["sample_size"], "paper_id": req.paper_id},
    )
    return report


@router.post("/run-csv")
async def api_run_analysis_csv(
    title: str = Form("Post-Exam CSV Analysis"),
    subject: str = Form("Mathematics"),
    grade: str = Form("Class 9"),
    paper_id: Optional[str] = Form(None),
    answer_keys_csv: str = Form(""),
    calibrate_bank: bool = Form(True),
    actor_id: str = Form("exam-1"),
    actor_role: str = Form("exam_cell"),
    file: UploadFile = File(...),
) -> dict[str, Any]:
    try:
        require_permission(actor_role, "analysis:run")
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))

    raw = await file.read()
    try:
        parsed = parse_student_responses_csv(raw)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    items_meta: list[dict[str, Any]] = []
    if paper_id:
        paper = get_generated_paper(paper_id)
        if not paper:
            raise HTTPException(status_code=404, detail="Paper not found")
        meta_by_col = {m["col"]: m for m in build_items_meta_from_paper(paper)}
        for col in parsed["item_columns"]:
            items_meta.append(meta_by_col.get(col, {"col": col, "max_marks": 1.0, "correct_key": ""}))
    else:
        keys = [k.strip() for k in answer_keys_csv.split(",")] if answer_keys_csv.strip() else []
        for idx, col in enumerate(parsed["item_columns"]):
            k = keys[idx] if idx < len(keys) else ""
            items_meta.append(
                {
                    "col": col,
                    "max_marks": 1.0,
                    "correct_key": k,
                    "option_keys": ["A", "B", "C", "D"] if len(k) == 1 and k.upper() in ("A", "B", "C", "D") else [],
                }
            )

    try:
        report = analyze_exam_responses(
            title=title,
            subject=subject,
            grade=grade,
            items_meta=items_meta,
            student_rows=parsed["student_rows"],
            paper_id=paper_id,
            created_by=actor_id,
            calibrate_bank=calibrate_bank,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    report["dropped_pii_columns"] = parsed["dropped_pii_columns"]
    return report
