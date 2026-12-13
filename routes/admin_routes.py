"""Admin panel routes for dashboard KPIs, Semester/Academic/User management, AI config, and branding."""

import time
import hashlib
import json
from pathlib import Path
from functools import wraps
from flask import Blueprint, current_app, jsonify, render_template, request, session
from sqlalchemy import or_
from werkzeug.security import check_password_hash, generate_password_hash
from services.txt_parser_service import (
    extract_paper_metadata,
    extract_text_from_pdf_bytes,
    infer_question_type,
    infer_topic,
    normalize_concept_key,
    parse_question_paper_text,
    parse_syllabus_text,
)
from models import (
    db,
    AIConversation,
    AIMessage,
    AppSettings,
    Bookmark,
    GeneratedPaper,
    PYQ,
    PYQProgress,
    Semester,
    SourcePaper,
    StudentProfile,
    Subject,
    SyllabusUnit,
    Task,
    TimetableSession,
)
from services.ai_service import (
    clean_api_key,
    clean_model_name,
    get_effective_ai_config,
    list_available_gemini_models,
    test_gemini_connection,
)
from services.branding_service import get_platform_branding

admin_bp = Blueprint("admin", __name__)


def _get_admin_timeout_minutes() -> int:
    raw = AppSettings.get_value("admin_session_timeout_minutes", "1").strip()
    try:
        val = int(raw)
        return max(1, min(1440, val))
    except ValueError:
        return 1


def _get_guest_ai_limit() -> int:
    raw = AppSettings.get_value("guest_ai_limit", "5").strip()
    try:
        val = int(raw)
        return max(0, min(1000, val))
    except ValueError:
        return 5


def _is_admin_session_valid() -> tuple:
    """Return (is_valid, expired, remaining_seconds)."""
    if not session.get("is_admin"):
        return (False, False, 0)
    timeout_sec = _get_admin_timeout_minutes() * 60
    last_active = float(session.get("admin_last_active") or 0)
    elapsed = time.time() - last_active
    if last_active <= 0 or elapsed > timeout_sec:
        session.pop("is_admin", None)
        session.pop("admin_last_active", None)
        return (False, True, 0)
    return (True, False, max(0, int(timeout_sec - elapsed)))


def _admin_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        valid, expired, _rem = _is_admin_session_valid()
        if not valid:
            msg = (
                "Admin session expired. Please unlock again."
                if expired
                else "Admin authentication required."
            )
            return jsonify({"error": msg, "expired": expired}), 401
        session["admin_last_active"] = time.time()
        return fn(*args, **kwargs)

    return wrapper


def _verify_admin_password(password: str) -> bool:
    stored_hash = AppSettings.get_value("admin_password_hash", "").strip()
    if stored_hash:
        return check_password_hash(stored_hash, password)
    expected = current_app.config.get("ADMIN_PASSWORD", "vidyanta-admin")
    return bool(password and password == expected)


def _read_uploaded_academic_text():
    """Read an uploaded .pdf/.txt file or supplied raw text and return its text and name."""
    if "file" not in request.files or not request.files["file"].filename:
        data = request.get_json(silent=True) or {}
        raw_text = str(data.get("raw_text") or "")
        filename = str(data.get("filename") or "upload.txt")
    else:
        uploaded = request.files["file"]
        filename = (uploaded.filename or "").strip()
        if not filename.lower().endswith((".pdf", ".txt")):
            return None, filename, "Only .pdf and .txt files are allowed."
        raw_bytes = uploaded.read()
        if not raw_bytes:
            return None, filename, "The uploaded file is empty."
        if filename.lower().endswith(".pdf") or raw_bytes[:4] == b"%PDF":
            try:
                raw_text = extract_text_from_pdf_bytes(raw_bytes)
            except Exception as exc:
                return None, filename, f"Could not read PDF file: {exc}"
        else:
            try:
                raw_text = raw_bytes.decode("utf-8")
            except UnicodeDecodeError:
                raw_text = raw_bytes.decode("latin-1", errors="replace")
    if not raw_text.strip():
        return None, filename, "Upload a readable .pdf/.txt file or provide text."
    return raw_text, filename[:255], None


def _resolve_shared_upload_subject(data):
    """Validate semester and subject metadata for an admin-owned shared upload."""
    code = str(data.get("subject_code") or "").strip().upper()[:32]
    name = str(data.get("subject_name") or "").strip()[:160]
    if not code or not name:
        return None, None, "Subject Code and Subject Name are required."

    try:
        semester_id = int(data.get("semester_id") or 0)
    except (TypeError, ValueError):
        return None, None, "Please select a valid semester."
    semester = db.session.get(Semester, semester_id)
    if semester is None:
        return None, None, "Selected semester does not exist."
    if semester.status != "active":
        return None, None, f"Uploads are blocked because {semester.name} is currently {semester.status}."
    return semester, (code, name), None


def _mask_key(api_key: str) -> str:
    if not api_key:
        return "Not configured"
    if len(api_key) <= 6:
        return "••••••"
    return f"••••••{api_key[-4:]}"


def _semester_with_counts(sem: Semester) -> dict:
    subj_count = Subject.query.filter_by(semester_id=sem.id).count()
    paper_count = SourcePaper.query.filter_by(semester_id=sem.id).count()
    pyq_count = PYQ.query.filter_by(semester_id=sem.id).count()
    syl_count = SyllabusUnit.query.filter_by(semester_id=sem.id).count()
    return {
        **sem.to_dict(),
        "subjects_count": subj_count,
        "papers_count": paper_count,
        "pyqs_count": pyq_count,
        "syllabus_count": syl_count,
    }


