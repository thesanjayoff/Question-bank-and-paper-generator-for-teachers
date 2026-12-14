"""Unit tests for the bilingual Question model, SymPy math verification, and CRUD."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from vinaa_vangi.config import APP_NAME
from vinaa_vangi.database import init_db
from vinaa_vangi.main import app
from vinaa_vangi.models.question import (
    BilingualText,
    CognitiveLevel,
    DifficultyLevel,
    NumericalSpec,
    QuestionCreate,
    QuestionOption,
    QuestionType,
    ReviewStatus,
)
from vinaa_vangi.services.math_verifier import latex_to_omml_xml, verify_symbolic_answer
from vinaa_vangi.services.question_store import (
    create_question,
    duplicate_and_adapt,
    get_question,
    get_question_versions,
    list_questions,
)


def test_app_name_single_constant():
    assert APP_NAME == "Vinaa Vangi"


def test_sympy_symbolic_and_numerical_verification():
    ok = verify_symbolic_answer(
        math_expression="(2*x + 3)*(x - 4)",
        claimed_answer="2*x^2 - 5*x - 12",
    )
    assert ok.checked is True
    assert ok.verified is True

    bad = verify_symbolic_answer(
        math_expression="x^2 - 5*x + 6 = 0",
        claimed_answer="1, 4",
    )
    assert bad.checked is True
    assert bad.verified is False
    assert "SymPy solved" in bad.discrepancy

    num_ok = verify_symbolic_answer(
        numerical_spec=NumericalSpec(
            formula="V / I",
            variables={"V": 12.0, "I": 0.5},
            expected_value=24.0,
            unit="Ohm",
            tolerance=0.1,
        )
    )
    assert num_ok.verified is True
    assert "24" in num_ok.computed_result


def test_latex_to_omml_conversion():
    omml = latex_to_omml_xml(r"\frac{-b \pm \sqrt{b^2 - 4ac}}{2a}")
    assert "oMath" in omml


def test_question_crud_versions_and_bilingual(tmp_path):
    db_file = tmp_path / "test.db"
    init_db(db_file)

    q = create_question(
        QuestionCreate(
            question_type=QuestionType.MCQ_SINGLE,
            stem=BilingualText(
                en="Find the roots of $x^2 - 5x + 6 = 0$.",
                ta="$x^2 - 5x + 6 = 0$ என்ற சமன்பாட்டின் மூலங்களைக் காண்க.",
            ),
            math_expression="x^2 - 5*x + 6 = 0",
            correct_answer=BilingualText(en="2, 3", ta="2, 3"),
            options=[
                QuestionOption(key="A", en="2, 3", ta="2, 3", is_correct=True),
                QuestionOption(key="B", en="1, 6", ta="1, 6", is_correct=False),
            ],
            subject="Mathematics",
            grade="Class 9",
            chapter="Algebra",
            topic="Quadratic Equations",
            cognitive_level=CognitiveLevel.APPLY,
            difficulty=DifficultyLevel.MEDIUM,
            marks=2.0,
        ),
        db_path=db_file,
    )
    assert q.symbolic_check.verified is True
    assert q.status == ReviewStatus.DRAFT

    loaded = get_question(q.id, db_path=db_file)
    assert loaded is not None
    assert "மூலங்களைக்" in loaded.stem.ta

    dup = duplicate_and_adapt(q.id, db_path=db_file)
    assert dup is not None
    assert dup.id != q.id
    assert "Adapted" in dup.stem.en

    all_qs = list_questions(db_path=db_file)
    assert len(all_qs) == 2

    versions = get_question_versions(q.id, db_path=db_file)
    assert len(versions) == 1


def test_api_smoke(tmp_path, monkeypatch):
    from vinaa_vangi import config

    monkeypatch.setattr(config.settings, "db_path", tmp_path / "api.db")
    monkeypatch.setattr(config.settings, "key_file", tmp_path / "master.key")
    init_db()
    with TestClient(app) as client:
        r = client.get("/health")
        assert r.status_code == 200
        assert r.json()["app"] == APP_NAME

        r_ta = client.get("/api/i18n/ta")
        assert r_ta.status_code == 200
        assert r_ta.json()["app_name"] == "வினா வங்கி"

        r_post = client.post(
            "/api/questions",
            json={
                "question_type": "numerical",
                "stem": {"en": "Find current when V=10V, R=2 Ohm", "ta": "V=10V, R=2 Ohm எனில் மின்னோட்டம் காண்க"},
                "numerical_spec": {"formula": "V / R", "variables": {"V": 10, "R": 2}, "expected_value": 5, "unit": "A"},
                "correct_answer": {"en": "5 A", "ta": "5 A"},
                "subject": "Science",
                "grade": "Class 9",
                "chapter": "Electric Charge & Current",
                "marks": 2,
            },
        )
        assert r_post.status_code == 200
        assert r_post.json()["question"]["symbolic_check"]["verified"] is True
