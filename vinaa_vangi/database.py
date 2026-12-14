"""SQLite storage layer with at-rest Fernet encryption helpers for sensitive payloads,
version history, controlled vocabularies, and hash-chained audit logging.
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, Optional

from cryptography.fernet import Fernet

from vinaa_vangi.config import settings


def get_fernet() -> Fernet:
    return Fernet(settings.encryption_key.encode("ascii"))


def encrypt_text(plaintext: str) -> str:
    return get_fernet().encrypt(plaintext.encode("utf-8")).decode("ascii")


def decrypt_text(token: str) -> str:
    return get_fernet().decrypt(token.encode("ascii")).decode("utf-8")


def get_connection(db_path: Optional[Path] = None) -> sqlite3.Connection:
    target = db_path or settings.db_path
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


@contextmanager
def db_session(db_path: Optional[Path] = None) -> Iterator[sqlite3.Connection]:
    conn = get_connection(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    username TEXT UNIQUE NOT NULL,
    display_name TEXT NOT NULL,
    role TEXT NOT NULL,
    department TEXT NOT NULL DEFAULT 'General',
    password_hash TEXT NOT NULL,
    totp_secret TEXT DEFAULT '',
    totp_enabled INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS questions (
    id TEXT PRIMARY KEY,
    subject TEXT NOT NULL,
    grade TEXT NOT NULL,
    board TEXT NOT NULL,
    unit TEXT NOT NULL,
    chapter TEXT NOT NULL,
    topic TEXT NOT NULL,
    question_type TEXT NOT NULL,
    cognitive_level TEXT NOT NULL,
    difficulty TEXT NOT NULL,
    marks REAL NOT NULL,
    language TEXT NOT NULL,
    status TEXT NOT NULL,
    bank_scope TEXT NOT NULL DEFAULT 'school',
    department TEXT NOT NULL DEFAULT 'General',
    author_id TEXT NOT NULL,
    reviewer_id TEXT,
    second_reviewer_id TEXT,
    frozen_due_to_leak INTEGER NOT NULL DEFAULT 0,
    version INTEGER NOT NULL DEFAULT 1,
    search_text TEXT NOT NULL,
    payload_enc TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_questions_filter
    ON questions(status, subject, grade, chapter, cognitive_level, difficulty, question_type);

CREATE TABLE IF NOT EXISTS question_versions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    question_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    edited_by TEXT NOT NULL,
    change_summary TEXT NOT NULL,
    payload_enc TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY(question_id) REFERENCES questions(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS question_comments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    question_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    user_name TEXT NOT NULL,
    comment_type TEXT NOT NULL DEFAULT 'comment',
    body TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY(question_id) REFERENCES questions(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS vocabularies (
    key TEXT PRIMARY KEY,
    payload_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS blueprints (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    subject TEXT NOT NULL,
    grade TEXT NOT NULL,
    board TEXT NOT NULL,
    total_marks REAL NOT NULL,
    payload_json TEXT NOT NULL,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS papers (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    blueprint_id TEXT,
    subject TEXT NOT NULL,
    grade TEXT NOT NULL,
    set_code TEXT NOT NULL DEFAULT 'A',
    parent_paper_id TEXT,
    status TEXT NOT NULL DEFAULT 'draft',
    generated_by TEXT NOT NULL,
    approvers_json TEXT NOT NULL DEFAULT '[]',
    release_at TEXT,
    compromised INTEGER NOT NULL DEFAULT 0,
    random_seed INTEGER NOT NULL DEFAULT 42,
    snapshot_hash TEXT NOT NULL DEFAULT '',
    payload_enc TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS paper_versions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    paper_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    edited_by TEXT NOT NULL,
    change_summary TEXT NOT NULL,
    payload_enc TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY(paper_id) REFERENCES papers(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS share_tokens (
    token TEXT PRIMARY KEY,
    paper_id TEXT NOT NULL,
    resource_kind TEXT NOT NULL,
    created_by TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    used_at TEXT,
    revoked INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS paper_download_tokens (
    token TEXT PRIMARY KEY,
    paper_id TEXT NOT NULL,
    doc_kind TEXT NOT NULL,
    issued_to TEXT NOT NULL,
    device_hint TEXT NOT NULL DEFAULT 'browser',
    watermark_id TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    max_uses INTEGER NOT NULL DEFAULT 1,
    uses INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    user_id TEXT NOT NULL,
    user_name TEXT NOT NULL,
    role TEXT NOT NULL,
    action TEXT NOT NULL,
    resource_type TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    details_json TEXT NOT NULL,
    prev_hash TEXT NOT NULL,
    entry_hash TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS item_analysis_runs (
    id TEXT PRIMARY KEY,
    paper_id TEXT,
    title TEXT NOT NULL,
    subject TEXT NOT NULL,
    grade TEXT NOT NULL,
    sample_size INTEGER NOT NULL,
    retention_expires_at TEXT NOT NULL,
    payload_enc TEXT NOT NULL,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL
);
"""