@admin_bp.get("/admin")
def admin_page():
    """Render the standalone Admin Portal HTML page."""
    return render_template("admin.html")


@admin_bp.get("/api/admin/status")
def admin_status():
    """Return admin session state, KPIs, semesters, subjects, papers, users, AI config, and branding."""
    valid, expired, remaining_sec = _is_admin_session_valid()
    if not valid:
        return jsonify({"is_admin": False, "expired": expired, "branding": get_platform_branding()})

    ai_cfg = get_effective_ai_config()
    recent_ai = (
        AIMessage.query.filter_by(role="assistant")
        .order_by(AIMessage.id.desc())
        .limit(8)
        .all()
    )

    semesters = Semester.query.order_by(Semester.course.asc(), Semester.semester_number.asc()).all()
    subjects = Subject.query.order_by(Subject.semester.asc(), Subject.code.asc()).all()
    papers = SourcePaper.query.order_by(SourcePaper.id.desc()).all()
    uncertain_papers = [p.to_dict() for p in papers if p.semester_uncertain]

    users = StudentProfile.query.order_by(StudentProfile.id.asc()).all()
    active_users = sum(1 for u in users if u.is_active)

    recent_activity = []
    for p in papers[:6]:
        recent_activity.append(
            {
                "type": "paper_upload",
                "summary": f"Paper uploaded: {p.subject_code} — {p.subject_name} ({p.year}, Sem {p.semester})",
                "created_at": p.created_at.isoformat() if p.created_at else None,
            }
        )
    for u in sorted(users, key=lambda x: x.id, reverse=True)[:4]:
        recent_activity.append(
            {
                "type": "user_registered",
                "summary": f"Student registered: {u.display_name} ({u.course} • Sem {u.semester})",
                "created_at": u.created_at.isoformat() if u.created_at else None,
            }
        )
    recent_activity.sort(key=lambda x: x.get("created_at") or "", reverse=True)

    return jsonify(
        {
            "is_admin": True,
            "branding": get_platform_branding(),
            "session": {
                "timeout_minutes": _get_admin_timeout_minutes(),
                "remaining_seconds": remaining_sec,
            },
            "limits": {
                "admin_session_timeout_minutes": _get_admin_timeout_minutes(),
                "guest_ai_limit": _get_guest_ai_limit(),
            },
            "ai_config": {
                "provider": ai_cfg["provider"],
                "sdk": "google-genai (Google Gemini)",
                "model": ai_cfg["model"],
                "api_key_configured": bool(ai_cfg["api_key"]),
                "api_key_masked": _mask_key(ai_cfg["api_key"]),
                "source": ai_cfg["source"],
            },
            "recent_ai_usage": [
                {
                    "id": m.id,
                    "answer_mode": m.answer_mode,
                    "model_used": m.model_used or "Unavailable / Not configured",
                    "created_at": m.created_at.isoformat() if m.created_at else None,
                }
                for m in recent_ai
            ],
            "counts": {
                "users": len(users),
                "active_users": active_users,
                "semesters": len(semesters),
                "subjects": len(subjects),
                "source_papers": len(papers),
                "pyqs": PYQ.query.count(),
                "bookmarks": Bookmark.query.count(),
                "generated_papers": GeneratedPaper.query.count(),
                "tasks": Task.query.count(),
                "timetable_sessions": TimetableSession.query.count(),
                "ai_conversations": AIConversation.query.count(),
                "uncertain_papers": len(uncertain_papers),
            },
            "recent_activity": recent_activity[:10],
            "semesters": [_semester_with_counts(s) for s in semesters],
            "subjects": [s.to_dict() for s in subjects],
            "users": [u.to_dict() for u in users],
            "papers": [
                {
                    **sp.to_dict(),
                    "question_count": sp.pyqs.count(),
                }
                for sp in papers
            ],
            "uncertain_papers": uncertain_papers,
        }
    )


@admin_bp.post("/api/admin/login")
def admin_login():
    """Authenticate admin session."""
    data = request.get_json(silent=True) or {}
    password = str(data.get("password") or "")
    if not _verify_admin_password(password):
        return jsonify({"error": "Invalid admin password."}), 401

    session["is_admin"] = True
    session["admin_last_active"] = time.time()
    return jsonify(
        {
            "is_admin": True,
            "timeout_minutes": _get_admin_timeout_minutes(),
            "message": "Admin session unlocked.",
        }
    )


@admin_bp.post("/api/admin/logout")
def admin_logout():
    """Sign out of admin session."""
    session.pop("is_admin", None)
    session.pop("admin_last_active", None)
    return jsonify({"is_admin": False, "message": "Signed out of Admin."})


@admin_bp.post("/api/admin/reset")
@_admin_required
def admin_reset_disabled():
    """Keep a reset endpoint from performing destructive data changes without an explicit workflow."""
    return jsonify(
        {
            "error": "Data reset is disabled. Use scoped deletion endpoints instead.",
        }
    ), 400


