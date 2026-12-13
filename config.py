"""Configuration loader for VIDYANTA."""

import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
INSTANCE_DIR = BASE_DIR / "instance"
INSTANCE_DIR.mkdir(parents=True, exist_ok=True)

load_dotenv(BASE_DIR / ".env")

APP_ENV = (os.getenv("APP_ENV") or "development").strip().lower()
if APP_ENV == "production":
    if not os.getenv("SECRET_KEY"):
        raise RuntimeError("SECRET_KEY must be configured when APP_ENV=production.")
    if not os.getenv("ADMIN_PASSWORD") or os.getenv("ADMIN_PASSWORD") == "vidyanta-admin":
        raise RuntimeError("Set a non-default ADMIN_PASSWORD when APP_ENV=production.")


class Config:
    """Application configuration loaded from environment variables and defaults."""

    SECRET_KEY = os.getenv("SECRET_KEY") or "scholara-local-academic-assistant-secret"
    APP_ENV = APP_ENV
    PORT = int(os.getenv("PORT", "5000"))
    GEMINI_API_KEY = (os.getenv("GEMINI_API_KEY") or "").strip()
    GEMINI_MODEL = (os.getenv("GEMINI_MODEL") or "gemini-2.5-flash").strip()
    ADMIN_PASSWORD = (os.getenv("ADMIN_PASSWORD") or "vidyanta-admin").strip()

    # Centralized default platform branding (editable via env or Admin Branding Settings)
    PLATFORM_NAME = (os.getenv("PLATFORM_NAME") or "विद्यान्ता").strip()
    PLATFORM_TAGLINE = (os.getenv("PLATFORM_TAGLINE") or "Semester-Aware Academic & PYQ Platform").strip()
    PLATFORM_LOGO_TEXT = (os.getenv("PLATFORM_LOGO_TEXT") or "विद्यान्ता").strip()
    PLATFORM_AI_NAME = (os.getenv("PLATFORM_AI_NAME") or "Vidnyra").strip()
    PLATFORM_FAVICON_COLOR = (os.getenv("PLATFORM_FAVICON_COLOR") or "#1D4ED8").strip()

    DB_PATH = INSTANCE_DIR / "scholara.db"
    SQLALCHEMY_DATABASE_URI = os.getenv(
        "DATABASE_URL", f"sqlite:///{DB_PATH.as_posix()}"
    )
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    JSON_SORT_KEYS = False
    MAX_CONTENT_LENGTH = 4 * 1024 * 1024  # 4 MB max upload size
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.getenv(
        "SESSION_COOKIE_SECURE", str(APP_ENV == "production")
    ).strip().lower() in {"1", "true", "yes", "on"}


class TestConfig(Config):
    """Configuration used during automated pytest runs."""

    TESTING = True
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
