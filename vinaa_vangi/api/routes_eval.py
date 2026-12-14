"""Optional AI Draft Helper & Offline Evaluation Harness API routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from vinaa_vangi.models.question import CognitiveLevel, DifficultyLevel
from vinaa_vangi.services.ai_and_eval import generate_ai_draft_question, run_evaluation_harness

router = APIRouter(prefix="/api", tags=["ai-eval"])


class AiDraftRequest(BaseModel):
    subject: str = "Mathematics"
    grade: str = "Class 9"
    chapter: str = "Algebra"
    topic: str = "Polynomials"
    cognitive_level: CognitiveLevel = CognitiveLevel.APPLY
    difficulty: DifficultyLevel = DifficultyLevel.MEDIUM
    marks: float = 1.0
    author_id: str = "teacher-1"
    author_name: str = "Teacher"


@router.post("/ai/draft-question")
def api_ai_draft(req: AiDraftRequest) -> dict[str, Any]:
    try:
        return generate_ai_draft_question(
            subject=req.subject,
            grade=req.grade,
            chapter=req.chapter,
            topic=req.topic,
            cognitive_level=req.cognitive_level,
            difficulty=req.difficulty,
            marks=req.marks,
            author_id=req.author_id,
            author_name=req.author_name,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"AI provider error: {exc}")


@router.get("/eval/run")
def api_run_eval() -> dict[str, Any]:
    return run_evaluation_harness()
