"""Question bank API routes: CRUD, bilingual search, SymPy verification, versions, vocabularies."""

from __future__ import annotations

import json
from typing import Any, Optional

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from vinaa_vangi.database import db_session
from vinaa_vangi.models.question import (
    NumericalSpec,
    QuestionCreate,
    QuestionUpdate,
    ReviewStatus,
)
from vinaa_vangi.services.duplicates import (
    find_duplicates_for_question,
    resolve_duplicate,
    scan_bank_duplicates,
)
from vinaa_vangi.services.math_verifier import verify_symbolic_answer
from vinaa_vangi.services.quality_checks import run_quality_checks
from vinaa_vangi.services.question_store import (
    create_question,
    duplicate_and_adapt,
    get_question,
    get_question_versions,
    list_questions,
    update_question,
)
from vinaa_vangi.services.workflow import (
    WorkflowError,
    add_comment,
    bulk_edit_tags,
    contribute_to_school_bank,
    list_comments,
    transition_review_status,
)

router = APIRouter(prefix="/api", tags=["questions"])


class MathVerifyRequest(BaseModel):
    math_expression: str = ""
    claimed_answer: str = ""
    numerical_spec: Optional[NumericalSpec] = None


class WorkflowTransitionRequest(BaseModel):
    target_status: ReviewStatus
    actor_id: str = "reviewer-1"
    actor_name: str = "Dr. Kavitha S. (HOD)"
    actor_role: str = "reviewer"
    comment: str = ""
    require_second_reviewer: bool = False


class CommentCreateRequest(BaseModel):
    user_id: str = "reviewer-1"
    user_name: str = "Dr. Kavitha S."
    comment_type: str = "comment"
    body: str


class BulkTagRequest(BaseModel):
    question_ids: list[str]
    subject: Optional[str] = None
    chapter: Optional[str] = None
    topic: Optional[str] = None
    cognitive_level: Optional[str] = None
    difficulty: Optional[str] = None
    add_tags: Optional[list[str]] = None
    editor_name: str = "HOD"


class DuplicateResolveRequest(BaseModel):
    primary_id: str
    duplicate_id: str
    action: str = "link"
    actor_name: str = "HOD"


@router.get("/duplicates/scan")
def api_scan_duplicates(threshold: float = 0.72, subject: Optional[str] = None) -> dict[str, Any]:
    return {"matches": scan_bank_duplicates(threshold=threshold, subject=subject)}


