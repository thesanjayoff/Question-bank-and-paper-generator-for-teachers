"""Security, RBAC, 2FA, tamper-evident audit log, time-lock, leak response, and backup routes."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import APIRouter, File, HTTPException, Query, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel

from vinaa_vangi.config import settings
from vinaa_vangi.database import db_session
from vinaa_vangi.models.paper import GeneratedPaper
from vinaa_vangi.services.blueprint_store import get_blueprint
from vinaa_vangi.services.paper_solver import solve_paper
from vinaa_vangi.services.question_store import list_questions
from vinaa_vangi.services.security import (
    append_audit_log,
    approve_paper_separation_of_duties,
    authenticate_user,
    check_time_lock_access,
    consume_one_time_share_token,
    create_one_time_share_token,
    export_encrypted_backup,
    list_audit_logs_and_alerts,
    mark_paper_compromised_and_rotate,
    require_permission,
    restore_encrypted_backup,
    verify_audit_chain,
)
from vinaa_vangi.api.routes_blueprints import get_generated_paper, save_generated_paper

router = APIRouter(prefix="/api", tags=["security"])


class LoginRequest(BaseModel):
    username: str
    password: str
    totp_code: str = ""


class ApprovePaperRequest(BaseModel):
    actor_id: str = "reviewer-1"
    actor_name: str = "Dr. Kavitha S. (HOD)"
    actor_role: str = "reviewer"


class TimeLockRequest(BaseModel):
    release_at: Optional[str] = None
    actor_id: str = "exam-1"
    actor_name: str = "Meena K. (Exam Cell)"
    actor_role: str = "exam_cell"


class ShareLinkRequest(BaseModel):
    resource_kind: str = "pdf"
    ttl_seconds: int = 600
    actor_id: str = "exam-1"
    actor_role: str = "exam_cell"


class CompromiseRequest(BaseModel):
    actor_id: str = "exam-1"
    actor_name: str = "Meena K. (Exam Cell)"
    actor_role: str = "exam_cell"


@router.post("/security/login")
def api_login(req: LoginRequest) -> dict[str, Any]:
    try:
        return authenticate_user(req.username, req.password, totp_code=req.totp_code)
    except PermissionError as exc:
        raise HTTPException(status_code=401, detail=str(exc))


@router.get("/security/users")
def api_list_users() -> dict[str, Any]:
    with db_session() as conn:
        rows = conn.execute(
            "SELECT id, username, display_name, role, department, totp_enabled FROM users ORDER BY role, username"
        ).fetchall()
        return {"items": [dict(r) for r in rows]}


@router.get("/security/audit")
def api_audit_logs(limit: int = Query(100, ge=1, le=500), actor_role: str = "exam_cell") -> dict[str, Any]:
    try:
        require_permission(actor_role, "audit:read")
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    return list_audit_logs_and_alerts(limit=limit)


@router.get("/security/audit/verify")
def api_verify_audit() -> dict[str, Any]:
    return verify_audit_chain()


@router.post("/papers/{paper_id}/approve")
def api_approve_paper(paper_id: str, req: ApprovePaperRequest) -> dict[str, Any]:
    paper = get_generated_paper(paper_id)
    if not paper:
        raise HTTPException(status_code=404, detail="Paper not found")
    try:
        updated = approve_paper_separation_of_duties(
            paper,
            actor_id=req.actor_id,
            actor_name=req.actor_name,
            actor_role=req.actor_role,
            require_two_person=settings.require_second_reviewer_for_papers,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    save_generated_paper(updated)
    append_audit_log(
        actor_id=req.actor_id,
        actor_name=req.actor_name,
        actor_role=req.actor_role,
        action="approve_paper",
        target_type="paper",
        target_id=paper_id,
        details={"status": updated.status, "approver_count": len(updated.approvers)},
    )
    return {"paper": updated.model_dump()}


@router.post("/papers/{paper_id}/time-lock")
def api_set_time_lock(paper_id: str, req: TimeLockRequest) -> dict[str, Any]:
    try:
        require_permission(req.actor_role, "paper:lock")
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    paper = get_generated_paper(paper_id)
    if not paper:
        raise HTTPException(status_code=404, detail="Paper not found")
    paper.release_at = req.release_at
    paper.updated_at = datetime.now(timezone.utc).isoformat()
    save_generated_paper(paper)
    append_audit_log(
        actor_id=req.actor_id,
        actor_name=req.actor_name,
        actor_role=req.actor_role,
        action="set_time_lock",
        target_type="paper",
        target_id=paper_id,
        details={"release_at": req.release_at},
    )
    return {"paper": paper.model_dump(), "lock_status": check_time_lock_access(paper)}


@router.get("/papers/{paper_id}/lock-status")
def api_lock_status(paper_id: str) -> dict[str, Any]:
    paper = get_generated_paper(paper_id)
    if not paper:
        raise HTTPException(status_code=404, detail="Paper not found")
    return check_time_lock_access(paper)


@router.post("/papers/{paper_id}/share-link")
def api_create_share_link(paper_id: str, req: ShareLinkRequest) -> dict[str, Any]:
    try:
        require_permission(req.actor_role, "paper:export")
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    paper = get_generated_paper(paper_id)
    if not paper:
        raise HTTPException(status_code=404, detail="Paper not found")
    if paper.compromised:
        raise HTTPException(status_code=403, detail="Cannot create share link for a compromised paper.")
    token_info = create_one_time_share_token(
        paper_id=paper_id,
        resource_kind=req.resource_kind,
        created_by=req.actor_id,
        ttl_seconds=req.ttl_seconds,
    )
    append_audit_log(
        actor_id=req.actor_id,
        actor_name=req.actor_id,
        actor_role=req.actor_role,
        action="create_share_link",
        target_type="paper",
        target_id=paper_id,
        details={"resource_kind": req.resource_kind, "expires_at": token_info["expires_at"]},
    )
    return token_info


@router.get("/security/share/{token}")
def api_consume_share_link(token: str) -> dict[str, Any]:
    try:
        info = consume_one_time_share_token(token)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    paper = get_generated_paper(info["paper_id"])
    if not paper:
        raise HTTPException(status_code=404, detail="Paper not found")
    lock = check_time_lock_access(paper)
    if not lock["unlocked"]:
        raise HTTPException(status_code=403, detail=lock["reason"])
    return {"valid": True, "resource_kind": info["resource_kind"], "paper": paper.model_dump()}


@router.post("/papers/{paper_id}/compromise")
def api_compromise_paper(paper_id: str, req: CompromiseRequest) -> dict[str, Any]:
    paper = get_generated_paper(paper_id)
    if not paper:
        raise HTTPException(status_code=404, detail="Paper not found")
    try:
        res = mark_paper_compromised_and_rotate(
            paper,
            actor_id=req.actor_id,
            actor_name=req.actor_name,
            actor_role=req.actor_role,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    alt_res = res.get("alternate_paper_result")
    if alt_res and alt_res.get("feasible") and alt_res.get("paper"):
        alt_paper = alt_res["paper"]
        if isinstance(alt_paper, GeneratedPaper):
            save_generated_paper(alt_paper)
            res["alternate_paper_result"]["paper"] = alt_paper.model_dump()
    return res


@router.get("/security/backup")
def api_export_backup(actor_role: str = "admin") -> Response:
    try:
        require_permission(actor_role, "security:backup")
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    blob = export_encrypted_backup()
    append_audit_log(
        actor_id="admin",
        actor_name="Admin",
        actor_role=actor_role,
        action="export_backup",
        target_type="database",
        target_id="full_snapshot",
    )
    return Response(
        content=blob,
        media_type="application/octet-stream",
        headers={"Content-Disposition": 'attachment; filename="vinaa-vangi-backup.enc"'},
    )


@router.post("/security/restore")
async def api_restore_backup(actor_role: str = "admin", file: UploadFile = File(...)) -> dict[str, Any]:
    try:
        require_permission(actor_role, "security:backup")
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    raw = await file.read()
    try:
        counts = restore_encrypted_backup(raw)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Backup restore failed: {exc}")
    return {"restored": counts}
