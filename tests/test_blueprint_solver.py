"""Tests for blueprint loader, Table of Specification grid, OR-Tools CP-SAT solver,
infeasibility diagnosis with 1-click relaxations, and swap suggestions.
"""

from __future__ import annotations

from vinaa_vangi.database import init_db
from vinaa_vangi.models.paper import BlueprintSpec, ChapterWeightage, SectionRule
from vinaa_vangi.services.blueprint_store import (
    compute_tos_grid,
    list_blueprints,
    seed_starter_blueprints_if_empty,
)
from vinaa_vangi.services.paper_solver import solve_paper, suggest_swap_candidates
from vinaa_vangi.services.question_store import list_questions
from vinaa_vangi.services.seed_data import seed_demo_bank_if_empty


def test_starter_blueprints_and_ortools_solver(tmp_path):
    db_file = tmp_path / "bp.db"
    init_db(db_file)
    seed_demo_bank_if_empty(db_path=db_file)
    loaded = seed_starter_blueprints_if_empty(db_path=db_file)
    assert loaded >= 2

    bps = list_blueprints(db_path=db_file)
    assert all(b.is_example_template and b.source_reference and b.source_date for b in bps)

    math_bank = list_questions(subject="Mathematics", grade="Class 9", limit=1000, db_path=db_file)
    sci_bank = list_questions(subject="Science", grade="Class 9", limit=1000, db_path=db_file)

    for bp in bps:
        bank = math_bank if bp.subject == "Mathematics" else sci_bank
        tos = compute_tos_grid(bp, bank=bank)
        assert tos["approved_pool_count"] >= 100

        res = solve_paper(bp, bank=bank, seed=42)
        assert res["feasible"] is True, res
        assert res["solve_ms"] < 4000
        paper = res["paper"]
        assert paper.total_marks == bp.total_marks
        assert paper.compliance_report["hard_constraints_satisfied"] is True
        assert all(s.selection_reason for s in paper.slots)

        # Deterministic reproducibility with same seed
        res2 = solve_paper(bp, bank=bank, seed=42)
        assert [s.question.id for s in res2["paper"].slots] == [s.question.id for s in paper.slots]

        # Swap candidate suggestion
        swaps = suggest_swap_candidates(paper, 0, bp, bank)
        assert len(swaps) >= 1


def test_infeasible_blueprint_explanation_and_relaxation(tmp_path):
    db_file = tmp_path / "inf.db"
    init_db(db_file)
    seed_demo_bank_if_empty(db_path=db_file)
    math_bank = list_questions(subject="Mathematics", grade="Class 9", limit=1000, db_path=db_file)

    impossible_bp = BlueprintSpec(
        id="bp-impossible",
        name="Impossible 500M Long Answer Exam",
        subject="Mathematics",
        grade="Class 9",
        total_marks=500,
        sections=[
            SectionRule(
                code="A",
                title_en="5-Mark Long Answers",
                question_types=["long_answer"],
                count=100,
                marks_per_question=5,
            )
        ],
        chapter_weightages=[ChapterWeightage(chapter="Algebra", min_marks=100, max_marks=200, required=True)],
    )
    res = solve_paper(impossible_bp, bank=math_bank)
    assert res["feasible"] is False
    assert len(res["conflicts"]) >= 1
    assert "only" in res["conflicts"][0].lower() or "needs" in res["conflicts"][0].lower()
    assert len(res["relaxations"]) >= 1