@admin_bp.post("/api/admin/shared-pyqs")
@_admin_required
def upload_shared_pyq_paper():
    """Parse and publish an admin-uploaded question paper to one course and semester."""
    data = request.form if request.form else (request.get_json(silent=True) or {})
    semester, subject, error = _resolve_shared_upload_subject(data)
    if error:
        return jsonify({"error": error}), 400
    subject_code, subject_name = subject

    raw_text, filename, error = _read_uploaded_academic_text()
    if error:
        return jsonify({"error": error}), 400
    try:
        year = int(data.get("year") or extract_paper_metadata(raw_text).get("year") or 0)
    except (TypeError, ValueError):
        return jsonify({"error": "Academic Year must be a valid integer."}), 400
    if not 2000 <= year <= 2035:
        return jsonify({"error": "Academic Year must be between 2000 and 2035."}), 400

    questions = parse_question_paper_text(raw_text)
    if not questions:
        return jsonify({"error": "No questions could be parsed from this file."}), 400

    content_hash = hashlib.sha256(raw_text.encode("utf-8", errors="ignore")).hexdigest()
    duplicate = SourcePaper.query.filter_by(
        user_id=None,
        semester_id=semester.id,
        subject_code=subject_code,
        year=year,
        content_hash=content_hash,
    ).first()
    if duplicate is not None:
        return jsonify({"error": f"{subject_code} ({year}) is already in the shared library."}), 409

    subj = Subject.query.filter_by(
        user_id=None, semester_id=semester.id, code=subject_code
    ).first()
    if subj is None:
        subj = Subject(
            user_id=None,
            semester_id=semester.id,
            course=semester.course,
            code=subject_code,
            name=subject_name,
            semester=semester.semester_number,
            difficulty=3,
            total_units=5,
        )
        db.session.add(subj)
        db.session.flush()
    else:
        subj.name = subject_name

    paper = SourcePaper(
        user_id=None,
        semester_id=semester.id,
        subject_id=subj.id,
        paper_code="",
        university=str(data.get("university") or "AKTU").strip()[:80] or "AKTU",
        course=semester.course,
        semester=semester.semester_number,
        subject_code=subject_code,
        subject_name=subject_name,
        year=year,
        source_filename=filename,
        content_hash=content_hash,
        raw_text=raw_text,
    )
    db.session.add(paper)
    db.session.flush()

    created = 0
    for item in questions:
        question_text = str(item.get("question_text") or "").strip()
        if len(question_text) < 4:
            continue
        raw_unit = item.get("unit")
        raw_marks = item.get("marks")
        unit = max(1, min(5, int(raw_unit))) if raw_unit not in (None, "", "none") else None
        marks = int(raw_marks) if raw_marks not in (None, "", "none") else None
        raw_section = str(item.get("section") or "").strip().upper()[:1]
        db.session.add(
            PYQ(
                user_id=None,
                paper_id=paper.id,
                semester_id=semester.id,
                subject_id=subj.id,
                subject_code=subject_code,
                subject_name=subject_name,
                semester=semester.semester_number,
                year=year,
                unit=unit,
                marks=marks,
                section=raw_section if raw_section in ("A", "B", "C") else None,
                question_type=str(item.get("question_type") or infer_question_type(question_text, marks or 7)).strip(),
                topic=str(item.get("topic") or infer_topic(question_text)).strip()[:120],
                concept_key=str(item.get("concept_key") or normalize_concept_key(question_text)).strip()[:120],
                question_text=question_text,
            )
        )
        created += 1
    if not created:
        db.session.rollback()
        return jsonify({"error": "No valid questions remained after validation."}), 400
    db.session.commit()
    return jsonify(
        {
            "paper": paper.to_dict(),
            "imported_count": created,
            "message": f"Published {created} questions for {subject_code} to {semester.course}, Semester {semester.semester_number}.",
        }
    ), 201


@admin_bp.post("/api/admin/shared-syllabus")
@_admin_required
def upload_shared_syllabus():
    """Parse and publish an admin-uploaded syllabus to one course and semester."""
    data = request.form if request.form else (request.get_json(silent=True) or {})
    semester, subject, error = _resolve_shared_upload_subject(data)
    if error:
        return jsonify({"error": error}), 400
    subject_code, subject_name = subject
    raw_text, _filename, error = _read_uploaded_academic_text()
    if error:
        return jsonify({"error": error}), 400
    units = parse_syllabus_text(raw_text)
    if not units:
        return jsonify({"error": "Could not detect syllabus units or topics in the provided file."}), 400

    subj = Subject.query.filter_by(
        user_id=None, semester_id=semester.id, code=subject_code
    ).first()
    if subj is None:
        subj = Subject(
            user_id=None,
            semester_id=semester.id,
            course=semester.course,
            code=subject_code,
            name=subject_name,
            semester=semester.semester_number,
            difficulty=3,
            total_units=len(units),
        )
        db.session.add(subj)
        db.session.flush()
    else:
        subj.name = subject_name

    SyllabusUnit.query.filter_by(
        user_id=None, semester_id=semester.id, subject_code=subject_code
    ).delete(synchronize_session=False)
    for unit in units:
        unit_number = int(unit.get("unit_number") or 1)
        title = str(unit.get("unit_title") or f"Unit {unit_number}")[:200]
        topics = [str(topic).strip() for topic in (unit.get("topics") or []) if str(topic).strip()]
        chapters = unit.get("chapters") or [{"chapter": title, "topics": topics}]
        db.session.add(
            SyllabusUnit(
                user_id=None,
                semester_id=semester.id,
                subject_id=subj.id,
                subject_code=subject_code,
                subject_name=subject_name,
                course=semester.course,
                semester=semester.semester_number,
                unit_number=unit_number,
                unit_title=title,
                chapters_json=json.dumps(chapters),
                topics_json=json.dumps(topics),
                completed_topics_json="[]",
            )
        )
    subj.total_units = len(units)
    subj.completed_units = 0
    subj.preparation_percent = 0
    db.session.commit()
    return jsonify(
        {
            "imported_units": len(units),
            "message": f"Published {len(units)} syllabus units for {subject_code} to {semester.course}, Semester {semester.semester_number}.",
        }
    ), 201


