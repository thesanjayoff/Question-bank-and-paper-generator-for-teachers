"""Paper security, RBAC, 2FA (TOTP), hash-chained audit logs, time-locked release,
separation of duties, one-time share links, leak response, and encrypted backups.
"""

from __future__ import annotations

import hashlib
import io
import json
import secrets
import time
import uuid
import zipfile
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

import jwt
import pyotp

from vinaa_vangi.config import settings
from vinaa_vangi.database import db_session, decrypt_text, encrypt_text
from vinaa_vangi.models.paper import GeneratedPaper
from vinaa_vangi.services.blueprint_store import get_blueprint
from vinaa_vangi.services.parallel_forms import generate_emergency_alternate_paper
from vinaa_vangi.services.question_store import list_questions

# In-memory sliding-window rate limiter per actor/IP
_RATE_WINDOW: dict[str, list[float]] = defaultdict(list)

ROLE_PERMISSIONS: dict[str, set[str]] = {
    "author": {"question:read", "question:write", "question:import", "io:export_bank"},
    "reviewer": {"question:read", "question:write", "question:approve", "question:import", "io:export_bank", "paper:approve"},
    "exam_cell": {
        "question:read",
        "question:approve",
        "blueprint:write",
        "paper:generate",
        "paper:view",
        "paper:export",
        "paper:key_export",
        "paper:approve",
        "paper:lock",
        "paper:compromise",
        "analysis:run",
        "audit:read",
    },
    "admin": {
        "question:read",
        "question:write",
        "question:approve",
        "blueprint:write",
        "paper:generate",
        "paper:view",
        "paper:export",
        "paper:key_export",
        "paper:approve",
        "paper:lock",
        "paper:compromise",
        "analysis:run",
        "audit:read",
        "security:backup",
        "user:manage",
    },
    "read_only": {"question:read"},
}


def check_rate_limit(key: str, max_calls: int = 120, window_sec: int = 60) -> bool:
    now = time.time()
    hist = [t for t in _RATE_WINDOW[key] if now - t < window_sec]
    if len(hist) >= max_calls:
        _RATE_WINDOW[key] = hist
        return False
    hist.append(now)
    _RATE_WINDOW[key] = hist
    return True


def require_permission(role: str, permission: str) -> None:
    allowed = ROLE_PERMISSIONS.get(role, set())
    if permission not in allowed:
        raise PermissionError(f"Role '{role}' is not authorized for '{permission}'.")


def hash_password(password: str) -> str:
    return hashlib.sha256(f"vinaa-vangi-salt-2026:{password}".encode("utf-8")).hexdigest()


