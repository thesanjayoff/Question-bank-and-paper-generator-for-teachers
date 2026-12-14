"""Tests for duplicate/near-duplicate detection (EN, TA, cross-lingual) and 400-question seed bank."""

from __future__ import annotations

from vinaa_vangi.database import init_db
from vinaa_vangi.models.question import BilingualText, QuestionCreate, QuestionType, ReviewStatus
from vinaa_vangi.services.duplicates import (
    compute_question_similarity,
    find_duplicates_for_question,
    resolve_duplicate,
)
from vinaa_vangi.services.question_store import create_question, get_question, list_questions
from vinaa_vangi.services.seed_data import seed_demo_bank_if_empty


def test_bilingual_and_cross_lingual_duplicate_detection(tmp_path):
    db_file = tmp_path / "dup.db"
    init_db(db_file)

    q_en = create_question(
        QuestionCreate(
            question_type=QuestionType.SHORT_ANSWER,
            stem=BilingualText(
                en="Calculate the electric resistance using Ohm's law when voltage V = 12 V and current I = 0.5 A.",
                ta="",
            ),
            subject="Science",
            chapter="Electric Charge & Current",
            marks=2,
        ),
        db_path=db_file,
    )
    q_ta = create_question(
        QuestionCreate(
            question_type=QuestionType.SHORT_ANSWER,
            stem=BilingualText(
                en="",
                ta="ஓம் விதியைப் பயன்படுத்தி மின்னழுத்தம் V = 12 V மற்றும் மின்னோட்டம் I = 0.5 A எனில் மின்தடை கணக்கிடுக.",
            ),
            subject="Science",
            chapter="Electric Charge & Current",
            marks=2,
        ),
        db_path=db_file,
    )
    q_diff = create_question(
        QuestionCreate(
            question_type=QuestionType.SHORT_ANSWER,
            stem=BilingualText(
                en="Describe the structure of mitochondria and its role in cellular respiration.",
                ta="மைட்டோகாண்ட்ரியாவின் அமைப்பு மற்றும் செல் சுவாசத்தில் அதன் பங்கை விவரிக்கவும்.",
            ),
            subject="Science",
            chapter="Organization of Tissues",
            marks=2,
        ),
        db_path=db_file,
    )

    sim_cross = compute_question_similarity(q_en, q_ta)
    sim_diff = compute_question_similarity(q_en, q_diff)
    assert sim_cross["score"] >= 0.6
    assert sim_diff["score"] < 0.3

    matches = find_duplicates_for_question(q_en, threshold=0.55, db_path=db_file)
    assert any(m["question_id"] == q_ta.id for m in matches)

    res = resolve_duplicate(q_en.id, q_ta.id, action="merge", db_path=db_file)
    assert res["dup_status"] == "retired"
    merged_primary = get_question(q_en.id, db_path=db_file)
    assert "ஓம் விதியைப்" in merged_primary.stem.ta


def test_seed_400_original_bilingual_questions(tmp_path):
    db_file = tmp_path / "seed400.db"
    init_db(db_file)
    out = seed_demo_bank_if_empty(db_path=db_file)
    assert out["seeded"] == 400

    all_qs = list_questions(limit=1000, db_path=db_file)
    assert len(all_qs) == 400

    math_qs = [q for q in all_qs if q.subject == "Mathematics"]
    sci_qs = [q for q in all_qs if q.subject == "Science"]
    assert len(math_qs) == 200
    assert len(sci_qs) == 200

    # Ensure bilingual Tamil Unicode and all 13 question types exist
    types_present = {q.question_type.value for q in all_qs}
    assert len(types_present) == 13
    assert all(q.stem.en and q.stem.ta for q in all_qs)
    assert any(q.status == ReviewStatus.APPROVED for q in all_qs)
    assert any(q.symbolic_check.verified is True for q in all_qs)