# -------------------- Centralized Platform Branding --------------------

@admin_bp.put("/api/admin/branding")
@_admin_required
def admin_update_branding():
    """Update centralized platform name, logo text, tagline, AI tutor name, and accent color."""
    data = request.get_json(silent=True) or {}
    mapping = {
        "name": ("platform_name", 60),
        "tagline": ("platform_tagline", 140),
        "logo_text": ("platform_logo_text", 24),
        "ai_name": ("platform_ai_name", 40),
        "favicon_color": ("platform_favicon_color", 16),
    }
    for field, (setting_key, max_len) in mapping.items():
        if field in data:
            val = str(data[field] or "").strip()[:max_len]
            if val or field == "tagline":
                AppSettings.set_value(setting_key, val)

    return jsonify(
        {
            "updated": True,
            "branding": get_platform_branding(),
            "message": "Platform branding settings updated.",
        }
    )


@admin_bp.post("/api/admin/favicon")
@_admin_required
def admin_upload_favicon():
    """Upload an image as the platform favicon."""
    uploaded = request.files.get("favicon")
    if not uploaded or not uploaded.filename:
        return jsonify({"error": "Please select a favicon image."}), 400

    allowed = {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".ico": "image/x-icon",
        ".webp": "image/webp",
    }
    ext = Path(uploaded.filename).suffix.lower()
    mime = allowed.get(ext)
    if not mime:
        return jsonify({"error": "Only PNG, JPG, ICO, and WebP favicon images are allowed."}), 400

    data = uploaded.read()
    if len(data) > 2 * 1024 * 1024:
        return jsonify({"error": "Favicon image must be 2 MB or smaller."}), 400

    valid_magic = (
        (ext == ".png" and data.startswith(b"\x89PNG\r\n\x1a\n"))
        or (ext in (".jpg", ".jpeg") and data.startswith(b"\xff\xd8\xff"))
        or (ext == ".ico" and data.startswith(b"\x00\x00\x01\x00"))
        or (ext == ".webp" and data.startswith(b"RIFF") and data[8:12] == b"WEBP")
    )
    if not valid_magic:
        return jsonify({"error": "The selected file is not a valid image of the selected type."}), 400

    upload_dir = Path(current_app.instance_path) / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)
    for old_file in upload_dir.glob("favicon.*"):
        try:
            old_file.unlink()
        except OSError:
            pass

    filename = f"favicon{ext}"
    (upload_dir / filename).write_bytes(data)
    AppSettings.set_value("platform_favicon_filename", filename)
    AppSettings.set_value("platform_favicon_mime", mime)
    return jsonify({
        "updated": True,
        "branding": get_platform_branding(),
        "message": "Favicon image uploaded.",
    })


@admin_bp.delete("/api/admin/favicon")
@_admin_required
def admin_remove_favicon():
    """Remove the uploaded platform favicon."""
    upload_dir = Path(current_app.instance_path) / "uploads"
    for favicon_file in upload_dir.glob("favicon.*"):
        try:
            favicon_file.unlink()
        except OSError:
            pass
    AppSettings.set_value("platform_favicon_filename", "")
    AppSettings.set_value("platform_favicon_mime", "")
    return jsonify({
        "updated": True,
        "branding": get_platform_branding(),
        "message": "Favicon removed.",
    })


# -------------------- Semester Management --------------------

@admin_bp.get("/api/admin/semesters")
@_admin_required
def admin_list_semesters():
    """List all configured semesters with subject/paper/PYQ counts."""
    semesters = Semester.query.order_by(Semester.course.asc(), Semester.semester_number.asc()).all()
    return jsonify({"semesters": [_semester_with_counts(s) for s in semesters]})


@admin_bp.post("/api/admin/semesters")
@_admin_required
def admin_create_semester():
    """Create a new academic semester."""
    data = request.get_json(silent=True) or {}
    course = str(data.get("course") or "").strip()[:120]
    academic_year = str(data.get("academic_year") or "").strip()[:32]
    status = str(data.get("status") or "active").strip().lower()
    if not course:
        return jsonify({"error": "Course or program name is required."}), 400
    if not academic_year:
        return jsonify({"error": "Academic year is required."}), 400
    if status not in ("active", "disabled", "archived"):
        return jsonify({"error": "Status must be active, disabled, or archived."}), 400

    try:
        sem_num = int(data.get("semester_number"))
    except (TypeError, ValueError):
        return jsonify({"error": "Semester number must be an integer."}), 400
    if not (1 <= sem_num <= 12):
        return jsonify({"error": "Semester number must be between 1 and 12."}), 400

    name = str(data.get("name") or f"Semester {sem_num}").strip()[:80] or f"Semester {sem_num}"
    if Semester.query.filter_by(course=course, semester_number=sem_num).first():
        return jsonify({"error": f"{course} Semester {sem_num} already exists."}), 409

    is_default = bool(data.get("is_default", False))
    if is_default:
        Semester.query.filter_by(course=course).update({"is_default": False})

    sem = Semester(
        semester_number=sem_num,
        name=name,
        course=course,
        academic_year=academic_year,
        status=status,
        is_default=is_default,
    )
    db.session.add(sem)
    db.session.commit()
    return jsonify({"semester": _semester_with_counts(sem), "message": f"Created {sem.name} ({sem.course})."}), 201


