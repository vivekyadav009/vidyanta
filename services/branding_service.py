"""Centralized platform branding service (editable from Admin & environment config)."""

from pathlib import Path
from typing import Dict
from flask import current_app
from models import AppSettings


def get_platform_branding() -> Dict[str, str]:
    """Return centralized branding settings from AppSettings with Config fallback."""
    cfg = current_app.config if current_app else {}
    name = (
        AppSettings.get_value("platform_name", "").strip()
        or str(cfg.get("PLATFORM_NAME") or "विद्यान्ता").strip()
    )
    tagline = (
        AppSettings.get_value("platform_tagline", "").strip()
        or str(cfg.get("PLATFORM_TAGLINE") or "Semester-Aware Academic & PYQ Platform").strip()
    )
    logo_text = (
        AppSettings.get_value("platform_logo_text", "").strip()
        or str(cfg.get("PLATFORM_LOGO_TEXT") or "विद्यान्ता").strip()
    )
    ai_name = (
        AppSettings.get_value("platform_ai_name", "").strip()
        or str(cfg.get("PLATFORM_AI_NAME") or "Vidnyra").strip()
    )
    favicon_color = (
        AppSettings.get_value("platform_favicon_color", "").strip()
        or str(cfg.get("PLATFORM_FAVICON_COLOR") or "#1D4ED8").strip()
    )
    favicon_filename = AppSettings.get_value("platform_favicon_filename", "").strip()
    favicon_mime = AppSettings.get_value("platform_favicon_mime", "").strip()
    if not favicon_mime:
        favicon_mime = "image/png"
    return {
        "name": name,
        "tagline": tagline,
        "logo_text": logo_text[:24],
        "ai_name": ai_name,
        "favicon_color": favicon_color,
        "favicon_filename": favicon_filename,
        "favicon_mime": favicon_mime,
        "favicon_configured": bool(favicon_filename),
    }


def get_uploaded_favicon() -> Path | None:
    """Return the configured uploaded favicon path, if it exists."""
    filename = AppSettings.get_value("platform_favicon_filename", "").strip()
    if not filename:
        return None
    upload_dir = Path(current_app.instance_path) / "uploads"
    favicon_path = upload_dir / filename
    if favicon_path.name != filename or not favicon_path.is_file():
        return None
    return favicon_path
