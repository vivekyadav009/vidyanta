"""Academic AI Tutor service powered by Google GenAI SDK with graceful degradation."""

import re
from abc import ABC, abstractmethod
from datetime import date
from typing import Dict, List, Optional
from flask import current_app, has_request_context, session
from models import AppSettings, PYQ, StudentProfile, Subject, Task, TimetableSession, db
from services.auth_helpers import get_current_user, resolve_user_semester, user_filter
from services.branding_service import get_platform_branding
from services.guest_store import get_guest_workspace
from services.pyq_analysis_service import get_top_repeated_topics

MODE_INSTRUCTIONS = {
    "Simple Explanation": (
        "Explain step-by-step in clear, student-friendly academic English. "
        "Include intuition, key definitions, and end with an 'AKTU Exam Tip' section."
    ),
    "2-Mark Answer": (
        "Format as a crisp AKTU Section A 2-mark answer (strictly 60 to 110 words). "
        "Be direct, accurate, and include a short formula or example if relevant."
    ),
    "7-Mark Answer": (
        "Format as a full AKTU Section B/C 7-mark university answer: use clear numbered headings, "
        "an ASCII diagram or flowchart where helpful, a worked step-by-step example, and time/space complexity or key advantages."
    ),
    "Exam Prep Coach": (
        "Act as a strategic AKTU B.Tech CSE Exam Prep Coach. Base your advice on the student's "
        "enrolled subjects, upcoming exam dates, pending tasks, today's study sessions, and repeated exam questions provided below."
    ),
}


def retrieve_relevant_pyqs(
    question: str, subject_code: Optional[str] = None, limit: int = 4, guest_ws: Optional[Dict] = None
) -> List[Dict]:
    """Retrieve the most relevant uploaded PYQs scoped to current user & active semester."""
    if guest_ws is not None:
        pool = guest_ws.get("pyqs", [])
        candidates = [q for q in pool if not subject_code or q["subject_code"] == subject_code]
        if not candidates:
            candidates = pool
        q_tokens = {tok for tok in re.findall(r"[a-z0-9]+", question.lower()) if len(tok) > 2}
        scored = []
        for item in candidates:
            haystack = f"{item.get('topic', '')} {item.get('question_text', '')} {item.get('subject_name', '')}".lower()
            item_tokens = set(re.findall(r"[a-z0-9]+", haystack))
            overlap = len(q_tokens & item_tokens)
            bonus = 1 if (subject_code and item.get("subject_code") == subject_code) else 0
            if overlap > 0 or bonus > 0:
                scored.append((overlap * 2 + bonus, item.get("year", 2025), item))
        scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
        return [row[2] for row in scored[:limit]]

    user = get_current_user() if has_request_context() else None
    sem_id, active_sem, _course = resolve_user_semester(user) if has_request_context() else (None, 3, "B.Tech CSE")
    base_q = PYQ.query.filter(user_filter(PYQ, user))
    if sem_id is not None:
        base_q = base_q.filter(PYQ.semester_id == sem_id)
    elif user is not None:
        base_q = base_q.filter(PYQ.user_id == user.id, PYQ.semester == active_sem)
    else:
        base_q = base_q.filter(False)

    query = base_q.filter_by(subject_code=subject_code) if subject_code else base_q
    candidates = query.all()
    if not candidates:
        candidates = base_q.all()

    q_tokens = {
        tok
        for tok in re.findall(r"[a-z0-9]+", question.lower())
        if len(tok) > 2
    }

    scored = []
    for item in candidates:
        haystack = f"{item.topic} {item.question_text} {item.subject_name}".lower()
        item_tokens = set(re.findall(r"[a-z0-9]+", haystack))
        overlap = len(q_tokens & item_tokens)
        bonus = 1 if (subject_code and item.subject_code == subject_code) else 0
        if overlap > 0 or bonus > 0:
            scored.append((overlap * 2 + bonus, item.year, item))

    scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
    return [
        {
            "id": row[2].id,
            "subject_code": row[2].subject_code,
            "year": row[2].year,
            "unit": row[2].unit,
            "marks": row[2].marks,
            "topic": row[2].topic,
            "question_text": row[2].question_text,
        }
        for row in scored[:limit]
    ]


