"""Central configuration for the application.

Keep APP_NAME as a single constant so the product can be renamed cleanly.
"""

from __future__ import annotations

import os
import secrets
from pathlib import Path
from pydantic_settings import BaseSettings

APP_NAME = "Vinaa Vangi"
APP_NAME_TA = "வினா வங்கி"
APP_TAGLINE_EN = "Bilingual School Question Bank & Paper Generator"
APP_TAGLINE_TA = "இருமொழி பள்ளி வினா வங்கி மற்றும் வினாத்தாள் உருவாக்கி"

BASE_DIR = Path(__file__).resolve().parent.parent


def _load_or_create_local_key(key_path: Path) -> str:
    """Load an external encryption key from env or a git-ignored local keyfile."""
    env_key = os.getenv("VINAA_ENCRYPTION_KEY", "").strip()
    if env_key:
        return env_key
    key_path.parent.mkdir(parents=True, exist_ok=True)
    if key_path.exists():
        return key_path.read_text(encoding="utf-8").strip()
    from cryptography.fernet import Fernet

    generated = Fernet.generate_key().decode("ascii")
    key_path.write_text(generated, encoding="utf-8")
    return generated


def _load_or_create_jwt_secret(secret_path: Path) -> str:
    env_secret = os.getenv("VINAA_JWT_SECRET", "").strip()
    if env_secret:
        return env_secret
    secret_path.parent.mkdir(parents=True, exist_ok=True)
    if secret_path.exists():
        return secret_path.read_text(encoding="utf-8").strip()
    generated = secrets.token_urlsafe(48)
    secret_path.write_text(generated, encoding="utf-8")
    return generated


class Settings(BaseSettings):
    app_name: str = APP_NAME
    app_name_ta: str = APP_NAME_TA
    mode: str = os.getenv("VINAA_MODE", "school")  # "local" (single-teacher offline) or "school" (multi-user RBAC)
    air_gapped: bool = os.getenv("VINAA_AIR_GAPPED", "false").lower() == "true"
    db_path: Path = Path(os.getenv("VINAA_DB_PATH", str(BASE_DIR / "data" / "runtime" / "vinaa_vangi.db")))
    backup_dir: Path = Path(os.getenv("VINAA_BACKUP_DIR", str(BASE_DIR / "data" / "backups")))
    key_file: Path = Path(os.getenv("VINAA_KEY_FILE", str(BASE_DIR / "data" / "runtime" / "master.key")))
    jwt_secret_file: Path = Path(os.getenv("VINAA_JWT_SECRET_FILE", str(BASE_DIR / "data" / "runtime" / "jwt.key")))
    retention_days_student_marks: int = int(os.getenv("VINAA_RETENTION_DAYS", "180"))
    require_second_reviewer_for_papers: bool = os.getenv("VINAA_TWO_PERSON_APPROVAL", "true").lower() == "true"
    # Optional AI configuration (off by default)
    ai_enabled: bool = os.getenv("VINAA_AI_ENABLED", "false").lower() == "true"
    ai_provider_url: str = os.getenv("VINAA_AI_PROVIDER_URL", "")
    ai_api_key: str = os.getenv("VINAA_AI_API_KEY", "")
    ai_model: str = os.getenv("VINAA_AI_MODEL", "llama3.1:8b")
    max_upload_bytes: int = int(os.getenv("VINAA_MAX_UPLOAD_BYTES", str(10 * 1024 * 1024)))
    rate_limit_per_minute: int = int(os.getenv("VINAA_RATE_LIMIT_PER_MIN", "180"))

    @property
    def encryption_key(self) -> str:
        return _load_or_create_local_key(self.key_file)

    @property
    def jwt_secret(self) -> str:
        return _load_or_create_jwt_secret(self.jwt_secret_file)


settings = Settings()