@admin_bp.put("/api/admin/semesters/<int:sem_id>")
@_admin_required
def admin_update_semester(sem_id: int):
    """Edit semester display name, number, academic year, status, or default flag."""
    sem = db.session.get(Semester, sem_id)
    if sem is None:
        return jsonify({"error": "Semester not found."}), 404

    data = request.get_json(silent=True) or {}
    if "name" in data and str(data["name"]).strip():
        sem.name = str(data["name"]).strip()[:80]
    if "academic_year" in data and str(data["academic_year"]).strip():
        sem.academic_year = str(data["academic_year"]).strip()[:32]
    if "course" in data and str(data["course"]).strip():
        new_course = str(data["course"]).strip()[:120]
        conflict = Semester.query.filter(
            Semester.course == new_course,
            Semester.semester_number == sem.semester_number,
            Semester.id != sem.id,
        ).first()
        if conflict:
            return jsonify({"error": f"{new_course} Semester {sem.semester_number} already exists."}), 409
        sem.course = new_course
    if "semester_number" in data:
        try:
            num = int(data["semester_number"])
        except (TypeError, ValueError):
            return jsonify({"error": "Semester number must be an integer."}), 400
        if not (1 <= num <= 12):
            return jsonify({"error": "Semester number must be between 1 and 12."}), 400
        conflict = Semester.query.filter(
            Semester.course == sem.course,
            Semester.semester_number == num,
            Semester.id != sem.id,
        ).first()
        if conflict:
            return jsonify({"error": f"{sem.course} Semester {num} already exists."}), 409
        sem.semester_number = num
    if "status" in data:
        st = str(data["status"] or "").strip().lower()
        if st not in ("active", "disabled", "archived"):
            return jsonify({"error": "Status must be active, disabled, or archived."}), 400
        sem.status = st
    if data.get("is_default") is True:
        Semester.query.filter_by(course=sem.course).update({"is_default": False})
        sem.is_default = True
        if sem.status == "disabled":
            sem.status = "active"

    db.session.commit()
    return jsonify({"semester": _semester_with_counts(sem), "message": f"Updated {sem.name}."})


@admin_bp.put("/api/admin/semesters/<int:sem_id>/status")
@_admin_required
def admin_toggle_semester_status(sem_id: int):
    """Enable, disable, or archive a semester without deleting its data."""
    sem = db.session.get(Semester, sem_id)
    if sem is None:
        return jsonify({"error": "Semester not found."}), 404

    data = request.get_json(silent=True) or {}
    st = str(data.get("status") or "").strip().lower()
    if st not in ("active", "disabled", "archived"):
        return jsonify({"error": "Status must be active, disabled, or archived."}), 400

    sem.status = st
    db.session.commit()
    return jsonify({"semester": _semester_with_counts(sem), "message": f"{sem.name} is now {st}."})


@admin_bp.get("/api/admin/semesters/<int:sem_id>/overview")
@_admin_required
def admin_semester_overview(sem_id: int):
    """Return subjects and uploaded papers associated with a specific semester."""
    sem = db.session.get(Semester, sem_id)
    if sem is None:
        return jsonify({"error": "Semester not found."}), 404

    subjects = Subject.query.filter_by(semester_id=sem.id).order_by(Subject.code.asc()).all()
    papers = SourcePaper.query.filter_by(semester_id=sem.id).order_by(SourcePaper.year.desc()).all()
    return jsonify(
        {
            "semester": _semester_with_counts(sem),
            "subjects": [s.to_dict() for s in subjects],
            "papers": [{**p.to_dict(), "question_count": p.pyqs.count()} for p in papers],
        }
    )


@admin_bp.delete("/api/admin/semesters/<int:sem_id>")
@_admin_required
def admin_delete_semester(sem_id: int):
    """Delete a semester only with explicit confirmation if associated records exist."""
    sem = db.session.get(Semester, sem_id)
    if sem is None:
        return jsonify({"error": "Semester not found."}), 404

    info = _semester_with_counts(sem)
    associated_total = info["subjects_count"] + info["papers_count"] + info["pyqs_count"] + info["syllabus_count"]
    confirm = request.args.get("confirm", "false").lower() == "true"

    if associated_total > 0 and not confirm:
        return jsonify(
            {
                "requires_confirmation": True,
                "warning": (
                    f"{sem.name} contains {info['subjects_count']} subjects, "
                    f"{info['papers_count']} papers, {info['pyqs_count']} questions, and "
                    f"{info['syllabus_count']} syllabus units. Archiving is recommended. "
                    "Pass ?confirm=true to permanently delete this semester and all its records."
                ),
                "counts": info,
            }
        ), 409

    # Clear user pointers referencing this semester safely
    StudentProfile.query.filter_by(active_semester_id=sem.id).update({"active_semester_id": None})
    db.session.delete(sem)
    db.session.commit()
    return jsonify({"deleted": True, "message": f"Deleted {sem.name} ({sem.course})."})