def _build_coach_context(guest_ws: Optional[Dict] = None) -> str:
    """Gather student's subjects, tasks, today's sessions, and repeated PYQs."""
    today_str = date.today().isoformat()
    if guest_ws is not None:
        parts = ["=== GUEST STUDY SNAPSHOT ==="]
        for s in guest_ws.get("subjects", []):
            parts.append(f"- {s['code']} ({s['name']}): Exam {s.get('exam_date') or 'TBD'}, Readiness {s.get('preparation_percent', 0)}%")
        for t in [x for x in guest_ws.get("tasks", []) if x.get("status") == "pending"][:6]:
            parts.append(f"- [{t['priority'].upper()}] {t['title']} ({t.get('subject_code') or 'General'})")
        for sess in [x for x in guest_ws.get("timetable_sessions", []) if x.get("date") == today_str]:
            parts.append(f"- {sess['start_time']}-{sess['end_time']} {sess['subject_code']}: {sess['topic']}")
        return "\n".join(parts)

    user = get_current_user() if has_request_context() else None
    sem_id, active_sem, _course = resolve_user_semester(user) if has_request_context() else (None, 3, "B.Tech CSE")
    subj_q = Subject.query.filter(user_filter(Subject, user))
    if sem_id is not None:
        subj_q = subj_q.filter(Subject.semester_id == sem_id)
    else:
        subj_q = subj_q.filter(Subject.semester == active_sem)
    subjects = subj_q.order_by(Subject.exam_date.asc()).all()
    tasks = Task.query.filter(user_filter(Task, user), Task.status == "pending").all()
    today_sessions = TimetableSession.query.filter(
        user_filter(TimetableSession, user), TimetableSession.date == today_str
    ).all()
    repeated = get_top_repeated_topics(
        limit=6,
        semester=active_sem,
        semester_id=sem_id,
        user_id=user.id if user else None,
    )

    parts = ["=== STUDENT ACADEMIC SNAPSHOT ==="]
    if subjects:
        parts.append("Enrolled Subjects:")
        for s in subjects:
            parts.append(
                f"- {s.code} ({s.name}): Exam {s.exam_date or 'TBD'}, "
                f"Readiness {s.preparation_percent}%, Units {s.completed_units}/{s.total_units}, Difficulty {s.difficulty}/5"
            )
    if tasks:
        parts.append("\nPending Tasks:")
        for t in tasks[:6]:
            parts.append(f"- [{t.priority.upper()}] {t.title} ({t.subject_code or 'General'}, due {t.due_date or 'N/A'})")
    if today_sessions:
        parts.append("\nToday's Timetable Sessions:")
        for sess in today_sessions:
            status = "Done" if sess.completed else "Scheduled"
            parts.append(f"- {sess.start_time}-{sess.end_time} {sess.subject_code}: {sess.topic} ({status})")
    if repeated:
        parts.append("\nHigh-Frequency Repeated Exam Questions:")
        for rep in repeated:
            parts.append(f"- {rep['subject_code']} ({rep['label']}): {rep['topic']}")
    return "\n".join(parts)


class AiProvider(ABC):
    """Modular base class for Vidnyra providers."""

    @abstractmethod
    def is_configured(self) -> bool:
        """Return True if credentials are configured."""

    @abstractmethod
    def ask(
        self,
        question: str,
        mode: str = "Simple Explanation",
        subject_code: Optional[str] = None,
        history: Optional[List[Dict]] = None,
    ) -> Dict:
        """Generate an academic tutor answer grounded in uploaded exam papers."""


FALLBACK_GEMINI_MODELS = [
    "gemini-2.5-flash",
    "gemini-2.0-flash",
    "gemini-2.0-flash-lite",
    "gemini-1.5-flash",
]


def clean_api_key(raw: str) -> str:
    """Strip whitespace, quotes, or accidental GEMINI_API_KEY= prefix from pasted keys."""
    val = (raw or "").strip()
    if val.upper().startswith("GEMINI_API_KEY="):
        val = val.split("=", 1)[1].strip()
    if len(val) >= 2 and ((val[0] == '"' and val[-1] == '"') or (val[0] == "'" and val[-1] == "'")):
        val = val[1:-1].strip()
    return val


def clean_model_name(raw: str) -> str:
    """Normalize model identifier."""
    val = (raw or "gemini-2.5-flash").strip()
    if val.startswith("models/"):
        val = val[len("models/"):]
    return val or "gemini-2.5-flash"


