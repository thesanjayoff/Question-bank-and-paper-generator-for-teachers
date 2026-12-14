"""Tests for RBAC, TOTP 2FA login, hash-chained audit logs, anomaly alerts,
time-lock, separation of duties, one-time share tokens, leak rotation, and backup/restore.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pyotp
import pytest

from vinaa_vangi.database import db_session, init_db
from vinaa_vangi.services.blueprint_store import get_blueprint, seed_starter_blueprints_if_empty
from vinaa_vangi.services.paper_solver import solve_paper
from vinaa_vangi.services.question_store import get_question, list_questions
from vinaa_vangi.services.security import (
    append_audit_log,
    approve_paper_separation_of_duties,
    authenticate_user,
    check_time_lock_access,
    consume_one_time_share_token,
    create_one_time_share_token,
    export_encrypted_backup,
    list_audit_logs_and_alerts,
    mark_paper_compromised_and_rotate,
    require_permission,
    restore_encrypted_backup,
    seed_demo_users_if_empty,
    verify_audit_chain,
)
from vinaa_vangi.services.seed_data import seed_demo_bank_if_empty
from vinaa_vangi.api.routes_blueprints import save_generated_paper


def test_rbac_and_totp_2fa_login(tmp_path):
    db_file = tmp_path / "sec.db"
    init_db(db_file)
    assert seed_demo_users_if_empty(db_path=db_file) >= 5

    # Author cannot export papers or approve papers
    with pytest.raises(PermissionError):
        require_permission("author", "paper:export")
    require_permission("exam_cell", "paper:export")

    # Author logs in without 2FA
    auth_res = authenticate_user("anitha", "demo-author", db_path=db_file)
    assert auth_res["user"]["role"] == "author"
    assert auth_res["token"]

    # Exam cell requires valid 2FA TOTP
    with pytest.raises(PermissionError):
        authenticate_user("meena", "demo-exam", totp_code="000000", db_path=db_file)

    totp = pyotp.TOTP("JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP")
    ok_res = authenticate_user("meena", "demo-exam", totp_code=totp.now(), db_path=db_file)
    assert ok_res["user"]["role"] == "exam_cell"


def test_audit_hash_chain_tamper_and_alerts(tmp_path):
    db_file = tmp_path / "audit.db"
    init_db(db_file)
    seed_demo_users_if_empty(db_path=db_file)

    for _ in range(3):
        with pytest.raises(PermissionError):
            authenticate_user("meena", "wrong-pass", db_path=db_file)

    append_audit_log("exam-1", "Meena", "exam_cell", "export_paper", "paper", "P-1", db_path=db_file)
    report = list_audit_logs_and_alerts(db_path=db_file)
    assert report["chain_status"]["valid"] is True
    assert any("Repeated failed logins" in a["message"] for a in report["alerts"])

    # Tamper with an entry and confirm hash chain detects it
    with db_session(db_file) as conn:
        conn.execute("UPDATE audit_logs SET action = 'tampered_action' WHERE id = 1")
    broken = verify_audit_chain(db_path=db_file)
    assert broken["valid"] is False
    assert broken["broken_at_id"] == 1


def test_time_lock_separation_of_duties_compromise_and_backup(tmp_path):
    db_file = tmp_path / "leak.db"
    init_db(db_file)
    seed_demo_users_if_empty(db_path=db_file)
    seed_demo_bank_if_empty(db_path=db_file)
    seed_starter_blueprints_if_empty(db_path=db_file)

    bp = get_blueprint("bp-cbse-c9-sci-40", db_path=db_file)
    bank = list_questions(subject="Science", grade="Class 9", limit=1000, db_path=db_file)
    paper = solve_paper(bp, bank=bank, seed=42, generated_by="exam-1")["paper"]
    save_generated_paper(paper, db_path=db_file)

    # Time lock in future blocks access
    future = (datetime.now(timezone.utc) + timedelta(hours=2)).isoformat()
    paper.release_at = future
    assert check_time_lock_access(paper)["unlocked"] is False
    paper.release_at = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
    assert check_time_lock_access(paper)["unlocked"] is True

    # Separation of duties: generator cannot be sole approver
    with pytest.raises(PermissionError):
        approve_paper_separation_of_duties(paper, "exam-1", "Meena", "exam_cell", require_two_person=True)

    p1 = approve_paper_separation_of_duties(paper, "reviewer-1", "Kavitha", "reviewer", require_two_person=True)
    assert p1.status == "pending_second_approval"
    p2 = approve_paper_separation_of_duties(p1, "exam-1", "Meena", "exam_cell", require_two_person=True)
    assert p2.status == "approved"

    # One-time share link
    tok = create_one_time_share_token(paper.id, "pdf", "exam-1", db_path=db_file)
    consumed = consume_one_time_share_token(tok["token"], db_path=db_file)
    assert consumed["paper_id"] == paper.id
    with pytest.raises(PermissionError):
        consume_one_time_share_token(tok["token"], db_path=db_file)

    # Compromise paper -> freezes questions + generates zero-overlap alternate
    tok2 = create_one_time_share_token(paper.id, "pdf", "exam-1", db_path=db_file)
    comp = mark_paper_compromised_and_rotate(paper, "exam-1", "Meena", "exam_cell", db_path=db_file)
    assert comp["frozen_question_count"] >= len(paper.slots)
    assert comp["alternate_paper_result"]["feasible"] is True
    with pytest.raises(PermissionError):
        consume_one_time_share_token(tok2["token"], db_path=db_file)

    first_qid = paper.slots[0].question.id
    frozen_q = get_question(first_qid, db_path=db_file)
    assert frozen_q.frozen_due_to_leak is True

    # Encrypted backup & restore
    backup_blob = export_encrypted_backup(db_path=db_file)
    assert b"Vinaa" not in backup_blob  # encrypted
    db_file2 = tmp_path / "restored.db"
    init_db(db_file2)
    counts = restore_encrypted_backup(backup_blob, db_path=db_file2)
    assert counts["questions"] >= 400
    assert counts["papers"] >= 1
