"""Question repository operations: encrypted persistence, version snapshots, and SymPy verification."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from vinaa_vangi.database import db_session, decrypt_text, encrypt_text
from vinaa_vangi.models.question import (
    QuestionCreate,
    QuestionRecord,
    QuestionUpdate,
    ReviewStatus,
)
from vinaa_vangi.services.math_verifier import verify_symbolic_answer


def _build_search_text(q: QuestionRecord) -> str:
    parts = [
        q.id,
        q.stem.en,
        q.stem.ta,
        q.passage.en,
        q.passage.ta,
        q.subject,
        q.grade,
        q.board,
        q.unit,
        q.chapter,
        q.topic,
        q.learning_outcome,
        q.correct_answer.en,
        q.correct_answer.ta,
        " ".join(q.free_tags),
        " ".join(o.en + " " + o.ta for o in q.options),
    ]
    return " ".join(p for p in parts if p).lower()


def _record_from_row(row: Any) -> QuestionRecord:
    raw_json = decrypt_text(row["payload_enc"])
    return QuestionRecord.model_validate_json(raw_json)


def create_question(
    payload: QuestionCreate,
    author_id: str = "teacher-1",
    author_name: str = "Anitha R.",
    status: ReviewStatus = ReviewStatus.DRAFT,
    db_path: Optional[Path] = None,
    question_id: Optional[str] = None,
) -> QuestionRecord:
    qid = question_id or f"Q-{uuid.uuid4().hex[:8].upper()}"
    now = datetime.now(timezone.utc).isoformat()
    sym_check = verify_symbolic_answer(
        math_expression=payload.math_expression,
        claimed_answer=payload.correct_answer.en or payload.correct_answer.ta,
        numerical_spec=payload.numerical_spec,
    )
    record = QuestionRecord(
        **payload.model_dump(),
        id=qid,
        status=ReviewStatus.DRAFT if payload.ai_generated else status,
        author_id=author_id,
        author_name=author_name,
        symbolic_check=sym_check,
        version=1,
        created_at=now,
        updated_at=now,
    )
    enc = encrypt_text(record.model_dump_json())
    search_text = _build_search_text(record)
    with db_session(db_path) as conn:
        conn.execute(
            """
            INSERT INTO questions (
                id, subject, grade, board, unit, chapter, topic,
                question_type, cognitive_level, difficulty, marks,
                language, status, bank_scope, department, author_id,
                reviewer_id, second_reviewer_id, frozen_due_to_leak,
                version, search_text, payload_enc, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                record.id,
                record.subject,
                record.grade,
                record.board,
                record.unit,
                record.chapter,
                record.topic,
                record.question_type.value,
                record.cognitive_level.value,
                record.difficulty.value,
                float(record.marks),
                record.language,
                record.status.value,
                record.bank_scope,
                record.department,
                record.author_id,
                record.reviewer_id,
                record.second_reviewer_id,
                1 if record.frozen_due_to_leak else 0,
                record.version,
                search_text,
                enc,
                record.created_at,
                record.updated_at,
            ),
        )
        conn.execute(
            """
            INSERT INTO question_versions (question_id, version, edited_by, change_summary, payload_enc, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (record.id, 1, author_name, "Initial creation", enc, now),
        )
    return record


def get_question(question_id: str, db_path: Optional[Path] = None) -> Optional[QuestionRecord]:
    with db_session(db_path) as conn:
        row = conn.execute("SELECT payload_enc FROM questions WHERE id = ?", (question_id,)).fetchone()
        if not row:
            return None
        return _record_from_row(row)


def list_questions(
    status: Optional[str] = None,
    subject: Optional[str] = None,
    grade: Optional[str] = None,
    chapter: Optional[str] = None,
    cognitive_level: Optional[str] = None,
    difficulty: Optional[str] = None,
    question_type: Optional[str] = None,
    bank_scope: Optional[str] = None,
    q: Optional[str] = None,
    limit: int = 500,
    offset: int = 0,
    db_path: Optional[Path] = None,
) -> list[QuestionRecord]:
    clauses = []
    params: list[Any] = []
    for col, val in [
        ("status", status),
        ("subject", subject),
        ("grade", grade),
        ("chapter", chapter),
        ("cognitive_level", cognitive_level),
        ("difficulty", difficulty),
        ("question_type", question_type),
        ("bank_scope", bank_scope),
    ]:
        if val and val != "all":
            clauses.append(f"{col} = ?")
            params.append(val)
    if q and q.strip():
        for token in q.strip().lower().split():
            clauses.append("search_text LIKE ?")
            params.append(f"%{token}%")

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    sql = f"SELECT payload_enc FROM questions {where_sql} ORDER BY updated_at DESC, id ASC LIMIT ? OFFSET ?"
    params.extend([limit, offset])

    with db_session(db_path) as conn:
        rows = conn.execute(sql, params).fetchall()
        return [_record_from_row(r) for r in rows]


def update_question(
    question_id: str,
    patch: QuestionUpdate,
    editor_name: str = "Anitha R.",
    db_path: Optional[Path] = None,
) -> Optional[QuestionRecord]:
    existing = get_question(question_id, db_path=db_path)
    if not existing:
        return None
    data = existing.model_dump()
    patch_data = patch.model_dump(exclude_unset=True, exclude={"change_summary"})
    for k, v in patch_data.items():
        if v is not None:
            data[k] = v
    now = datetime.now(timezone.utc).isoformat()
    data["version"] = existing.version + 1
    data["updated_at"] = now

    updated = QuestionRecord.model_validate(data)
    updated.symbolic_check = verify_symbolic_answer(
        math_expression=updated.math_expression,
        claimed_answer=updated.correct_answer.en or updated.correct_answer.ta,
        numerical_spec=updated.numerical_spec,
    )
    save_question_record(updated, edited_by=editor_name, change_summary=patch.change_summary, db_path=db_path)
    return updated


def save_question_record(
    record: QuestionRecord,
    edited_by: str = "System",
    change_summary: str = "Saved update",
    record_version: bool = True,
    db_path: Optional[Path] = None,
) -> QuestionRecord:
    enc = encrypt_text(record.model_dump_json())
    search_text = _build_search_text(record)
    with db_session(db_path) as conn:
        conn.execute(
            """
            UPDATE questions SET
                subject = ?, grade = ?, board = ?, unit = ?, chapter = ?, topic = ?,
                question_type = ?, cognitive_level = ?, difficulty = ?, marks = ?,
                language = ?, status = ?, bank_scope = ?, department = ?,
                reviewer_id = ?, second_reviewer_id = ?, frozen_due_to_leak = ?,
                version = ?, search_text = ?, payload_enc = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                record.subject,
                record.grade,
                record.board,
                record.unit,
                record.chapter,
                record.topic,
                record.question_type.value,
                record.cognitive_level.value,
                record.difficulty.value,
                float(record.marks),
                record.language,
                record.status.value,
                record.bank_scope,
                record.department,
                record.reviewer_id,
                record.second_reviewer_id,
                1 if record.frozen_due_to_leak else 0,
                record.version,
                search_text,
                enc,
                record.updated_at,
                record.id,
            ),
        )
        if record_version:
            conn.execute(
                """
                INSERT INTO question_versions (question_id, version, edited_by, change_summary, payload_enc, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (record.id, record.version, edited_by, change_summary, enc, record.updated_at),
            )
    return record


def get_question_versions(question_id: str, db_path: Optional[Path] = None) -> list[dict[str, Any]]:
    with db_session(db_path) as conn:
        rows = conn.execute(
            "SELECT version, edited_by, change_summary, payload_enc, created_at FROM question_versions WHERE question_id = ? ORDER BY version DESC",
            (question_id,),
        ).fetchall()
        out = []
        for r in rows:
            out.append(
                {
                    "version": r["version"],
                    "edited_by": r["edited_by"],
                    "change_summary": r["change_summary"],
                    "created_at": r["created_at"],
                    "snapshot": json.loads(decrypt_text(r["payload_enc"])),
                }
            )
        return out


def duplicate_and_adapt(
    question_id: str,
    author_id: str = "teacher-1",
    author_name: str = "Anitha R.",
    db_path: Optional[Path] = None,
) -> Optional[QuestionRecord]:
    orig = get_question(question_id, db_path=db_path)
    if not orig:
        return None
    data = orig.model_dump()
    for strip_k in [
        "id",
        "status",
        "author_id",
        "author_name",
        "reviewer_id",
        "reviewer_name",
        "second_reviewer_id",
        "second_reviewer_name",
        "symbolic_check",
        "usage_history",
        "empirical_stats",
        "linked_duplicate_ids",
        "frozen_due_to_leak",
        "version",
        "created_at",
        "updated_at",
    ]:
        data.pop(strip_k, None)
    data["stem"]["en"] = f"{data['stem']['en']} (Adapted)" if data["stem"]["en"] else ""
    data["stem"]["ta"] = f"{data['stem']['ta']} (மாற்றியமைக்கப்பட்டது)" if data["stem"]["ta"] else ""
    data["source_type"] = "adapted"
    data["source_detail"] = f"Adapted from {orig.id}"
    return create_question(
        QuestionCreate.model_validate(data),
        author_id=author_id,
        author_name=author_name,
        status=ReviewStatus.DRAFT,
        db_path=db_path,
    )