def seed_demo_users_if_empty(db_path: Optional[Path] = None) -> int:
    """Seed local school demo accounts (including TOTP 2FA secret for Exam Cell & Admin)."""
    with db_session(db_path) as conn:
        cnt = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        if cnt > 0:
            return 0
        now = datetime.now(timezone.utc).isoformat()
        demo_users = [
            ("author-1", "anitha", "Ms. Anitha R. (Author)", "author", "Mathematics", "demo-author", "", 0),
            ("reviewer-1", "kavitha", "Dr. Kavitha S. (HOD)", "reviewer", "Mathematics", "demo-reviewer", "", 0),
            ("reviewer-2", "senthil", "Mr. Senthil K. (Reviewer)", "reviewer", "Science", "demo-reviewer", "", 0),
            ("exam-1", "meena", "Meena K. (Exam Cell)", "exam_cell", "Examination", "demo-exam", "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP", 1),
            ("admin-1", "principal", "Dr. Rajan M. (Admin)", "admin", "Administration", "demo-admin", "NB2W45DFOIZANB2W45DFOIZANB2W45DF", 1),
            ("viewer-1", "guest", "Observer (Read-Only)", "read_only", "General", "demo-guest", "", 0),
        ]
        for uid, uname, dname, role, dept, pw, totp_sec, totp_on in demo_users:
            conn.execute(
                """
                INSERT INTO users (id, username, display_name, role, department, password_hash, totp_secret, totp_enabled, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (uid, uname, dname, role, dept, hash_password(pw), totp_sec, totp_on, now),
            )
        return len(demo_users)


def authenticate_user(
    username: str,
    password: str,
    totp_code: str = "",
    db_path: Optional[Path] = None,
) -> dict[str, Any]:
    pw_hash = hash_password(password)
    with db_session(db_path) as conn:
        row = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
    if not row or row["password_hash"] != pw_hash:
        append_audit_log(
            actor_id=username,
            actor_name=username,
            actor_role="unknown",
            action="login_failed",
            target_type="auth",
            target_id=username,
            details={"reason": "invalid_credentials"},
            db_path=db_path,
        )
        raise PermissionError("Invalid username or password.")

    if row["totp_enabled"] and row["role"] in ("exam_cell", "admin"):
        totp = pyotp.TOTP(row["totp_secret"])
        if not totp_code or not totp.verify(totp_code, valid_window=1):
            append_audit_log(
                actor_id=row["id"],
                actor_name=row["display_name"],
                actor_role=row["role"],
                action="login_failed",
                target_type="auth",
                target_id=row["id"],
                details={"reason": "invalid_2fa_totp"},
                db_path=db_path,
            )
            raise PermissionError("Valid 2FA TOTP code required for Exam Cell / Admin role.")

    exp = datetime.now(timezone.utc) + timedelta(hours=8)
    token = jwt.encode(
        {"sub": row["id"], "name": row["display_name"], "role": row["role"], "exp": exp},
        settings.jwt_secret,
        algorithm="HS256",
    )
    append_audit_log(
        actor_id=row["id"],
        actor_name=row["display_name"],
        actor_role=row["role"],
        action="login_success",
        target_type="auth",
        target_id=row["id"],
        db_path=db_path,
    )
    return {
        "token": token,
        "user": {
            "id": row["id"],
            "username": row["username"],
            "display_name": row["display_name"],
            "role": row["role"],
            "department": row["department"],
        },
    }


def decode_session_token(token: str) -> dict[str, Any]:
    return jwt.decode(token, settings.jwt_secret, algorithms=["HS256"])


def _compute_entry_hash(
    prev_hash: str,
    actor_id: str,
    action: str,
    target_type: str,
    target_id: str,
    details_json: str,
    created_at: str,
) -> str:
    raw = f"{prev_hash}|{actor_id}|{action}|{target_type}|{target_id}|{details_json}|{created_at}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def append_audit_log(
    actor_id: str,
    actor_name: str,
    actor_role: str,
    action: str,
    target_type: str,
    target_id: str,
    details: Optional[dict[str, Any]] = None,
    ip_address: str = "127.0.0.1",
    db_path: Optional[Path] = None,
) -> dict[str, Any]:
    now = datetime.now(timezone.utc).isoformat()
    merged_details = dict(details or {})
    if ip_address:
        merged_details.setdefault("ip_address", ip_address)
    details_json = json.dumps(merged_details, sort_keys=True)
    with db_session(db_path) as conn:
        last = conn.execute("SELECT entry_hash FROM audit_logs ORDER BY id DESC LIMIT 1").fetchone()
        prev_hash = last["entry_hash"] if last else ("0" * 64)
        entry_hash = _compute_entry_hash(prev_hash, actor_id, action, target_type, target_id, details_json, now)
        conn.execute(
            """
            INSERT INTO audit_logs (
                timestamp, user_id, user_name, role, action, resource_type,
                resource_id, details_json, prev_hash, entry_hash
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                now,
                actor_id,
                actor_name,
                actor_role,
                action,
                target_type,
                target_id,
                details_json,
                prev_hash,
                entry_hash,
            ),
        )
    return {"prev_hash": prev_hash, "entry_hash": entry_hash, "timestamp": now}


def verify_audit_chain(db_path: Optional[Path] = None) -> dict[str, Any]:
    with db_session(db_path) as conn:
        rows = conn.execute("SELECT * FROM audit_logs ORDER BY id ASC").fetchall()
    expected_prev = "0" * 64
    for idx, r in enumerate(rows):
        if r["prev_hash"] != expected_prev:
            return {"valid": False, "broken_at_id": r["id"], "checked_entries": idx}
        recomputed = _compute_entry_hash(
            r["prev_hash"],
            r["user_id"],
            r["action"],
            r["resource_type"],
            r["resource_id"],
            r["details_json"],
            r["timestamp"],
        )
        if recomputed != r["entry_hash"]:
            return {"valid": False, "broken_at_id": r["id"], "checked_entries": idx}
        expected_prev = r["entry_hash"]
    return {"valid": True, "checked_entries": len(rows)}


