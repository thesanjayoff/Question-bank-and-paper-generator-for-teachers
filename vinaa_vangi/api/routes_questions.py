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
from vinaa_vangi.services.math_verifier import verify_symbolic_answer
from vinaa_vangi.services.question_store import (
    create_question,
    duplicate_and_adapt,
    get_question,
    get_question_versions,
    list_questions,
    update_question,
)

router = APIRouter(prefix="/api", tags=["questions"])


class MathVerifyRequest(BaseModel):
    math_expression: str = ""
    claimed_answer: str = ""
    numerical_spec: Optional[NumericalSpec] = None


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