# -------------------- Academic Management (Subjects & Papers) --------------------

@admin_bp.post("/api/admin/subjects")
@_admin_required
def admin_create_subject():
    """Create a subject strictly under a specific semester."""
    data = request.get_json(silent=True) or {}
    code = str(data.get("code") or "").strip().upper()[:32]
    name = str(data.get("name") or "").strip()[:160]
    semester_id = data.get("semester_id")
    if not code or not name:
        return jsonify({"error": "Subject code and name are required."}), 400
    sem = db.session.get(Semester, int(semester_id)) if semester_id else None
    if sem is None:
        return jsonify({"error": "Valid semester_id is required."}), 400
    if Subject.query.filter_by(semester_id=sem.id, code=code, user_id=None).first():
        return jsonify({"error": f"Subject {code} already exists in {sem.name}."}), 409

    subj = Subject(
        user_id=None,
        semester_id=sem.id,
        course=sem.course,
        code=code,
        name=name,
        semester=sem.semester_number,
    )
    db.session.add(subj)
    db.session.commit()
    return jsonify({"subject": subj.to_dict(), "message": f"Added {code} to {sem.name}."}), 201


@admin_bp.put("/api/admin/subjects/<int:subject_id>")
@_admin_required
def admin_update_subject(subject_id: int):
    """Update a subject or reassign its semester cleanly inside a transaction."""
    subj = db.session.get(Subject, subject_id)
    if subj is None:
        return jsonify({"error": "Subject not found."}), 404

    data = request.get_json(silent=True) or {}
    if "name" in data and str(data["name"]).strip():
        subj.name = str(data["name"]).strip()[:160]
    if "code" in data and str(data["code"]).strip():
        new_code = str(data["code"]).strip().upper()[:32]
        conflict = Subject.query.filter(
            Subject.semester_id == subj.semester_id,
            Subject.user_id == subj.user_id,
            Subject.code == new_code,
            Subject.id != subj.id,
        ).first()
        if conflict:
            return jsonify({"error": f"Subject {new_code} already exists in this semester."}), 409
        subj.code = new_code
    if "semester_id" in data and data["semester_id"]:
        sem = db.session.get(Semester, int(data["semester_id"]))
        if sem is None:
            return jsonify({"error": "Target semester not found."}), 404
        subj.semester_id = sem.id
        subj.semester = sem.semester_number
        subj.course = sem.course
        SourcePaper.query.filter_by(subject_id=subj.id).update(
            {"semester_id": sem.id, "semester": sem.semester_number, "semester_uncertain": False}
        )
        PYQ.query.filter_by(subject_id=subj.id).update(
            {"semester_id": sem.id, "semester": sem.semester_number}
        )

    db.session.commit()
    return jsonify({"subject": subj.to_dict(), "message": f"Updated {subj.code} — {subj.name}."})


@admin_bp.delete("/api/admin/subjects/<int:subject_id>")
@_admin_required
def admin_delete_subject(subject_id: int):
    """Delete an individual subject and its associated papers/PYQs."""
    subj = db.session.get(Subject, subject_id)
    if subj is None:
        return jsonify({"error": "Subject not found."}), 404
    label = f"{subj.code} — {subj.name}"
    db.session.delete(subj)
    db.session.commit()
    return jsonify({"deleted": True, "message": f"Deleted subject {label}."})


@admin_bp.put("/api/admin/papers/<int:paper_id>")
@_admin_required
def admin_update_paper(paper_id: int):
    """Reassign or edit a SourcePaper's semester, year, subject, or clear uncertain flag."""
    paper = db.session.get(SourcePaper, paper_id)
    if paper is None:
        return jsonify({"error": "Paper not found."}), 404

    data = request.get_json(silent=True) or {}
    if "year" in data:
        try:
            paper.year = int(data["year"])
        except (TypeError, ValueError):
            return jsonify({"error": "Academic year must be an integer."}), 400
    if "subject_name" in data and str(data["subject_name"]).strip():
        paper.subject_name = str(data["subject_name"]).strip()[:160]
    if "semester_id" in data and data["semester_id"]:
        sem = db.session.get(Semester, int(data["semester_id"]))
        if sem is None:
            return jsonify({"error": "Target semester not found."}), 404
        paper.semester_id = sem.id
        paper.semester = sem.semester_number
        paper.course = sem.course
        paper.semester_uncertain = False

        subj = Subject.query.filter_by(
            semester_id=sem.id, code=paper.subject_code, user_id=paper.user_id
        ).first()
        if subj is None:
            subj = Subject(
                user_id=paper.user_id,
                semester_id=sem.id,
                course=sem.course,
                code=paper.subject_code,
                name=paper.subject_name,
                semester=sem.semester_number,
            )
            db.session.add(subj)
            db.session.flush()
        paper.subject_id = subj.id
        PYQ.query.filter_by(paper_id=paper.id).update(
            {
                "semester_id": sem.id,
                "semester": sem.semester_number,
                "subject_id": subj.id,
                "year": paper.year,
                "subject_name": paper.subject_name,
            }
        )
    else:
        PYQ.query.filter_by(paper_id=paper.id).update(
            {"year": paper.year, "subject_name": paper.subject_name}
        )

    db.session.commit()
    return jsonify({"paper": paper.to_dict(), "message": f"Updated {paper.subject_name} ({paper.year})."})