class GeminiTutorProvider(AiProvider):
    """Vidnyra implementation backed by the official Google GenAI SDK."""

    def __init__(self, api_key: str = "", model: str = "gemini-2.5-flash", missing_reason: str = ""):
        self.api_key = clean_api_key(api_key)
        self.model = clean_model_name(model)
        self.missing_reason = missing_reason

    def is_configured(self) -> bool:
        return bool(self.api_key)

    def ask(
        self,
        question: str,
        mode: str = "Simple Explanation",
        subject_code: Optional[str] = None,
        history: Optional[List[Dict]] = None,
        guest_ws: Optional[Dict] = None,
    ) -> Dict:
        brand = get_platform_branding() if has_request_context() else {"name": "विद्यान्ता", "ai_name": "Vidnyra"}
        ai_label = brand["ai_name"]
        if not self.is_configured():
            reason = self.missing_reason or f"{ai_label} is not connected yet because no Gemini API key is configured."
            return {
                "answer": reason,
                "available": False,
                "provider": "Google Gemini",
                "model": self.model,
                "model_used": "",
                "cited_pyq_ids": [],
                "cited_pyqs": [],
            }

        cited_pyqs = retrieve_relevant_pyqs(question, subject_code=subject_code, limit=4, guest_ws=guest_ws)
        cited_pyq_ids = [q["id"] for q in cited_pyqs]

        mode_instruction = MODE_INSTRUCTIONS.get(mode, MODE_INSTRUCTIONS["Simple Explanation"])
        pyq_context_lines = []
        for idx, q in enumerate(cited_pyqs, start=1):
            u_lbl = f"Unit {q['unit']}" if q.get("unit") is not None else "Unit N/A"
            m_lbl = f"{q['marks']}M" if q.get("marks") is not None else "Marks N/A"
            pyq_context_lines.append(
                f"[PYQ #{idx} | {q['subject_code']} | {q['year']} | {u_lbl} | {m_lbl}] {q['question_text']}"
            )
        pyq_context = "\n".join(pyq_context_lines) if pyq_context_lines else "No direct PYQ match found in uploaded papers."

        coach_block = _build_coach_context(guest_ws=guest_ws) if mode == "Exam Prep Coach" else ""

        history_lines = []
        for msg in (history or [])[-6:]:
            role_label = "Student" if msg.get("role") == "user" else ai_label
            history_lines.append(f"{role_label}: {msg.get('content', '')[:500]}")
        history_text = "\n".join(history_lines)

        system_prompt = (
            f"You are {ai_label}, {brand['name']}'s academic AI tutor for university students. "
            "Be accurate, concise, exam-oriented, and never invent university paper citations.\n"
            f"Answer Mode: {mode}\n"
            f"Mode Instructions: {mode_instruction}\n"
            f"Subject Focus: {subject_code or 'All Semester Subjects'}\n\n"
            f"Relevant Exam Questions:\n{pyq_context}\n\n"
            f"{coach_block}"
        ).strip()

        user_prompt = (
            f"Recent Conversation:\n{history_text}\n\nStudent Question:\n{question}"
            if history_text
            else f"Student Question:\n{question}"
        )

        try:
            from google import genai
            from google.genai import errors as genai_errors
            from google.genai import types

            client = genai.Client(api_key=self.api_key)
            candidate_models = [self.model] + [m for m in FALLBACK_GEMINI_MODELS if m != self.model]

            last_exc = None
            used_model = self.model
            answer_text = ""

            for idx, cand_model in enumerate(candidate_models):
                try:
                    response = client.models.generate_content(
                        model=cand_model,
                        contents=user_prompt,
                        config=types.GenerateContentConfig(
                            system_instruction=system_prompt,
                            temperature=0.35,
                        ),
                    )
                    answer_text = (response.text or "").strip()
                    if answer_text:
                        used_model = cand_model
                        break
                except genai_errors.APIError as api_exc:
                    last_exc = api_exc
                    # If API key itself is invalid/unauthorized (400 INVALID_ARGUMENT / 401 / 403), fail immediately
                    msg_low = (api_exc.message or "").lower()
                    if api_exc.code in (400, 401, 403) and ("api key" in msg_low or "key" in msg_low or "permission" in msg_low):
                        raise
                    # On 404 (model not found) or 429 (quota on specific model), try next fallback model
                    if api_exc.code in (404, 429) and idx + 1 < len(candidate_models):
                        continue
                    raise

            if not answer_text:
                if last_exc:
                    raise last_exc
                raise RuntimeError("Empty response from AI service.")

            return {
                "answer": answer_text,
                "available": True,
                "provider": "Google Gemini",
                "model": used_model,
                "model_used": f"Google Gemini • {used_model}",
                "cited_pyq_ids": cited_pyq_ids,
                "cited_pyqs": cited_pyqs,
            }
        except Exception as exc:
            current_app.logger.warning("AI request failed: %s", exc)
            detail = getattr(exc, "message", None) or str(exc)
            code = getattr(exc, "code", None)
            if code and detail:
                reason = f"{ai_label} error ({code}): {detail}"
            elif detail:
                reason = f"{ai_label} error ({type(exc).__name__}): {detail}"
            else:
                reason = f"{ai_label} could not reach the model ({type(exc).__name__})."
            return {
                "answer": reason,
                "available": False,
                "provider": "Google Gemini",
                "model": self.model,
                "model_used": "",
                "cited_pyq_ids": [],
                "cited_pyqs": [],
            }

    @staticmethod
    def _format_unavailable_reply(question: str, reason: str, cited_pyqs: List[Dict]) -> str:
        lines = [reason]
        if cited_pyqs:
            lines.extend(["", f"### Related Exam Questions for \"{question[:80]}\""])
            for q in cited_pyqs:
                lines.append(
                    f"- **{q['subject_code']} ({q['year']} • Unit {q['unit']} • {q['marks']} Marks)**: {q['question_text']}"
                )
        return "\n".join(lines)


