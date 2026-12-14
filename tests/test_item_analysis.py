"""Tests for Post-Exam Item Analysis, Psychometrics (p, D, point-biserial, KR-20),
question bank empirical calibration, PII column stripping, and DPDP retention purge.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from vinaa_vangi.database import db_session, init_db
from vinaa_vangi.services.item_analysis import (
    analyze_exam_responses,
    delete_item_analysis_run,
    get_item_analysis_run,
    list_item_analysis_runs,
    parse_student_responses_csv,
    purge_expired_item_analysis_runs,
)
from vinaa_vangi.services.question_store import get_question, list_questions
from vinaa_vangi.services.seed_data import seed_demo_bank_if_empty


def test_item_analysis_psychometrics_and_bank_calibration(tmp_path):
    db_file = tmp_path / "ia.db"
    init_db(db_file)
    seed_demo_bank_if_empty(db_path=db_file)
    qs = list_questions(subject="Mathematics", grade="Class 9", limit=5, db_path=db_file)

    # CSV includes a PII 'student_name' column which MUST be dropped
    csv_lines = ["roll_id,student_name,Q1,Q2,Q3"]
    # 12 high-performing students answer Q1=A, Q2=B, Q3=A (bad/ambiguous item Q3 has inverted key!)
    for i in range(1, 13):
        csv_lines.append(f"R-{i:02d},Alice {i},A,B,B")
    # 12 low-performing students get Q1=C, Q2=D, Q3=A
    for i in range(13, 25):
        csv_lines.append(f"R-{i:02d},Bob {i},C,D,A")

    parsed = parse_student_responses_csv("\n".join(csv_lines).encode("utf-8"))
    assert "student_name" in parsed["dropped_pii_columns"]
    assert len(parsed["student_rows"]) == 24

    items_meta = [
        {"col": "Q1", "question_id": qs[0].id, "max_marks": 1.0, "correct_key": "A", "tagged_difficulty": "medium", "option_keys": ["A", "B", "C", "D"]},
        {"col": "Q2", "question_id": qs[1].id, "max_marks": 1.0, "correct_key": "B", "tagged_difficulty": "medium", "option_keys": ["A", "B", "C", "D"]},
        {"col": "Q3", "question_id": qs[2].id, "max_marks": 1.0, "correct_key": "A", "tagged_difficulty": "medium", "option_keys": ["A", "B", "C", "D"]},
    ]
    report = analyze_exam_responses(
        title="Unit Test 1",
        subject="Mathematics",
        grade="Class 9",
        items_meta=items_meta,
        student_rows=parsed["student_rows"],
        db_path=db_file,
    )

    assert report["sample_size"] == 24
    assert len(report["items"]) == 3
    # Q1 & Q2 have strong positive discrimination
    q1 = report["items"][0]
    assert q1["difficulty_index_p"] == 0.5
    assert q1["discrimination_d"] > 0.5
    # Q3 has negative discrimination because low scorers got A while high scorers picked B
    q3 = report["items"][2]
    assert q3["discrimination_d"] < 0
    assert "negative_discrimination" in q3["flags"]

    # Empirical stats persisted back to QuestionRecord
    updated_q1 = get_question(qs[0].id, db_path=db_file)
    assert updated_q1.empirical_stats.sample_size == 24
    assert updated_q1.empirical_stats.difficulty_index_p == 0.5
    assert updated_q1.empirical_stats.confidence == "low"

    # Run saved & retrievable
    runs = list_item_analysis_runs(db_path=db_file)
    assert len(runs) == 1
    loaded = get_item_analysis_run(report["run_id"], db_path=db_file)
    assert loaded["run_id"] == report["run_id"]

    # DPDP retention purge removes expired runs
    past = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    with db_session(db_file) as conn:
        conn.execute("UPDATE item_analysis_runs SET retention_expires_at = ? WHERE id = ?", (past, report["run_id"]))
    purged = purge_expired_item_analysis_runs(db_path=db_file)
    assert purged == 1
    assert list_item_analysis_runs(db_path=db_file) == []
    assert delete_item_analysis_run("nonexistent", db_path=db_file) is False
