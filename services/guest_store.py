"""Ephemeral in-memory store for Guest Mode (never persisted to SQLite)."""

from datetime import datetime, timezone
from threading import Lock
from typing import Dict, List

_LOCK = Lock()
_GUEST_WORKSPACES: Dict[str, Dict] = {}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _new_workspace() -> Dict:
    return {
        "next_id": 1,
        "subjects": [],          # list of dicts
        "source_papers": [],     # list of dicts
        "pyqs": [],              # list of dicts
        "bookmarks": {},         # pyq_id -> {notes, created_at}
        "pyq_progress": {},      # pyq_id -> {status, updated_at}
        "generated_papers": [],  # list of dicts
        "tasks": [],             # list of dicts
        "timetable_sessions": [],# list of dicts
        "syllabus_units": [],    # list of dicts
        "cluster_overrides": [], # manual link/unlink overrides
        "ai_conversations": [],  # list of dicts with embedded messages
        "ai_key": "",            # optional temporary key set by guest
        "ai_model": "",          # optional temporary model set by guest
        "ai_questions_used": 0,  # enforces admin-configured guest AI limit
    }


def next_id(ws: Dict) -> int:
    val = ws["next_id"]
    ws["next_id"] += 1
    return val


def get_guest_workspace(guest_id: str) -> Dict:
    """Return or initialize the temporary in-memory workspace for `guest_id`."""
    with _LOCK:
        if guest_id not in _GUEST_WORKSPACES:
            _GUEST_WORKSPACES[guest_id] = _new_workspace()
        return _GUEST_WORKSPACES[guest_id]


def clear_guest_workspace(guest_id: str) -> None:
    """Discard temporary workspace data when leaving Guest Mode."""
    with _LOCK:
        _GUEST_WORKSPACES.pop(guest_id, None)


def now_iso() -> str:
    return _now_iso()