def get_effective_ai_config() -> Dict[str, str]:
    """
    Resolve effective AI API key and model.

    Rules:
    - Logged-in registered user: uses ONLY that user's own personal key/model (`student_profile`).
    - Guest Mode: uses temporary guest key if set by the guest, otherwise falls back to Admin Panel key/model (`app_settings` / `.env`).
    - Admin / Non-user context: uses Admin Panel key/model (`app_settings` / `.env`).
    """
    db_key = clean_api_key(AppSettings.get_value("gemini_api_key", ""))
    db_model = AppSettings.get_value("gemini_model", "").strip()
    env_key = clean_api_key(current_app.config.get("GEMINI_API_KEY") or "")
    env_model = clean_model_name(current_app.config.get("GEMINI_MODEL") or "gemini-2.5-flash")
    admin_key = db_key or env_key
    admin_model = clean_model_name(db_model) if db_model else env_model

    if has_request_context() and session.get("user_id"):
        user = db.session.get(StudentProfile, int(session["user_id"]))
        if user:
            u_key = clean_api_key(user.gemini_api_key or "")
            u_model = clean_model_name(user.gemini_model) if (user.gemini_model or "").strip() else "gemini-2.5-flash"
            return {
                "provider": "Google Gemini",
                "api_key": u_key,
                "model": u_model,
                "source": "user_profile",
                "missing_reason": "Please add your personal Gemini API key in Account & Profile → Personal AI Settings.",
            }

    if has_request_context() and session.get("guest_mode") and session.get("guest_id"):
        ws = get_guest_workspace(str(session["guest_id"]))
        g_key = clean_api_key(ws.get("ai_key", ""))
        g_model = clean_model_name(ws.get("ai_model", "")) if ws.get("ai_model", "").strip() else admin_model
        if g_key:
            return {
                "provider": "Google Gemini",
                "api_key": g_key,
                "model": g_model,
                "source": "guest_temp",
                "missing_reason": "",
            }
        return {
            "provider": "Google Gemini",
            "api_key": admin_key,
            "model": g_model,
            "source": "admin_for_guest",
            "missing_reason": "Guest AI is currently unavailable because no shared API key is configured. Add your temporary key in Guest Settings or ask Admin.",
        }

    return {
        "provider": "Google Gemini",
        "api_key": admin_key,
        "model": admin_model,
        "source": "admin_panel" if (db_key or db_model) else "env_config",
        "missing_reason": "AI Tutor is not connected yet because no Gemini API key is configured.",
    }


def test_gemini_connection(api_key: str, model: str) -> Dict:
    """Verify a Gemini API key and model with a lightweight prompt."""
    key = clean_api_key(api_key)
    mdl = clean_model_name(model)
    if not key:
        return {"ok": False, "error": "No Gemini API key provided to test."}
    try:
        from google import genai

        client = genai.Client(api_key=key)
        resp = client.models.generate_content(model=mdl, contents="Reply with OK.")
        text = (resp.text or "").strip()
        return {
            "ok": True,
            "model": mdl,
            "message": f"Connected to Google Gemini ({mdl}). Sample reply: {text[:60]}",
        }
    except Exception as exc:
        detail = getattr(exc, "message", None) or str(exc)
        code = getattr(exc, "code", None)
        return {
            "ok": False,
            "code": code,
            "error": f"Gemini API error ({code or type(exc).__name__}): {detail}",
        }