@router.post("/duplicates/resolve")
def api_resolve_duplicate(body: DuplicateResolveRequest) -> dict[str, Any]:
    try:
        return resolve_duplicate(
            body.primary_id,
            body.duplicate_id,
            action="merge" if body.action == "merge" else "link",
            actor_name=body.actor_name,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/questions/{question_id}/duplicates")
def api_question_duplicates(question_id: str, threshold: float = 0.62) -> dict[str, Any]:
    q = get_question(question_id)
    if not q:
        raise HTTPException(status_code=404, detail="Question not found")
    return {"matches": find_duplicates_for_question(q, threshold=threshold)}


@router.post("/questions/quality-check")
def api_quality_check(payload: QuestionCreate) -> dict[str, Any]:
    return run_quality_checks(payload)


@router.post("/questions/bulk-tags")
def api_bulk_tags(body: BulkTagRequest) -> dict[str, Any]:
    count = bulk_edit_tags(
        question_ids=body.question_ids,
        subject=body.subject,
        chapter=body.chapter,
        topic=body.topic,
        cognitive_level=body.cognitive_level,
        difficulty=body.difficulty,
        add_tags=body.add_tags,
        editor_name=body.editor_name,
    )
    return {"updated": count}


@router.post("/questions/{question_id}/workflow")
def api_workflow_transition(question_id: str, body: WorkflowTransitionRequest) -> dict[str, Any]:
    try:
        rec = transition_review_status(
            question_id=question_id,
            target_status=body.target_status,
            actor_id=body.actor_id,
            actor_name=body.actor_name,
            actor_role=body.actor_role,
            comment=body.comment,
            require_second_reviewer=body.require_second_reviewer,
        )
        return {"question": rec.model_dump()}
    except WorkflowError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/questions/{question_id}/contribute")
def api_contribute_question(question_id: str, actor_id: str = "teacher-1", actor_name: str = "Anitha R.") -> dict[str, Any]:
    try:
        rec = contribute_to_school_bank(question_id, actor_id=actor_id, actor_name=actor_name)
        return {"question": rec.model_dump()}
    except WorkflowError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/questions/{question_id}/comments")
def api_list_comments(question_id: str) -> dict[str, Any]:
    return {"comments": list_comments(question_id)}


@router.post("/questions/{question_id}/comments")
def api_add_comment(question_id: str, body: CommentCreateRequest) -> dict[str, Any]:
    return {"comment": add_comment(question_id, body.user_id, body.user_name, body.body, body.comment_type)}


@router.get("/questions")
def api_list_questions(
    status: Optional[str] = Query(default=None),
    subject: Optional[str] = Query(default=None),
    grade: Optional[str] = Query(default=None),
    chapter: Optional[str] = Query(default=None),
    cognitive_level: Optional[str] = Query(default=None),
    difficulty: Optional[str] = Query(default=None),
    question_type: Optional[str] = Query(default=None),
    bank_scope: Optional[str] = Query(default=None),
    q: Optional[str] = Query(default=None),
    limit: int = Query(default=500, ge=1, le=2000),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    items = list_questions(
        status=status,
        subject=subject,
        grade=grade,
        chapter=chapter,
        cognitive_level=cognitive_level,
        difficulty=difficulty,
        question_type=question_type,
        bank_scope=bank_scope,
        q=q,
        limit=limit,
        offset=offset,
    )
    with db_session() as conn:
        rows = conn.execute("SELECT status, COUNT(*) AS cnt FROM questions GROUP BY status").fetchall()
        counts = {r["status"]: r["cnt"] for r in rows}
    total = sum(counts.values())
    return {
        "items": [item.model_dump() for item in items],
        "counts": {
            "all": total,
            "approved": counts.get("approved", 0),
            "in_review": counts.get("in_review", 0),
            "draft": counts.get("draft", 0),
            "retired": counts.get("retired", 0),
        },
    }


@router.post("/questions")
def api_create_question(payload: QuestionCreate) -> dict[str, Any]:
    rec = create_question(payload, status=ReviewStatus.DRAFT)
    return {"question": rec.model_dump()}


@router.post("/questions/verify-math")
def api_verify_math(body: MathVerifyRequest) -> dict[str, Any]:
    res = verify_symbolic_answer(
        math_expression=body.math_expression,
        claimed_answer=body.claimed_answer,
        numerical_spec=body.numerical_spec,
    )
    return res.model_dump()


@router.get("/questions/{question_id}")
def api_get_question(question_id: str) -> dict[str, Any]:
    rec = get_question(question_id)
    if not rec:
        raise HTTPException(status_code=404, detail="Question not found")
    return {"question": rec.model_dump()}


@router.patch("/questions/{question_id}")
def api_update_question(question_id: str, patch: QuestionUpdate) -> dict[str, Any]:
    rec = update_question(question_id, patch)
    if not rec:
        raise HTTPException(status_code=404, detail="Question not found")
    return {"question": rec.model_dump()}


@router.post("/questions/{question_id}/duplicate")
def api_duplicate_question(question_id: str) -> dict[str, Any]:
    rec = duplicate_and_adapt(question_id)
    if not rec:
        raise HTTPException(status_code=404, detail="Question not found")
    return {"question": rec.model_dump()}


@router.get("/questions/{question_id}/versions")
def api_question_versions(question_id: str) -> dict[str, Any]:
    return {"versions": get_question_versions(question_id)}


@router.get("/vocabularies")
def api_get_vocabularies() -> dict[str, Any]:
    with db_session() as conn:
        row = conn.execute("SELECT payload_json FROM vocabularies WHERE key = 'school_default'").fetchone()
        if not row:
            return {"vocabulary": {}}
        return {"vocabulary": json.loads(row["payload_json"])}


@router.put("/vocabularies")
def api_update_vocabularies(payload: dict[str, Any]) -> dict[str, Any]:
    with db_session() as conn:
        conn.execute(
            """
            INSERT INTO vocabularies(key, payload_json, updated_at)
            VALUES ('school_default', ?, datetime('now'))
            ON CONFLICT(key) DO UPDATE SET payload_json = excluded.payload_json, updated_at = datetime('now')
            """,
            (json.dumps(payload, ensure_ascii=False),),
        )
    return {"vocabulary": payload}
