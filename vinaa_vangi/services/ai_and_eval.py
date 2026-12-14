"""Optional AI Draft Assistant (strictly opt-in, air-gap safe, draft-only) and
Offline Evaluation Harness for Question Bank, Solver, and Export quality checks.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Optional

import httpx

from vinaa_vangi.config import settings
from vinaa_vangi.models.question import (
    BilingualText,
    CognitiveLevel,
    DifficultyLevel,
    QuestionCreate,
    QuestionOption,
    QuestionRecord,
    QuestionType,
    ReviewStatus,
)
from vinaa_vangi.services.blueprint_store import list_blueprints
from vinaa_vangi.services.duplicates import scan_bank_duplicates
from vinaa_vangi.services.export_docx import export_paper_docx
from vinaa_vangi.services.export_pdf import export_paper_pdf
from vinaa_vangi.services.paper_solver import solve_paper
from vinaa_vangi.services.quality_checks import run_quality_checks
from vinaa_vangi.services.question_store import create_question, list_questions


def generate_ai_draft_question(
    subject: str,
    grade: str,
    chapter: str,
    topic: str,
    cognitive_level: CognitiveLevel = CognitiveLevel.APPLY,
    difficulty: DifficultyLevel = DifficultyLevel.MEDIUM,
    marks: float = 1.0,
    author_id: str = "teacher-1",
    author_name: str = "Teacher",
    db_path: Optional[Path] = None,
) -> dict[str, Any]:
    """Generate a single bilingual draft via configured OpenAI-compatible/Ollama endpoint.

    Strictly disabled in air-gapped mode or when VINAA_AI_ENABLED is false.
    Output is ALWAYS saved as `status='draft'` and `ai_generated=True` for mandatory human review.
    """
    if settings.air_gapped:
        raise PermissionError("AI Draft Helper is disabled in air-gapped mode (VINAA_AIR_GAPPED=true).")
    if not settings.ai_enabled or not settings.ai_provider_url:
        raise PermissionError("AI Draft Helper is disabled. Set VINAA_AI_ENABLED=true and VINAA_AI_PROVIDER_URL to enable.")

    prompt = (
        f"Create ONE original school exam MCQ in both English and Tamil Unicode for {grade} {subject}, "
        f"Chapter: {chapter}, Topic: {topic}, Bloom: {cognitive_level.value}, Difficulty: {difficulty.value}, Marks: {marks}. "
        "Return strict JSON with keys: stem_en, stem_ta, options (list of 4 objects {key, en, ta, is_correct}), "
        "correct_en, correct_ta, math_expression."
    )
    headers = {"Content-Type": "application/json"}
    if settings.ai_api_key:
        headers["Authorization"] = f"Bearer {settings.ai_api_key}"

    url = settings.ai_provider_url.rstrip("/")
    if not url.endswith("/chat/completions"):
        url = f"{url}/v1/chat/completions"

    resp = httpx.post(
        url,
        headers=headers,
        json={
            "model": settings.ai_model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.4,
        },
        timeout=25.0,
    )
    resp.raise_for_status()
    content = resp.json()["choices"][0]["message"]["content"]
    data = json.loads(content)

    opts = [
        QuestionOption(
            key=o.get("key", chr(65 + idx)),
            en=o.get("en", ""),
            ta=o.get("ta", ""),
            is_correct=bool(o.get("is_correct", idx == 0)),
        )
        for idx, o in enumerate(data.get("options", [])[:4])
    ]
    payload = QuestionCreate(
        question_type=QuestionType.MCQ_SINGLE,
        stem=BilingualText(en=data["stem_en"], ta=data.get("stem_ta", "")),
        options=opts,
        correct_answer=BilingualText(en=data.get("correct_en", ""), ta=data.get("correct_ta", "")),
        math_expression=data.get("math_expression", ""),
        subject=subject,
        grade=grade,
        chapter=chapter,
        topic=topic,
        cognitive_level=cognitive_level,
        difficulty=difficulty,
        marks=marks,
        ai_generated=True,
        ai_model_used=settings.ai_model,
        teacher_copyright_confirmed=True,
    )
    warnings = run_quality_checks(payload)
    record = create_question(
        payload,
        author_id=author_id,
        author_name=author_name,
        status=ReviewStatus.DRAFT,
        db_path=db_path,
    )
    return {
        "question": record.model_dump(),
        "quality_warnings": [w.model_dump() for w in warnings],
        "review_required": True,
    }


def run_evaluation_harness(db_path: Optional[Path] = None) -> dict[str, Any]:
    """Run deterministic offline checks across Question Bank, Duplicate Scanner, Solver, and Exporters."""
    t0 = time.perf_counter()
    bank = list_questions(limit=5000, db_path=db_path)
    total = len(bank)
    bilingual_ready = sum(1 for q in bank if q.stem.en.strip() and q.stem.ta.strip())
    sympy_verified = sum(1 for q in bank if q.symbolic_check.checked and q.symbolic_check.verified is True)
    sympy_checked = sum(1 for q in bank if q.symbolic_check.checked)
    approved = sum(1 for q in bank if q.status == ReviewStatus.APPROVED)

    dup_matches = scan_bank_duplicates(threshold=0.80, db_path=db_path)

    blueprints = list_blueprints(db_path=db_path)
    solver_runs: list[dict[str, Any]] = []
    sample_paper = None
    for bp in blueprints:
        sub_bank = [q for q in bank if q.subject == bp.subject and q.grade == bp.grade]
        res = solve_paper(bp, bank=sub_bank, seed=42, db_path=db_path)
        entry = {
            "blueprint_id": bp.id,
            "name": bp.name,
            "feasible": res["feasible"],
            "solve_ms": res.get("solve_ms"),
        }
        if res["feasible"]:
            paper = res["paper"]
            entry["total_marks"] = paper.total_marks
            entry["slot_count"] = len(paper.slots)
            entry["hard_constraints_ok"] = paper.compliance_report.get("hard_constraints_satisfied", False)
            if sample_paper is None:
                sample_paper = paper
        solver_runs.append(entry)

    export_check: dict[str, Any] = {"checked": False}
    if sample_paper is not None:
        t_pdf = time.perf_counter()
        pdf_bytes, wm_id = export_paper_pdf(sample_paper)
        pdf_ms = round((time.perf_counter() - t_pdf) * 1000, 1)

        t_docx = time.perf_counter()
        docx_bytes = export_paper_docx(sample_paper)
        docx_ms = round((time.perf_counter() - t_docx) * 1000, 1)
        export_check = {
            "checked": True,
            "paper_id": sample_paper.id,
            "pdf_bytes": len(pdf_bytes),
            "pdf_ms": pdf_ms,
            "docx_bytes": len(docx_bytes),
            "docx_ms": docx_ms,
            "watermark_id": wm_id,
        }

    total_ms = round((time.perf_counter() - t0) * 1000, 1)
    return {
        "eval_ms": total_ms,
        "bank_metrics": {
            "total_questions": total,
            "approved_questions": approved,
            "bilingual_coverage_percent": round((bilingual_ready / max(total, 1)) * 100.0, 1),
            "sympy_checked": sympy_checked,
            "sympy_verified": sympy_verified,
            "high_similarity_duplicates": len(dup_matches),
        },
        "solver_benchmarks": solver_runs,
        "export_smoke_test": export_check,
        "all_passed": all(r["feasible"] and r.get("hard_constraints_ok", False) for r in solver_runs)
        and (not export_check["checked"] or (export_check["pdf_bytes"] > 1000 and export_check["docx_bytes"] > 1000)),
    }