def list_available_gemini_models(api_key: str) -> Dict:
    """Fetch available Gemini generateContent models dynamically from Google GenAI SDK."""
    key = clean_api_key(api_key)
    if not key:
        return {"ok": False, "models": [], "error": "Enter or save a Gemini API key first to fetch models."}
    try:
        from google import genai

        client = genai.Client(api_key=key)
        models_out: List[Dict[str, str]] = []
        for m in client.models.list():
            name = clean_model_name(getattr(m, "name", "") or "")
            if not name or "gemini" not in name.lower():
                continue
            actions = getattr(m, "supported_actions", None) or []
            if actions and not any("generateContent" in str(a) for a in actions):
                continue
            disp = getattr(m, "display_name", None) or name
            models_out.append({"id": name, "display_name": disp})

        # Deduplicate while preserving order
        seen = set()
        unique_models: List[Dict[str, str]] = []
        for item in models_out:
            if item["id"] not in seen:
                seen.add(item["id"])
                unique_models.append(item)

        return {"ok": True, "models": unique_models}
    except Exception as exc:
        detail = getattr(exc, "message", None) or str(exc)
        code = getattr(exc, "code", None)
        return {
            "ok": False,
            "models": [],
            "error": f"Could not fetch models ({code or type(exc).__name__}): {detail}",
        }


def analyze_syllabus_with_admin_ai(raw_text: str) -> Dict:
    """
    Use the Admin-configured Gemini API key to accurately parse a syllabus
    into structured Unit 1..5 objects with clean titles and topics.
    """
    import json as _json

    db_key = clean_api_key(AppSettings.get_value("gemini_api_key", ""))
    env_key = clean_api_key(current_app.config.get("GEMINI_API_KEY") or "")
    admin_key = db_key or env_key
    db_model = AppSettings.get_value("gemini_model", "").strip()
    env_model = clean_model_name(current_app.config.get("GEMINI_MODEL") or "gemini-2.5-flash")
    model_name = clean_model_name(db_model) if db_model else env_model

    if not admin_key:
        return {"ok": False, "units": [], "error": "Admin AI key not configured."}

    prompt = (
        "Extract the university course syllabus below into clean JSON.\n"
        "Return ONLY valid JSON matching this schema:\n"
        '{"subject_code": "", "subject_name": "", "semester": 3, "units": ['
        '{"unit_number": 1, "unit_title": "Short Unit Title", "topics": ["Topic 1", "Topic 2"]}]}\n'
        "Rules:\n"
        "- Extract ALL units (typically Unit 1 to Unit 5) cleanly without merging units.\n"
        "- Split merged phrases into crisp individual topic names (no broken sentence fragments).\n"
        "- Ignore contact hours, CO tables, and reference book lists.\n\n"
        f"SYLLABUS TEXT:\n{raw_text[:12000]}"
    )

    try:
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=admin_key)
        resp = client.models.generate_content(
            model=model_name,
            contents=prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                temperature=0.1,
            ),
        )
        parsed = _json.loads((resp.text or "").strip())
        raw_units = parsed.get("units") or []
        clean_units = []
        for u in raw_units:
            u_num = int(u.get("unit_number") or (len(clean_units) + 1))
            u_title = str(u.get("unit_title") or f"Unit {u_num}").strip()[:180]
            topics = [str(t).strip() for t in (u.get("topics") or []) if len(str(t).strip()) >= 2]
            if topics:
                clean_units.append(
                    {
                        "unit_number": max(1, min(8, u_num)),
                        "unit_title": u_title,
                        "topics": topics,
                    }
                )
        if not clean_units:
            return {"ok": False, "units": [], "error": "AI returned empty units."}
        return {
            "ok": True,
            "units": sorted(clean_units, key=lambda x: x["unit_number"]),
            "detected_meta": {
                "subject_code": str(parsed.get("subject_code") or "").strip().upper(),
                "subject_name": str(parsed.get("subject_name") or "").strip(),
                "semester": parsed.get("semester"),
            },
            "analyzed_by": f"Admin AI ({model_name})",
        }
    except Exception as exc:
        current_app.logger.warning("Admin AI syllabus parsing failed, falling back: %s", exc)
        return {"ok": False, "units": [], "error": str(exc)}


def get_ai_provider() -> GeminiTutorProvider:
    """Instantiate configured Vidnyra provider for the current user or guest."""
    cfg = get_effective_ai_config()
    return GeminiTutorProvider(
        api_key=cfg["api_key"],
        model=cfg["model"],
        missing_reason=cfg.get("missing_reason", ""),
    )
