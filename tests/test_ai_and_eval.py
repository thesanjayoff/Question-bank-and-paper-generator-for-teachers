"""Tests for air-gapped/opt-in AI draft helper and offline evaluation harness."""

from __future__ import annotations

import pytest

from vinaa_vangi.config import settings
from vinaa_vangi.database import init_db
from vinaa_vangi.services.ai_and_eval import generate_ai_draft_question, run_evaluation_harness
from vinaa_vangi.services.blueprint_store import seed_starter_blueprints_if_empty
from vinaa_vangi.services.seed_data import seed_demo_bank_if_empty


def test_ai_helper_respects_airgap_and_disabled_flags():
    orig_enabled = settings.ai_enabled
    orig_air = settings.air_gapped
    try:
        settings.ai_enabled = False
        settings.air_gapped = False
        with pytest.raises(PermissionError):
            generate_ai_draft_question("Mathematics", "Class 9", "Algebra", "Polynomials")

        settings.ai_enabled = True
        settings.air_gapped = True
        with pytest.raises(PermissionError):
            generate_ai_draft_question("Mathematics", "Class 9", "Algebra", "Polynomials")
    finally:
        settings.ai_enabled = orig_enabled
        settings.air_gapped = orig_air


def test_offline_evaluation_harness(tmp_path):
    db_file = tmp_path / "eval.db"
    init_db(db_file)
    seed_demo_bank_if_empty(db_path=db_file)
    seed_starter_blueprints_if_empty(db_path=db_file)

    report = run_evaluation_harness(db_path=db_file)
    assert report["all_passed"] is True
    assert report["bank_metrics"]["total_questions"] >= 400
    assert report["bank_metrics"]["bilingual_coverage_percent"] == 100.0
    assert len(report["solver_benchmarks"]) >= 2
    assert report["export_smoke_test"]["checked"] is True
    assert report["export_smoke_test"]["pdf_bytes"] > 1000
    assert report["export_smoke_test"]["docx_bytes"] > 1000
