"""Blueprint (Table of Specification) & Constraint-Based Paper Generator API routes."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from vinaa_vangi.database import db_session, decrypt_text, encrypt_text
from vinaa_vangi.models.paper import BlueprintSpec, GeneratedPaper
from vinaa_vangi.services.blueprint_store import (
    compute_tos_grid,
    get_blueprint,
    list_blueprints,
    save_blueprint,
)
from vinaa_vangi.services.paper_solver import solve_paper, suggest_swap_candidates
from vinaa_vangi.services.parallel_forms import (
    generate_emergency_alternate_paper,
    generate_parallel_sets,
)
from vinaa_vangi.services.question_store import get_question, list_questions

router = APIRouter(prefix="/api", tags=["blueprints"])


class GenerateCandidatesRequest(BaseModel):
    blueprint_id: str
    candidate_count: int = 2
    base_seed: int = 42
    locked_question_ids: list[str] = []
    allow_in_review: bool = False
    ignore_repeat_window: bool = False
    relax_internal_choice: bool = False
    generated_by: str = "exam-1"


class SwapSlotRequest(BaseModel):
    slot_index: int
    new_question_id: str


def save_generated_paper(paper: GeneratedPaper, db_path: Optional[Path] = None) -> GeneratedPaper:
    enc = encrypt_text(paper.model_dump_json())
    with db_session(db_path) as conn:
        conn.execute(
            """
            INSERT INTO papers (
                id, title, blueprint_id, subject, grade, set_code, parent_paper_id, status,
                release_at, compromised, random_seed, snapshot_hash,
                generated_by, approvers_json, payload_enc, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                title = excluded.title,
                status = excluded.status,
                release_at = excluded.release_at,
                compromised = excluded.compromised,
                approvers_json = excluded.approvers_json,
                payload_enc = excluded.payload_enc,
                updated_at = excluded.updated_at
            """,
            (
                paper.id,
                paper.title,
                paper.blueprint_id,
                paper.subject,
                paper.grade,
                paper.set_code,
                paper.parent_paper_id,
                paper.status,
                paper.release_at,
                1 if paper.compromised else 0,
                paper.random_seed,
                paper.bank_snapshot_hash,
                paper.generated_by,
                json.dumps(paper.approvers),
                enc,
                paper.created_at,
                paper.updated_at,
            ),
        )
        conn.execute(
            """
            INSERT INTO paper_versions (paper_id, version, edited_by, change_summary, payload_enc, created_at)
            VALUES (
                ?,
                COALESCE((SELECT MAX(version) + 1 FROM paper_versions WHERE paper_id = ?), 1),
                ?, ?, ?, ?
            )
            """,
            (paper.id, paper.id, paper.generated_by, f"Saved {paper.status} paper", enc, paper.updated_at),
        )
    return paper


def get_generated_paper(paper_id: str, db_path: Optional[Path] = None) -> Optional[GeneratedPaper]:
    with db_session(db_path) as conn:
        row = conn.execute("SELECT payload_enc FROM papers WHERE id = ?", (paper_id,)).fetchone()
        if not row:
            return None
        return GeneratedPaper.model_validate_json(decrypt_text(row["payload_enc"]))


def list_generated_papers(db_path: Optional[Path] = None) -> list[dict[str, Any]]:
    with db_session(db_path) as conn:
        rows = conn.execute(
            "SELECT id, title, blueprint_id, set_code, parent_paper_id, status, release_at, compromised, random_seed, created_at FROM papers ORDER BY created_at DESC"
        ).fetchall()
        return [dict(r) for r in rows]


@router.get("/blueprints")
def api_list_blueprints() -> dict[str, Any]:
    return {"items": [b.model_dump() for b in list_blueprints()]}


@router.post("/blueprints")
def api_save_blueprint(bp: BlueprintSpec) -> dict[str, Any]:
    saved = save_blueprint(bp)
    return {"blueprint": saved.model_dump()}


@router.get("/blueprints/{blueprint_id}/grid")
def api_blueprint_grid(blueprint_id: str) -> dict[str, Any]:
    bp = get_blueprint(blueprint_id)
    if not bp:
        raise HTTPException(status_code=404, detail="Blueprint not found")
    return compute_tos_grid(bp)


@router.post("/papers/generate")
def api_generate_papers(req: GenerateCandidatesRequest) -> dict[str, Any]:
    bp = get_blueprint(req.blueprint_id)
    if not bp:
        raise HTTPException(status_code=404, detail="Blueprint not found")
    count = max(1, min(4, req.candidate_count))
    candidates: list[dict[str, Any]] = []
    for k in range(count):
        res = solve_paper(
            bp,
            seed=req.base_seed + k * 17,
            locked_question_ids=req.locked_question_ids,
            allow_in_review=req.allow_in_review,
            ignore_repeat_window=req.ignore_repeat_window,
            relax_internal_choice=req.relax_internal_choice,
            generated_by=req.generated_by,
        )
        if not res["feasible"]:
            return res
        paper: GeneratedPaper = res["paper"]
        if k == 0:
            save_generated_paper(paper)
        candidates.append(
            {
                "solve_ms": res["solve_ms"],
                "paper": paper.model_dump(),
            }
        )
    return {"feasible": True, "candidates": candidates}


@router.post("/papers/{paper_id}/save")
def api_save_candidate_paper(paper: GeneratedPaper) -> dict[str, Any]:
    saved = save_generated_paper(paper)
    return {"paper": saved.model_dump()}


@router.get("/papers")
def api_list_papers() -> dict[str, Any]:
    return {"items": list_generated_papers()}


@router.get("/papers/{paper_id}")
def api_get_paper(paper_id: str) -> dict[str, Any]:
    paper = get_generated_paper(paper_id)
    if not paper:
        raise HTTPException(status_code=404, detail="Paper not found")
    return {"paper": paper.model_dump()}


@router.get("/papers/{paper_id}/swap-suggestions/{slot_index}")
def api_swap_suggestions(paper_id: str, slot_index: int) -> dict[str, Any]:
    paper = get_generated_paper(paper_id)
    if not paper:
        raise HTTPException(status_code=404, detail="Paper not found")
    bp = get_blueprint(paper.blueprint_id) if paper.blueprint_id else None
    bank = list_questions(subject=paper.subject, grade=paper.grade, limit=5000)
    return {"suggestions": suggest_swap_candidates(paper, slot_index, bp, bank)}


@router.post("/papers/{paper_id}/swap")
def api_swap_slot(paper_id: str, req: SwapSlotRequest) -> dict[str, Any]:
    paper = get_generated_paper(paper_id)
    if not paper:
        raise HTTPException(status_code=404, detail="Paper not found")
    if req.slot_index < 0 or req.slot_index >= len(paper.slots):
        raise HTTPException(status_code=400, detail="Invalid slot index")
    new_q = get_question(req.new_question_id)
    if not new_q:
        raise HTTPException(status_code=404, detail="Replacement question not found")

    slot = paper.slots[req.slot_index]
    slot.question = new_q
    slot.selection_reason = f"Teacher swapped manually • {new_q.chapter} • {new_q.cognitive_level.value}"
    paper.total_marks = sum(s.question.marks for s in paper.slots)
    paper.estimated_time_minutes = round(sum(s.question.expected_time_min for s in paper.slots), 1)
    paper.updated_at = datetime.now(timezone.utc).isoformat()
    save_generated_paper(paper)
    return {"paper": paper.model_dump()}


class ParallelSetsRequest(BaseModel):
    set_codes: list[str] = ["A", "B", "C"]
    mode: str = "distinct_questions"
    seed: int = 100


@router.post("/papers/{paper_id}/parallel-sets")
def api_parallel_sets(paper_id: str, req: ParallelSetsRequest) -> dict[str, Any]:
    paper = get_generated_paper(paper_id)
    if not paper:
        raise HTTPException(status_code=404, detail="Paper not found")
    bp = get_blueprint(paper.blueprint_id) if paper.blueprint_id else None
    if not bp:
        raise HTTPException(status_code=400, detail="Blueprint required for parallel form generation")
    bank = list_questions(subject=paper.subject, grade=paper.grade, limit=5000)
    out = generate_parallel_sets(
        paper,
        bp,
        bank,
        set_codes=req.set_codes,
        mode="shuffled_order" if req.mode == "shuffled_order" else "distinct_questions",
        seed=req.seed,
    )
    for p_dict in out["sets"]:
        p_obj = GeneratedPaper.model_validate(p_dict)
        if p_obj.id != paper.id:
            save_generated_paper(p_obj)
    return out


@router.post("/papers/{paper_id}/emergency-alternate")
def api_emergency_alternate(paper_id: str, actor_id: str = "exam-1") -> dict[str, Any]:
    paper = get_generated_paper(paper_id)
    if not paper:
        raise HTTPException(status_code=404, detail="Paper not found")
    bp = get_blueprint(paper.blueprint_id) if paper.blueprint_id else None
    if not bp:
        raise HTTPException(status_code=400, detail="Blueprint required for emergency alternate paper")
    bank = list_questions(subject=paper.subject, grade=paper.grade, limit=5000)
    res = generate_emergency_alternate_paper(paper, bp, bank, actor_id=actor_id)
    if not res["feasible"]:
        return res
    alt: GeneratedPaper = res["paper"]
    save_generated_paper(alt)
    return {"feasible": True, "paper": alt.model_dump()}