def init_db(db_path: Optional[Path] = None) -> None:
    with db_session(db_path) as conn:
        conn.executescript(SCHEMA_SQL)
        # Lightweight forward-migration for existing runtime DBs
        paper_cols = {r["name"] for r in conn.execute("PRAGMA table_info(papers)").fetchall()}
        if "random_seed" not in paper_cols:
            conn.execute("ALTER TABLE papers ADD COLUMN random_seed INTEGER NOT NULL DEFAULT 42")
        if "snapshot_hash" not in paper_cols:
            conn.execute("ALTER TABLE papers ADD COLUMN snapshot_hash TEXT NOT NULL DEFAULT ''")
        row = conn.execute("SELECT key FROM vocabularies WHERE key = 'school_default'").fetchone()
        if not row:
            default_vocab = {
                "subjects": ["Mathematics", "Science", "Social Science", "Tamil", "English", "Computer Science"],
                "grades": ["Class 6", "Class 7", "Class 8", "Class 9", "Class 10", "Class 11", "Class 12"],
                "boards": ["Tamil Nadu State Board", "CBSE", "School Internal"],
                "chapters": {
                    "Mathematics": [
                        "Set Language",
                        "Real Numbers",
                        "Algebra",
                        "Geometry",
                        "Coordinate Geometry",
                        "Trigonometry",
                        "Mensuration",
                        "Statistics & Probability",
                    ],
                    "Science": [
                        "Measurement",
                        "Motion",
                        "Fluids",
                        "Electric Charge & Current",
                        "Magnetism & Electromagnetism",
                        "Light",
                        "Heat",
                        "Matter Around Us",
                        "Atomic Structure",
                        "Periodic Classification",
                        "Chemical Bonding",
                        "Acids, Bases & Salts",
                        "Animal & Plant Kingdom",
                        "Organization of Tissues",
                        "Environmental Science",
                    ],
                },
                "learning_outcomes": [
                    "LO-M9-01: Apply set operations and Venn diagrams",
                    "LO-M9-02: Factorize and evaluate algebraic polynomials",
                    "LO-M9-03: Solve linear and quadratic equations",
                    "LO-M9-04: Prove geometric properties of triangles and circles",
                    "LO-M9-05: Compute trigonometric ratios and mensuration volumes",
                    "LO-S9-01: Apply Newton's laws and kinematic equations",
                    "LO-S9-02: Explain atomic structure, bonding, and periodic trends",
                    "LO-S9-03: Balance chemical equations and classify acids/bases",
                    "LO-S9-04: Relate cell/tissue structure to physiological function",
                ],
                "cognitive_levels": ["remember", "understand", "apply", "analyse", "evaluate", "create"],
            }
            conn.execute(
                "INSERT INTO vocabularies(key, payload_json, updated_at) VALUES (?, ?, datetime('now'))",
                ("school_default", json.dumps(default_vocab, ensure_ascii=False)),
            )