@admin_bp.delete("/api/admin/papers/<int:paper_id>")
@_admin_required
def admin_delete_paper(paper_id: int):
    """Delete an individual uploaded exam paper and its PYQs."""
    paper = db.session.get(SourcePaper, paper_id)
    if paper is None:
        return jsonify({"error": "Paper not found."}), 404
    label = f"{paper.subject_name} ({paper.year})"
    db.session.delete(paper)
    db.session.commit()
    return jsonify({"deleted": True, "message": f"Deleted paper {label}."})


# -------------------- Limits, Password & AI Config --------------------

@admin_bp.put("/api/admin/limits")
@_admin_required
def admin_update_limits():
    """Update admin session expiry (minutes) and guest AI prompt limit."""
    data = request.get_json(silent=True) or {}
    if "admin_session_timeout_minutes" in data:
        try:
            mins = int(data["admin_session_timeout_minutes"])
            if not (1 <= mins <= 1440):
                return jsonify({"error": "Session timeout must be between 1 and 1440 minutes."}), 400
            AppSettings.set_value("admin_session_timeout_minutes", str(mins))
        except (TypeError, ValueError):
            return jsonify({"error": "Session timeout must be an integer."}), 400

    if "guest_ai_limit" in data:
        try:
            lim = int(data["guest_ai_limit"])
            if not (0 <= lim <= 1000):
                return jsonify({"error": "Guest AI limit must be between 0 (unlimited) and 1000."}), 400
            AppSettings.set_value("guest_ai_limit", str(lim))
        except (TypeError, ValueError):
            return jsonify({"error": "Guest AI limit must be an integer."}), 400

    session["admin_last_active"] = time.time()
    return jsonify(
        {
            "updated": True,
            "limits": {
                "admin_session_timeout_minutes": _get_admin_timeout_minutes(),
                "guest_ai_limit": _get_guest_ai_limit(),
            },
            "message": "Session expiry and guest limits updated.",
        }
    )


@admin_bp.put("/api/admin/password")
@_admin_required
def admin_change_password():
    """Update admin password (stored hashed in AppSettings)."""
    data = request.get_json(silent=True) or {}
    current_pw = str(data.get("current_password") or "")
    new_pw = str(data.get("new_password") or "")

    if not _verify_admin_password(current_pw):
        return jsonify({"error": "Current admin password is incorrect."}), 401
    if len(new_pw) < 6:
        return jsonify({"error": "New admin password must be at least 6 characters."}), 400

    AppSettings.set_value("admin_password_hash", generate_password_hash(new_pw))
    return jsonify({"updated": True, "message": "Admin password updated successfully."})


@admin_bp.put("/api/admin/ai-config")
@_admin_required
def admin_update_ai_config():
    """Update Gemini API key and active AI model from the Admin Console."""
    data = request.get_json(silent=True) or {}

    if data.get("clear_key") is True:
        AppSettings.set_value("gemini_api_key", "")
        current_app.config["GEMINI_API_KEY"] = ""
    elif "api_key" in data and str(data["api_key"]).strip():
        new_key = clean_api_key(str(data["api_key"]))
        AppSettings.set_value("gemini_api_key", new_key)
        current_app.config["GEMINI_API_KEY"] = new_key

    if "model" in data and str(data["model"]).strip():
        new_model = clean_model_name(str(data["model"]))[:100]
        AppSettings.set_value("gemini_model", new_model)
        current_app.config["GEMINI_MODEL"] = new_model

    effective = get_effective_ai_config()
    return jsonify(
        {
            "updated": True,
            "ai_config": {
                "provider": effective["provider"],
                "model": effective["model"],
                "api_key_configured": bool(effective["api_key"]),
                "api_key_masked": _mask_key(effective["api_key"]),
            },
            "message": f"AI settings updated ({effective['provider']} • {effective['model']}).",
        }
    )


@admin_bp.post("/api/admin/ai-test")
@_admin_required
def admin_test_ai_connection():
    """Verify the configured (or provided) Gemini API key and model."""
    data = request.get_json(silent=True) or {}
    effective = get_effective_ai_config()
    test_key = clean_api_key(str(data.get("api_key") or "")) or effective["api_key"]
    test_model = clean_model_name(str(data.get("model") or effective["model"]))

    result = test_gemini_connection(test_key, test_model)
    return jsonify(result), (200 if result.get("ok") else 400)


@admin_bp.post("/api/admin/ai-models")
@_admin_required
def admin_list_ai_models():
    """Fetch available Gemini models for the global key, a pasted key, or a specific user's key."""
    data = request.get_json(silent=True) or {}
    key = clean_api_key(str(data.get("api_key") or ""))
    if not key and data.get("user_id"):
        u = db.session.get(StudentProfile, int(data["user_id"]))
        if u and u.gemini_api_key:
            key = clean_api_key(u.gemini_api_key)
    if not key:
        key = get_effective_ai_config()["api_key"]

    result = list_available_gemini_models(key)
    return jsonify(result), (200 if result.get("ok") else 400)


# -------------------- User Management (Individual Safe Operations) --------------------

@admin_bp.get("/api/admin/users")
@_admin_required
def admin_list_users():
    """Search and list registered student users."""
    search = (request.args.get("search") or "").strip().lower()
    query = StudentProfile.query
    if search:
        pat = f"%{search}%"
        query = query.filter(
            or_(
                StudentProfile.display_name.ilike(pat),
                StudentProfile.email.ilike(pat),
                StudentProfile.college_name.ilike(pat),
                StudentProfile.course.ilike(pat),
            )
        )
    users = query.order_by(StudentProfile.id.asc()).all()
    return jsonify({"users": [u.to_dict() for u in users]})


