"""Post-exam Item Analysis, Psychometrics (p, D, point-biserial, KR-20 / Cronbach's alpha,
distractor efficiency), Question Bank Empirical Calibration, and DPDP-compliant retention.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

import numpy as np

from vinaa_vangi.config import settings
from vinaa_vangi.database import db_session, decrypt_text, encrypt_text
from vinaa_vangi.models.paper import GeneratedPaper
from vinaa_vangi.models.question import DifficultyLevel, EmpiricalStats, QuestionRecord
from vinaa_vangi.services.question_store import get_question


def _anonymize_roll_id(raw_id: str, index: int) -> str:
    cleaned = (raw_id or "").strip()
    if not cleaned:
        return f"ANON-{index:04d}"
    # Keep short non-PII roll numbers; hash anything that looks like email/phone/long name
    if "@" in cleaned or len(cleaned) > 16 or " " in cleaned:
        digest = hashlib.sha256(cleaned.encode("utf-8")).hexdigest()[:8].upper()
        return f"ID-{digest}"
    return cleaned


def parse_student_responses_csv(raw_bytes: bytes) -> dict[str, Any]:
    """Parse anonymized student responses/scores CSV.

    Supports columns:
      roll_id (or student_id / roll_no), followed by Q1, Q2, ... or question IDs.
    Any student_name / name / email / phone columns are immediately dropped for DPDP compliance.
    """
    text = raw_bytes.decode("utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise ValueError("CSV file has no header row.")

    pii_cols = {"name", "student_name", "email", "phone", "mobile", "address", "parent_name"}
    roll_col = None
    item_cols: list[str] = []
    dropped_pii: list[str] = []

    for col in reader.fieldnames:
        norm = col.strip().lower()
        if norm in ("roll_id", "roll_no", "student_id", "anon_id"):
            roll_col = col
        elif norm in pii_cols:
            dropped_pii.append(col)
        elif col.strip():
            item_cols.append(col)

    rows: list[dict[str, Any]] = []
    for idx, r in enumerate(reader, 1):
        rid = _anonymize_roll_id(r.get(roll_col, "") if roll_col else "", idx)
        answers = {col: (r.get(col) or "").strip() for col in item_cols}
        rows.append({"roll_id": rid, "responses": answers})

    return {
        "item_columns": item_cols,
        "student_rows": rows,
        "dropped_pii_columns": dropped_pii,
    }


def _derive_difficulty(p: float) -> DifficultyLevel:
    if p >= 0.70:
        return DifficultyLevel.EASY
    if p >= 0.35:
        return DifficultyLevel.MEDIUM
    return DifficultyLevel.HARD


def _confidence_level(n: int) -> str:
    if n >= 60:
        return "high"
    if n >= 25:
        return "moderate"
    if n >= 8:
        return "low"
    return "none"


def _compute_cronbach_alpha(score_matrix: np.ndarray) -> Optional[float]:
    """Compute Cronbach's alpha (equals KR-20 for dichotomous items)."""
    n_students, n_items = score_matrix.shape
    if n_students < 2 or n_items < 2:
        return None
    item_vars = np.var(score_matrix, axis=0, ddof=1)
    total_scores = np.sum(score_matrix, axis=1)
    total_var = float(np.var(total_scores, ddof=1))
    if total_var <= 1e-12:
        return None
    alpha = (n_items / (n_items - 1.0)) * (1.0 - float(np.sum(item_vars)) / total_var)
    return round(max(-1.0, min(1.0, alpha)), 4)


