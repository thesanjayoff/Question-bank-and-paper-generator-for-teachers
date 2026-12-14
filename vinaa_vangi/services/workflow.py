"""Review workflow, named reviewers, comments, two-reviewer rules, and bulk tagging."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from vinaa_vangi.database import db_session
from vinaa_vangi.models.question import QuestionRecord, ReviewStatus
from vinaa_vangi.services.question_store import get_question, save_question_record


class WorkflowError(ValueError):
    """Raised when a review transition violates policy."""


def add_comment(
    question_id: str,
    user_id: str,
    user_name: str,
    body: str,
    comment_type: str = "comment",
    db_path: Optional[Path] = None,
) -> dict[str, Any]:
    now = datetime.now(timezone.utc).isoformat()
    with db_session(db_path) as conn:
        conn.execute(
            """
            INSERT INTO question_comments (question_id, user_id, user_name, comment_type, body, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (question_id, user_id, user_name, comment_type, body.strip(), now),
        )
    return {
        "question_id": question_id,
        "user_id": user_id,
        "user_name": user_name,
        "comment_type": comment_type,
        "body": body.strip(),
        "created_at": now,
    }


def list_comments(question_id: str, db_path: Optional[Path] = None) -> list[dict[str, Any]]:
    with db_session(db_path) as conn:
        rows = conn.execute(
            "SELECT id, question_id, user_id, user_name, comment_type, body, created_at FROM question_comments WHERE question_id = ? ORDER BY id ASC",
            (question_id,),
        ).fetchall()
        return [dict(r) for r in rows]


def transition_review_status(
    question_id: str,
    target_status: ReviewStatus,
    actor_id: str,
    actor_name: str,
    actor_role: str = "reviewer",
    comment: str = "",
    require_second_reviewer: bool = False,
    db_path: Optional[Path] = None,
) -> QuestionRecord:
    q = get_question(question_id, db_path=db_path)
    if not q:
        raise WorkflowError("Question not found.")

    if target_status == ReviewStatus.APPROVED:
        if actor_role not in ("reviewer", "exam_cell", "admin"):
            raise WorkflowError("Only reviewer/HOD, exam cell, or admin can approve questions.")
        if q.author_id == actor_id and actor_role != "admin":
            raise WorkflowError("Author cannot self-approve their own question.")
        if q.ai_generated and q.author_id == actor_id:
            raise WorkflowError("AI-generated drafts require independent teacher review before approval.")
        if require_second_reviewer:
            if not q.reviewer_id:
                q.reviewer_id = actor_id
                q.reviewer_name = actor_name
                q.status = ReviewStatus.IN_REVIEW
                q.version += 1
                q.updated_at = datetime.now(timezone.utc).isoformat()
                save_question_record(
                    q,
                    edited_by=actor_name,
                    change_summary="First reviewer sign-off (awaiting second reviewer)",
                    db_path=db_path,
                )
                if comment:
                    add_comment(question_id, actor_id, actor_name, comment, "approval_note", db_path=db_path)
                return q
            if q.reviewer_id == actor_id:
                raise WorkflowError("Second reviewer must be a different person from the first reviewer.")
            q.second_reviewer_id = actor_id
            q.second_reviewer_name = actor_name
        else:
            q.reviewer_id = q.reviewer_id or actor_id
            q.reviewer_name = q.reviewer_name or actor_name

    elif target_status == ReviewStatus.IN_REVIEW:
        if q.status == ReviewStatus.RETIRED:
            raise WorkflowError("Retired questions must be moved back to draft before review.")

    q.status = target_status
    q.version += 1
    q.updated_at = datetime.now(timezone.utc).isoformat()
    save_question_record(
        q,
        edited_by=actor_name,
        change_summary=f"Status changed to {target_status.value}",
        db_path=db_path,
    )
    if comment:
        add_comment(question_id, actor_id, actor_name, comment, "review", db_path=db_path)
    return q


def contribute_to_school_bank(
    question_id: str,
    actor_id: str,
    actor_name: str,
    db_path: Optional[Path] = None,
) -> QuestionRecord:
    q = get_question(question_id, db_path=db_path)
    if not q:
        raise WorkflowError("Question not found.")
    q.bank_scope = "school"
    q.status = ReviewStatus.IN_REVIEW
    q.version += 1
    q.updated_at = datetime.now(timezone.utc).isoformat()
    save_question_record(
        q,
        edited_by=actor_name,
        change_summary="Contributed from personal bank to school review queue",
        db_path=db_path,
    )
    add_comment(
        question_id,
        actor_id,
        actor_name,
        "Submitted from personal teacher bank to school shared bank for review.",
        "submission",
        db_path=db_path,
    )
    return q


def bulk_edit_tags(
    question_ids: list[str],
    subject: Optional[str] = None,
    chapter: Optional[str] = None,
    topic: Optional[str] = None,
    cognitive_level: Optional[str] = None,
    difficulty: Optional[str] = None,
    add_tags: Optional[list[str]] = None,
    editor_name: str = "HOD",
    db_path: Optional[Path] = None,
) -> int:
    updated_count = 0
    for qid in question_ids:
        q = get_question(qid, db_path=db_path)
        if not q:
            continue
        if subject:
            q.subject = subject
        if chapter:
            q.chapter = chapter
        if topic:
            q.topic = topic
        if cognitive_level:
            q.cognitive_level = cognitive_level  # type: ignore[assignment]
        if difficulty:
            q.difficulty = difficulty  # type: ignore[assignment]
        if add_tags:
            merged = list(dict.fromkeys([*q.free_tags, *[t.strip() for t in add_tags if t.strip()]]))
            q.free_tags = merged
        q.version += 1
        q.updated_at = datetime.now(timezone.utc).isoformat()
        save_question_record(q, edited_by=editor_name, change_summary="Bulk tag update", db_path=db_path)
        updated_count += 1
    return updated_count