@admin_bp.put("/api/admin/users/<int:user_id>/ai-config")
@_admin_required
def admin_update_user_ai_config(user_id: int):
    """Allow Admin to update or clear a specific student's Gemini API key and model."""
    user = db.session.get(StudentProfile, user_id)
    if user is None:
        return jsonify({"error": "User not found."}), 404

    data = request.get_json(silent=True) or {}
    if data.get("clear_key") is True:
        user.gemini_api_key = ""
    elif "api_key" in data and str(data["api_key"]).strip():
        user.gemini_api_key = clean_api_key(str(data["api_key"]))

    if "model" in data:
        raw_m = str(data["model"] or "").strip()
        user.gemini_model = clean_model_name(raw_m)[:100] if raw_m else ""

    db.session.commit()
    return jsonify(
        {
            "updated": True,
            "user": user.to_dict(),
            "message": f"Updated AI settings for {user.display_name}.",
        }
    )


@admin_bp.get("/api/admin/users/<int:user_id>")
@_admin_required
def admin_inspect_user(user_id: int):
    """Inspect a student account, their uploaded papers, and user-isolated activity counts."""
    user = db.session.get(StudentProfile, user_id)
    if user is None:
        return jsonify({"error": "User not found."}), 404

    user_papers = SourcePaper.query.filter_by(user_id=user.id).order_by(SourcePaper.id.desc()).all()
    return jsonify(
        {
            "user": user.to_dict(),
            "uploaded_papers": [
                {**p.to_dict(), "question_count": p.pyqs.count()} for p in user_papers
            ],
            "activity": {
                "subjects": Subject.query.filter_by(user_id=user.id).count(),
                "papers": len(user_papers),
                "pyqs": PYQ.query.filter_by(user_id=user.id).count(),
                "bookmarks": Bookmark.query.filter_by(user_id=user.id).count(),
                "pyq_practiced": PYQProgress.query.filter_by(user_id=user.id).count(),
                "tasks_pending": Task.query.filter_by(user_id=user.id, status="pending").count(),
                "tasks_completed": Task.query.filter_by(user_id=user.id, status="completed").count(),
                "timetable_sessions": TimetableSession.query.filter_by(user_id=user.id).count(),
                "ai_conversations": AIConversation.query.filter_by(user_id=user.id).count(),
            },
        }
    )


@admin_bp.put("/api/admin/users/<int:user_id>")
@_admin_required
def admin_update_user(user_id: int):
    """Allow Admin to update permitted profile fields, active state, or reset password securely."""
    user = db.session.get(StudentProfile, user_id)
    if user is None:
        return jsonify({"error": "User not found."}), 404

    data = request.get_json(silent=True) or {}
    if "display_name" in data and str(data["display_name"]).strip():
        user.display_name = str(data["display_name"]).strip()[:120]
    if "email" in data and str(data["email"]).strip():
        new_email = str(data["email"]).strip().lower()[:160]
        conflict = StudentProfile.query.filter(
            StudentProfile.email == new_email, StudentProfile.id != user_id
        ).first()
        if conflict:
            return jsonify({"error": "Another user already uses that email."}), 409
        user.email = new_email
    if "college_name" in data:
        user.college_name = str(data["college_name"] or "").strip()[:160]
    if "course" in data and str(data["course"]).strip():
        user.course = str(data["course"]).strip()[:120]
    if "semester" in data:
        try:
            sem = int(data["semester"])
            if 1 <= sem <= 12:
                user.semester = sem
                sem_obj = Semester.query.filter_by(course=user.course, semester_number=sem).first()
                if sem_obj:
                    user.active_semester_id = sem_obj.id
        except (TypeError, ValueError):
            return jsonify({"error": "Semester must be a valid integer."}), 400
    if "daily_study_hours" in data:
        try:
            hrs = float(data["daily_study_hours"])
            if 0.5 <= hrs <= 16.0:
                user.daily_study_hours = round(hrs, 1)
        except (TypeError, ValueError):
            return jsonify({"error": "Daily study hours must be between 0.5 and 16."}), 400
    if "is_active" in data:
        user.is_active = bool(data["is_active"])
        if not user.is_active and session.get("user_id") == user_id:
            session.pop("user_id", None)
    if "new_password" in data and str(data["new_password"]):
        pw = str(data["new_password"])
        if len(pw) < 6:
            return jsonify({"error": "New password must be at least 6 characters."}), 400
        user.password_hash = generate_password_hash(pw)

    db.session.commit()
    return jsonify(
        {
            "updated": True,
            "user": user.to_dict(),
            "message": f"Updated user {user.display_name}.",
        }
    )


@admin_bp.delete("/api/admin/users/<int:user_id>")
@_admin_required
def admin_delete_user(user_id: int):
    """Delete an individual registered student account cleanly (cascading user's owned records)."""
    user = db.session.get(StudentProfile, user_id)
    if user is None:
        return jsonify({"error": "User not found."}), 404
    if session.get("user_id") == user_id:
        session.pop("user_id", None)
    name = user.display_name
    db.session.delete(user)
    db.session.commit()
    return jsonify({"deleted": True, "message": f"Deleted user account '{name}'."})