def analyze_exam_responses(
    title: str,
    subject: str,
    grade: str,
    items_meta: list[dict[str, Any]],
    student_rows: list[dict[str, Any]],
    paper_id: Optional[str] = None,
    created_by: str = "exam-1",
    save_run: bool = True,
    calibrate_bank: bool = True,
    db_path: Optional[Path] = None,
) -> dict[str, Any]:
    """Run full psychometric item analysis.

    items_meta: [{"col": "Q1", "question_id": "VV-M9-001", "max_marks": 1.0, "correct_key": "A",
                  "tagged_difficulty": "medium", "option_keys": ["A","B","C","D"]}]
    student_rows: [{"roll_id": "S01", "responses": {"Q1": "A", ...}}]  # answer letter OR numeric mark
    """
    if len(student_rows) < 2:
        raise ValueError("At least 2 student response rows are required for item analysis.")
    if not items_meta:
        raise ValueError("At least 1 item specification is required.")

    n_students = len(student_rows)
    n_items = len(items_meta)
    score_matrix = np.zeros((n_students, n_items), dtype=float)
    omitted_counts = [0] * n_items
    option_tallies: list[dict[str, int]] = [{} for _ in range(n_items)]

    for s_idx, s_row in enumerate(student_rows):
        resp_map = s_row.get("responses", {})
        for i_idx, meta in enumerate(items_meta):
            col = meta["col"]
            raw_val = str(resp_map.get(col, "")).strip()
            max_m = float(meta.get("max_marks", 1.0) or 1.0)
            correct_key = str(meta.get("correct_key", "")).strip()

            if raw_val == "" or raw_val.lower() in ("na", "null", "-", "blank"):
                omitted_counts[i_idx] += 1
                score_matrix[s_idx, i_idx] = 0.0
                continue

            # Try numeric score first unless correct_key is a single MCQ letter (A-F)
            is_mcq_letter_key = len(correct_key) == 1 and correct_key.upper() in ("A", "B", "C", "D", "E", "F")
            if is_mcq_letter_key and raw_val.upper() in ("A", "B", "C", "D", "E", "F"):
                chosen = raw_val.upper()
                option_tallies[i_idx][chosen] = option_tallies[i_idx].get(chosen, 0) + 1
                score_matrix[s_idx, i_idx] = max_m if chosen == correct_key.upper() else 0.0
            else:
                try:
                    num = float(raw_val)
                    score_matrix[s_idx, i_idx] = max(0.0, min(max_m, num))
                except ValueError:
                    chosen = raw_val.upper()
                    option_tallies[i_idx][chosen] = option_tallies[i_idx].get(chosen, 0) + 1
                    score_matrix[s_idx, i_idx] = max_m if (correct_key and chosen == correct_key.upper()) else 0.0

    total_scores = np.sum(score_matrix, axis=1)
    max_total = sum(float(m.get("max_marks", 1.0) or 1.0) for m in items_meta)
    order_desc = np.argsort(-total_scores)
    k_group = max(1, int(round(0.27 * n_students)))
    top_idx = order_desc[:k_group]
    bot_idx = order_desc[-k_group:]

    alpha = _compute_cronbach_alpha(score_matrix)
    now = datetime.now(timezone.utc).isoformat()
    item_reports: list[dict[str, Any]] = []
    flagged_count = 0

    for i_idx, meta in enumerate(items_meta):
        max_m = float(meta.get("max_marks", 1.0) or 1.0)
        col_scores = score_matrix[:, i_idx]
        p_val = float(np.mean(col_scores)) / max_m
        p_top = float(np.mean(col_scores[top_idx])) / max_m
        p_bot = float(np.mean(col_scores[bot_idx])) / max_m
        d_val = p_top - p_bot

        # Point-biserial (corrected item-total correlation against rest score)
        rest_scores = total_scores - col_scores
        std_item = float(np.std(col_scores, ddof=1))
        std_rest = float(np.std(rest_scores, ddof=1))
        if std_item > 1e-9 and std_rest > 1e-9:
            r_pb = float(np.corrcoef(col_scores, rest_scores)[0, 1])
        else:
            r_pb = 0.0
        if math.isnan(r_pb):
            r_pb = 0.0

        omission_rate = omitted_counts[i_idx] / n_students
        derived_diff = _derive_difficulty(p_val)
        tagged_diff = meta.get("tagged_difficulty", "medium")

        # Distractor efficiency
        distractor_stats: dict[str, dict[str, Any]] = {}
        non_functional: list[str] = []
        correct_key = str(meta.get("correct_key", "")).strip().upper()
        for opt in meta.get("option_keys", list(option_tallies[i_idx].keys())):
            cnt = option_tallies[i_idx].get(opt, 0)
            pct = round((cnt / n_students) * 100.0, 1)
            is_corr = opt == correct_key
            functional = True if is_corr else (pct >= 5.0)
            if not is_corr and not functional:
                non_functional.append(opt)
            distractor_stats[opt] = {"count": cnt, "percent": pct, "is_correct": is_corr, "functional": functional}

        flags: list[str] = []
        if d_val < 0 or r_pb < -0.05:
            flags.append("negative_discrimination")
        elif d_val < 0.15:
            flags.append("low_discrimination")
        if p_val > 0.90:
            flags.append("too_easy")
        elif p_val < 0.15:
            flags.append("too_hard")
        if omission_rate > 0.25:
            flags.append("high_omission")
        if non_functional:
            flags.append("non_functional_distractor")
        if tagged_diff and derived_diff.value != tagged_diff:
            flags.append(f"difficulty_drift:{tagged_diff}->{derived_diff.value}")
        if flags:
            flagged_count += 1

        item_reports.append(
            {
                "col": meta["col"],
                "question_id": meta.get("question_id"),
                "max_marks": max_m,
                "difficulty_index_p": round(p_val, 3),
                "discrimination_d": round(d_val, 3),
                "point_biserial": round(r_pb, 3),
                "omission_rate": round(omission_rate, 3),
                "tagged_difficulty": tagged_diff,
                "derived_difficulty": derived_diff.value,
                "confidence": _confidence_level(n_students),
                "distractors": distractor_stats,
                "non_functional_distractors": non_functional,
                "flags": flags,
            }
        )

    pass_mark = 0.35 * max_total
    pass_count = int(np.sum(total_scores >= pass_mark))
    run_id = f"IA-{uuid.uuid4().hex[:8].upper()}"
    retention_exp = (datetime.now(timezone.utc) + timedelta(days=settings.retention_days_student_marks)).isoformat()

    report = {
        "run_id": run_id,
        "paper_id": paper_id,
        "title": title,
        "subject": subject,
        "grade": grade,
        "sample_size": n_students,
        "max_total_marks": max_total,
        "test_stats": {
            "mean": round(float(np.mean(total_scores)), 2),
            "median": round(float(np.median(total_scores)), 2),
            "std_dev": round(float(np.std(total_scores, ddof=1)), 2),
            "min": round(float(np.min(total_scores)), 2),
            "max": round(float(np.max(total_scores)), 2),
            "pass_rate_percent": round((pass_count / n_students) * 100.0, 1),
            "reliability_alpha_kr20": alpha,
            "flagged_item_count": flagged_count,
        },
        "items": item_reports,
        "retention_expires_at": retention_exp,
        "created_by": created_by,
        "created_at": now,
    }

    if save_run:
        with db_session(db_path) as conn:
            conn.execute(
                """
                INSERT INTO item_analysis_runs (
                    id, paper_id, title, subject, grade, sample_size,
                    retention_expires_at, payload_enc, created_by, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    run_id,
                    paper_id,
                    title,
                    subject,
                    grade,
                    n_students,
                    retention_exp,
                    encrypt_text(json.dumps(report, ensure_ascii=False)),
                    created_by,
                    now,
                ),
            )

    if calibrate_bank:
        calibrated_ids = calibrate_questions_from_report(item_reports, run_id=run_id, n_students=n_students, db_path=db_path)
        report["calibrated_question_ids"] = calibrated_ids

    return report


def calibrate_questions_from_report(
    item_reports: list[dict[str, Any]],
    run_id: str,
    n_students: int,
    db_path: Optional[Path] = None,
) -> list[str]:
    """Update EmpiricalStats inside matching QuestionRecords."""
    updated: list[str] = []
    now = datetime.now(timezone.utc).isoformat()
    with db_session(db_path) as conn:
        for item in item_reports:
            qid = item.get("question_id")
            if not qid:
                continue
            q = get_question(qid, db_path=db_path)
            if not q:
                continue
            hist = list(q.empirical_stats.history or [])
            hist.append(
                {
                    "run_id": run_id,
                    "sample_size": n_students,
                    "p": item["difficulty_index_p"],
                    "d": item["discrimination_d"],
                    "r_pb": item["point_biserial"],
                    "analyzed_at": now,
                }
            )
            q.empirical_stats = EmpiricalStats(
                sample_size=q.empirical_stats.sample_size + n_students,
                difficulty_index_p=item["difficulty_index_p"],
                discrimination_d=item["discrimination_d"],
                point_biserial=item["point_biserial"],
                omission_rate=item["omission_rate"],
                derived_difficulty=DifficultyLevel(item["derived_difficulty"]),
                confidence=_confidence_level(q.empirical_stats.sample_size + n_students),
                last_analyzed_at=now,
                history=hist[-10:],
            )
            q.updated_at = now
            conn.execute(
                "UPDATE questions SET payload_enc = ?, updated_at = ? WHERE id = ?",
                (encrypt_text(q.model_dump_json()), now, q.id),
            )
            updated.append(q.id)
    return updated


def build_items_meta_from_paper(paper: GeneratedPaper) -> list[dict[str, Any]]:
    meta: list[dict[str, Any]] = []
    for slot in paper.slots:
        q = slot.question
        corr = ""
        opt_keys: list[str] = []
        if q.options:
            opt_keys = [o.key for o in q.options]
            corr = next((o.key for o in q.options if o.is_correct), "")
        meta.append(
            {
                "col": f"Q{slot.q_number}",
                "question_id": q.id,
                "max_marks": q.marks,
                "correct_key": corr or q.correct_answer.en,
                "tagged_difficulty": q.difficulty.value,
                "option_keys": opt_keys,
            }
        )
    return meta


def list_item_analysis_runs(limit: int = 30, db_path: Optional[Path] = None) -> list[dict[str, Any]]:
    with db_session(db_path) as conn:
        rows = conn.execute(
            """
            SELECT id, paper_id, title, subject, grade, sample_size, retention_expires_at, created_by, created_at
            FROM item_analysis_runs
            ORDER BY created_at DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]


def get_item_analysis_run(run_id: str, db_path: Optional[Path] = None) -> Optional[dict[str, Any]]:
    with db_session(db_path) as conn:
        row = conn.execute("SELECT payload_enc FROM item_analysis_runs WHERE id = ?", (run_id,)).fetchone()
        if not row:
            return None
        return json.loads(decrypt_text(row["payload_enc"]))


def delete_item_analysis_run(run_id: str, db_path: Optional[Path] = None) -> bool:
    with db_session(db_path) as conn:
        cur = conn.execute("DELETE FROM item_analysis_runs WHERE id = ?", (run_id,))
        return cur.rowcount > 0


def purge_expired_item_analysis_runs(db_path: Optional[Path] = None) -> int:
    now = datetime.now(timezone.utc).isoformat()
    with db_session(db_path) as conn:
        cur = conn.execute("DELETE FROM item_analysis_runs WHERE retention_expires_at < ?", (now,))
        return cur.rowcount
