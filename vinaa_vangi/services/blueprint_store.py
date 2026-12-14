"""Blueprint (Table of Specification) repository, starter template loader, and gap analysis."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from vinaa_vangi.config import BASE_DIR
from vinaa_vangi.database import db_session
from vinaa_vangi.models.paper import BlueprintSpec
from vinaa_vangi.models.question import QuestionRecord, ReviewStatus
from vinaa_vangi.services.question_store import list_questions

BLUEPRINTS_DIR = BASE_DIR / "data" / "blueprints"


def seed_starter_blueprints_if_empty(db_path: Optional[Path] = None) -> int:
    with db_session(db_path) as conn:
        cnt = conn.execute("SELECT COUNT(*) AS c FROM blueprints").fetchone()["c"]
        if cnt > 0:
            return 0
    loaded = 0
    if BLUEPRINTS_DIR.exists():
        for path in sorted(BLUEPRINTS_DIR.glob("*.json")):
            data = json.loads(path.read_text(encoding="utf-8"))
            bp = BlueprintSpec.model_validate(data)
            save_blueprint(bp, created_by="System Template", db_path=db_path)
            loaded += 1
    return loaded


def save_blueprint(bp: BlueprintSpec, created_by: str = "exam-1", db_path: Optional[Path] = None) -> BlueprintSpec:
    now = datetime.now(timezone.utc).isoformat()
    if not bp.id:
        bp.id = f"bp-{uuid.uuid4().hex[:8]}"
    with db_session(db_path) as conn:
        conn.execute(
            """
            INSERT INTO blueprints (id, name, subject, grade, board, total_marks, payload_json, created_by, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                name = excluded.name,
                subject = excluded.subject,
                grade = excluded.grade,
                board = excluded.board,
                total_marks = excluded.total_marks,
                payload_json = excluded.payload_json,
                updated_at = excluded.updated_at
            """,
            (
                bp.id,
                bp.name,
                bp.subject,
                bp.grade,
                bp.board,
                float(bp.total_marks),
                bp.model_dump_json(),
                created_by,
                now,
                now,
            ),
        )
    return bp


def list_blueprints(db_path: Optional[Path] = None) -> list[BlueprintSpec]:
    with db_session(db_path) as conn:
        rows = conn.execute("SELECT payload_json FROM blueprints ORDER BY updated_at DESC").fetchall()
        return [BlueprintSpec.model_validate_json(r["payload_json"]) for r in rows]


def get_blueprint(blueprint_id: str, db_path: Optional[Path] = None) -> Optional[BlueprintSpec]:
    with db_session(db_path) as conn:
        row = conn.execute("SELECT payload_json FROM blueprints WHERE id = ?", (blueprint_id,)).fetchone()
        if not row:
            return None
        return BlueprintSpec.model_validate_json(row["payload_json"])


def compute_tos_grid(
    bp: BlueprintSpec,
    bank: Optional[list[QuestionRecord]] = None,
    db_path: Optional[Path] = None,
) -> dict[str, Any]:
    """Build Table of Specification grid (chapter x cognitive level x question type) + topic gap report."""
    pool = bank if bank is not None else list_questions(subject=bp.subject, grade=bp.grade, limit=5000, db_path=db_path)
    approved = [q for q in pool if q.status == ReviewStatus.APPROVED and not q.frozen_due_to_leak]

    chapters = sorted({cw.chapter for cw in bp.chapter_weightages} | {q.chapter for q in approved})
    cog_levels = ["remember", "understand", "apply", "analyse", "evaluate", "create"]

    grid: dict[str, dict[str, dict[str, Any]]] = {}
    for ch in chapters:
        grid[ch] = {}
        for cog in cog_levels:
            matching = [q for q in approved if q.chapter == ch and q.cognitive_level.value == cog]
            by_type: dict[str, int] = {}
            for q in matching:
                by_type[q.question_type.value] = by_type.get(q.question_type.value, 0) + 1
            grid[ch][cog] = {
                "count": len(matching),
                "total_marks": sum(q.marks for q in matching),
                "by_type": by_type,
            }

    # Topic / section gap report ("which topics need more questions")
    gaps: list[dict[str, Any]] = []
    for sec in bp.sections:
        needed = sec.count + sec.internal_choice_count
        avail = [
            q
            for q in approved
            if q.question_type.value in sec.question_types and abs(q.marks - sec.marks_per_question) < 0.01
        ]
        if len(avail) < needed * 2:
            gaps.append(
                {
                    "scope": f"Section {sec.code}",
                    "detail": f"Needs {needed} ({sec.marks_per_question:g}M {sec.question_types}); {len(avail)} approved in bank.",
                    "severity": "critical" if len(avail) < needed else "low_buffer",
                    "shortfall": max(0, needed - len(avail)),
                }
            )

    for cw in bp.chapter_weightages:
        ch_avail = [q for q in approved if q.chapter == cw.chapter]
        ch_marks = sum(q.marks for q in ch_avail)
        if ch_marks < cw.min_marks or (cw.required and len(ch_avail) == 0):
            gaps.append(
                {
                    "scope": f"Chapter: {cw.chapter}",
                    "detail": f"Only {ch_marks:g}M ({len(ch_avail)} approved Qs) available; blueprint requires min {cw.min_marks:g}M.",
                    "severity": "critical",
                    "shortfall": max(1, int(cw.min_marks - ch_marks)),
                }
            )

    return {
        "blueprint_id": bp.id,
        "approved_pool_count": len(approved),
        "grid": grid,
        "gaps": gaps,
    }