def list_audit_logs_and_alerts(limit: int = 100, db_path: Optional[Path] = None) -> dict[str, Any]:
    with db_session(db_path) as conn:
        rows = conn.execute("SELECT * FROM audit_logs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        logs = [dict(r) for r in rows]

    alerts: list[dict[str, str]] = []
    failed_counts: dict[str, int] = defaultdict(int)
    export_counts: dict[str, int] = defaultdict(int)
    for entry in logs:
        if entry["action"] == "login_failed":
            failed_counts[entry["user_id"]] += 1
        if entry["action"] in ("export_paper", "export_key", "print_paper"):
            export_counts[entry["user_id"]] += 1
            try:
                hr = datetime.fromisoformat(entry["timestamp"]).astimezone().hour
                if hr < 6 or hr >= 21:
                    alerts.append(
                        {
                            "severity": "warning",
                            "message": f"After-hours access ({hr:02d}:00) by {entry['user_name']} on {entry['resource_id']}.",
                        }
                    )
            except Exception:
                pass

    for uid, cnt in failed_counts.items():
        if cnt >= 3:
            alerts.append({"severity": "high", "message": f"Repeated failed logins ({cnt}) detected for '{uid}'."})
    for uid, cnt in export_counts.items():
        if cnt >= 5:
            alerts.append({"severity": "warning", "message": f"High export volume ({cnt} downloads) by '{uid}'."})

    chain = verify_audit_chain(db_path=db_path)
    if not chain["valid"]:
        alerts.insert(0, {"severity": "critical", "message": f"Audit log hash chain broken at entry #{chain['broken_at_id']}!"})

    return {"chain_status": chain, "alerts": alerts, "logs": logs}


def check_time_lock_access(paper: GeneratedPaper, now: Optional[datetime] = None) -> dict[str, Any]:
    if paper.compromised:
        return {"unlocked": False, "reason": "Paper is marked COMPROMISED and access is revoked.", "seconds_remaining": None}
    if not paper.release_at:
        return {"unlocked": True, "reason": "No time-lock set.", "seconds_remaining": 0}
    cur = now or datetime.now(timezone.utc)
    rel = datetime.fromisoformat(paper.release_at.replace("Z", "+00:00"))
    if cur < rel:
        rem = int((rel - cur).total_seconds())
        return {
            "unlocked": False,
            "reason": f"Time-locked until {paper.release_at}.",
            "seconds_remaining": rem,
        }
    return {"unlocked": True, "reason": "Release window reached.", "seconds_remaining": 0}


def approve_paper_separation_of_duties(
    paper: GeneratedPaper,
    actor_id: str,
    actor_name: str,
    actor_role: str,
    require_two_person: bool = True,
) -> GeneratedPaper:
    require_permission(actor_role, "paper:approve")
    if require_two_person and actor_id == paper.generated_by and len(paper.approvers) == 0:
        raise PermissionError(
            "Separation of duties: the user who generated this paper cannot be its sole approver."
        )
    if any(a["actor_id"] == actor_id for a in paper.approvers):
        raise PermissionError("This user has already recorded an approval for this paper.")

    paper.approvers.append(
        {"actor_id": actor_id, "actor_name": actor_name, "role": actor_role, "approved_at": datetime.now(timezone.utc).isoformat()}
    )
    if require_two_person and len(paper.approvers) < 2:
        paper.status = "pending_second_approval"
    else:
        paper.status = "approved"
    paper.updated_at = datetime.now(timezone.utc).isoformat()
    return paper


def create_one_time_share_token(
    paper_id: str,
    resource_kind: str,
    created_by: str,
    ttl_seconds: int = 600,
    db_path: Optional[Path] = None,
) -> dict[str, Any]:
    token = secrets.token_urlsafe(24)
    now = datetime.now(timezone.utc)
    exp = (now + timedelta(seconds=ttl_seconds)).isoformat()
    with db_session(db_path) as conn:
        conn.execute(
            """
            INSERT INTO share_tokens (token, paper_id, resource_kind, created_by, expires_at, used_at, revoked, created_at)
            VALUES (?, ?, ?, ?, ?, NULL, 0, ?)
            """,
            (token, paper_id, resource_kind, created_by, exp, now.isoformat()),
        )
    return {"token": token, "expires_at": exp, "one_time": True}


def consume_one_time_share_token(token: str, db_path: Optional[Path] = None) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    with db_session(db_path) as conn:
        row = conn.execute("SELECT * FROM share_tokens WHERE token = ?", (token,)).fetchone()
        if not row:
            raise PermissionError("Invalid share token.")
        if row["revoked"]:
            raise PermissionError("Share link has been revoked.")
        if row["used_at"]:
            raise PermissionError("One-time share link has already been consumed.")
        if now > datetime.fromisoformat(row["expires_at"].replace("Z", "+00:00")):
            raise PermissionError("Share link has expired.")
        conn.execute("UPDATE share_tokens SET used_at = ? WHERE token = ?", (now.isoformat(), token))
        return {"paper_id": row["paper_id"], "resource_kind": row["resource_kind"]}


def mark_paper_compromised_and_rotate(
    paper: GeneratedPaper,
    actor_id: str,
    actor_name: str,
    actor_role: str,
    db_path: Optional[Path] = None,
) -> dict[str, Any]:
    """One-action leak response: revoke tokens, freeze questions, mark compromised, generate alternate."""
    require_permission(actor_role, "paper:compromise")
    now = datetime.now(timezone.utc).isoformat()
    paper.compromised = True
    paper.status = "compromised"
    paper.updated_at = now

    affected_qids = [s.question.id for s in paper.slots] + [
        s.or_alternative.id for s in paper.slots if s.or_alternative
    ]
    with db_session(db_path) as conn:
        conn.execute(
            "UPDATE papers SET compromised = 1, status = 'compromised', payload_enc = ?, updated_at = ? WHERE id = ?",
            (encrypt_text(paper.model_dump_json()), now, paper.id),
        )
        conn.execute("UPDATE share_tokens SET revoked = 1 WHERE paper_id = ?", (paper.id,))
        for qid in affected_qids:
            q_row = conn.execute("SELECT payload_enc FROM questions WHERE id = ?", (qid,)).fetchone()
            if q_row:
                q_data = json.loads(decrypt_text(q_row["payload_enc"]))
                q_data["frozen_due_to_leak"] = True
                q_data["updated_at"] = now
                conn.execute(
                    "UPDATE questions SET frozen_due_to_leak = 1, payload_enc = ?, updated_at = ? WHERE id = ?",
                    (encrypt_text(json.dumps(q_data, ensure_ascii=False)), now, qid),
                )
            else:
                conn.execute("UPDATE questions SET frozen_due_to_leak = 1 WHERE id = ?", (qid,))

    append_audit_log(
        actor_id=actor_id,
        actor_name=actor_name,
        actor_role=actor_role,
        action="compromise_paper",
        target_type="paper",
        target_id=paper.id,
        details={"frozen_questions": len(affected_qids)},
        db_path=db_path,
    )

    alt_result = None
    if paper.blueprint_id:
        bp = get_blueprint(paper.blueprint_id, db_path=db_path)
        if bp:
            bank = list_questions(subject=paper.subject, grade=paper.grade, limit=5000, db_path=db_path)
            alt_result = generate_emergency_alternate_paper(paper, bp, bank, actor_id=actor_id)

    checklist = [
        "1. Paper marked COMPROMISED; all active download/print links revoked.",
        f"2. {len(affected_qids)} question(s) frozen from future generation until HOD review.",
        "3. Collect printed/distributed copies and record serial watermarks via Verify Watermark.",
        "4. Issue the zero-overlap Emergency Alternate Paper under fresh 2-person approval.",
    ]
    return {
        "compromised_paper_id": paper.id,
        "frozen_question_count": len(affected_qids),
        "alternate_paper_result": alt_result,
        "checklist": checklist,
    }


def export_encrypted_backup(db_path: Optional[Path] = None) -> bytes:
    """Create a Fernet-encrypted JSON snapshot backup of the full database tables."""
    with db_session(db_path) as conn:
        tables = {}
        for t in ("questions", "question_versions", "blueprints", "papers", "paper_versions", "item_analysis_runs", "audit_logs"):
            rows = conn.execute(f"SELECT * FROM {t}").fetchall()
            tables[t] = [dict(r) for r in rows]
    payload = json.dumps({"version": 1, "exported_at": datetime.now(timezone.utc).isoformat(), "tables": tables})
    return encrypt_text(payload).encode("utf-8")


def restore_encrypted_backup(encrypted_blob: bytes, db_path: Optional[Path] = None) -> dict[str, int]:
    plaintext = decrypt_text(encrypted_blob.decode("utf-8"))
    data = json.loads(plaintext)
    tables = data.get("tables", {})
    counts: dict[str, int] = {}
    with db_session(db_path) as conn:
        for t, rows in tables.items():
            if not isinstance(rows, list) or not rows:
                counts[t] = 0
                continue
            cols = list(rows[0].keys())
            placeholders = ", ".join("?" for _ in cols)
            col_list = ", ".join(cols)
            conn.execute(f"DELETE FROM {t}")
            for r in rows:
                conn.execute(
                    f"INSERT INTO {t} ({col_list}) VALUES ({placeholders})",
                    tuple(r[c] for c in cols),
                )
            counts[t] = len(rows)
    return counts
