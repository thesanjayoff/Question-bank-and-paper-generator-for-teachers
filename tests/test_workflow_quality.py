"""Tests for authoring quality checks, review workflow, two-reviewer policy, and bulk tags."""

from __future__ import annotations

import pytest

from vinaa_vangi.database import init_db
from vinaa_vangi.models.question import (
    BilingualText,
    CognitiveLevel,
    DifficultyLevel,
    QuestionCreate,
    QuestionOption,
    QuestionType,
    ReviewStatus,
)
from vinaa_vangi.services.quality_checks import run_quality_checks
from vinaa_vangi.services.question_store import create_question, get_question
from vinaa_vangi.services.workflow import (
    WorkflowError,
    add_comment,
    bulk_edit_tags,
    contribute_to_school_bank,
    list_comments,
    transition_review_status,
)


def test_quality_checks_detect_common_flaws():
    flawed = QuestionCreate(
        question_type=QuestionType.MCQ_SINGLE,
        stem=BilingualText(
            en="Which of the following is always true for teh mankind?",
            ta="பின்வருவனவற்றில் எது சரியானது?",
        ),
        options=[
            QuestionOption(key="A", en="Force equals mass", ta="விசை = நிறை", is_correct=False),
            QuestionOption(key="B", en="Force equals mass", ta="விசை = நிறை", is_correct=False),
            QuestionOption(key="C", en="All of the above", ta="மேற்கண்ட அனைத்தும்", is_correct=False),
        ],
        cognitive_level=CognitiveLevel.REMEMBER,
        difficulty=DifficultyLevel.HARD,
        marks=1,
    )
    res = run_quality_checks(flawed)
    codes = {w["code"] for w in res["items"]}
    assert "missing_answer" in codes
    assert "duplicate_option" in codes
    assert "giveaway_option" in codes
    assert "giveaway_option_ta" in codes
    assert "spelling_en" in codes
    assert "bloom_difficulty_mismatch" in codes
    assert "inclusive_language" in codes
    assert res["passed"] is False


def test_review_workflow_and_second_reviewer(tmp_path):
    db_file = tmp_path / "wf.db"
    init_db(db_file)

    q = create_question(
        QuestionCreate(
            question_type=QuestionType.SHORT_ANSWER,
            stem=BilingualText(en="Define inertia.", ta="நிலைமம் என்றால் என்ன?"),
            correct_answer=BilingualText(en="Tendency to resist change in motion.", ta="இயக்க மாற்றத்தை எதிர்க்கும் பண்பு."),
            ai_generated=True,
            marks=2,
            bank_scope="personal",
        ),
        author_id="teacher-1",
        author_name="Anitha R.",
        db_path=db_file,
    )
    assert q.status == ReviewStatus.DRAFT

    # Personal bank -> contribute to school review queue
    q = contribute_to_school_bank(q.id, "teacher-1", "Anitha R.", db_path=db_file)
    assert q.bank_scope == "school"
    assert q.status == ReviewStatus.IN_REVIEW

    # Author cannot self-approve
    with pytest.raises(WorkflowError):
        transition_review_status(q.id, ReviewStatus.APPROVED, "teacher-1", "Anitha R.", "reviewer", db_path=db_file)

    # First reviewer sign-off with 2-reviewer mode keeps it in_review
    q = transition_review_status(
        q.id,
        ReviewStatus.APPROVED,
        "rev-1",
        "Dr. Kavitha",
        "reviewer",
        comment="Stem is clear",
        require_second_reviewer=True,
        db_path=db_file,
    )
    assert q.status == ReviewStatus.IN_REVIEW
    assert q.reviewer_id == "rev-1"

    # Same reviewer cannot be second reviewer
    with pytest.raises(WorkflowError):
        transition_review_status(
            q.id, ReviewStatus.APPROVED, "rev-1", "Dr. Kavitha", "reviewer", require_second_reviewer=True, db_path=db_file
        )

    # Distinct second reviewer completes approval
    q = transition_review_status(
        q.id,
        ReviewStatus.APPROVED,
        "rev-2",
        "Principal M.",
        "exam_cell",
        comment="Approved for exam pool",
        require_second_reviewer=True,
        db_path=db_file,
    )
    assert q.status == ReviewStatus.APPROVED
    assert q.second_reviewer_id == "rev-2"

    add_comment(q.id, "rev-2", "Principal M.", "Good bilingual alignment", db_path=db_file)
    assert len(list_comments(q.id, db_path=db_file)) >= 3

    updated = bulk_edit_tags([q.id], add_tags=["Term-1", "Physics"], db_path=db_file)
    assert updated == 1
    assert "Term-1" in get_question(q.id, db_path=db_file).free_tags
