"""Student authentication (Register / Login / Guest / Logout), semester switching, and profile routes."""

import json
import re
import uuid
from flask import Blueprint, jsonify, request, session
from werkzeug.security import check_password_hash, generate_password_hash
from models import (
    AppSettings,
    GeneratedPaper,
    PYQ,
    Semester,
    SourcePaper,
    StudentProfile,
    Subject,
    SyllabusUnit,
    db,
)
from services.auth_helpers import (
    get_current_user,
    get_guest_id,
    is_guest_session,
    require_platform_access,
    resolve_user_semester,
    user_filter,
)
from services.guest_store import clear_guest_workspace, get_guest_workspace

auth_bp = Blueprint("auth", __name__, url_prefix="/api")

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _get_guest_limit() -> int:
    raw = AppSettings.get_value("guest_ai_limit", "5").strip()
    try:
        return max(0, min(1000, int(raw)))
    except ValueError:
        return 5


def _course_catalog() -> list:
    """Return admin-configured active courses with their active semesters."""
    catalog = {}
    semesters = (
        Semester.query.filter_by(status="active")
        .order_by(Semester.course.asc(), Semester.semester_number.asc())
        .all()
    )
    for sem in semesters:
        key = sem.course
        if key not in catalog:
            catalog[key] = {"course": sem.course, "semesters": []}
        catalog[key]["semesters"].append(
            {
                "id": sem.id,
                "semester_number": sem.semester_number,
                "name": sem.name,
            }
        )
    return list(catalog.values())


@auth_bp.get("/courses")
def list_courses():
    """List courses and semesters configured by the administrator for registration."""
    return jsonify({"courses": _course_catalog()})


@auth_bp.get("/health")
def health_status():
    """Return service status, active semester info, and current access mode."""
    from services.ai_service import get_effective_ai_config
    from services.branding_service import get_platform_branding

    ai_cfg = get_effective_ai_config()
    user = get_current_user()
    guest = is_guest_session()
    sem_id, sem_num, _course = resolve_user_semester(user) if (user or guest) else (None, 3, "B.Tech CSE")
    return jsonify(
        {
            "status": "ok",
            "ai_configured": bool(ai_cfg["api_key"]),
            "ai_provider": ai_cfg["provider"],
            "ai_model": ai_cfg["model"],
            "ai_source": ai_cfg["source"],
            "authenticated": user is not None,
            "guest_mode": guest,
            "has_access": (user is not None) or guest,
            "active_semester": sem_num,
            "active_semester_id": sem_id,
            "branding": get_platform_branding(),
        }
    )


@auth_bp.post("/auth/guest")
def enter_guest_mode():
    """Enter Guest Mode for an administrator-configured course and semester."""
    data = request.get_json(silent=True) or {}
    try:
        semester_id = int(data.get("semester_id"))
    except (TypeError, ValueError):
        return jsonify({"error": "Select a branch/course and semester before continuing as Guest."}), 400

    semester = Semester.query.filter_by(id=semester_id, status="active").first()
    course = str(data.get("course") or "").strip()
    if semester is None or not course or semester.course.casefold() != course.casefold():
        return jsonify({"error": "Select an active branch/course and semester configured by the administrator."}), 400

    session.pop("user_id", None)
    gid = session.get("guest_id") or uuid.uuid4().hex
    session["guest_mode"] = True
    session["guest_id"] = gid
    session["guest_course"] = semester.course
    session["guest_semester"] = semester.semester_number
    session["guest_semester_id"] = semester.id
    get_guest_workspace(gid)
    return jsonify(
        {
            "authenticated": False,
            "guest_mode": True,
            "has_access": True,
            "message": f"Signed in as Guest for {semester.course}, {semester.name}.",
        }
    )


@auth_bp.post("/auth/register")
def register_user():
    """Register a new student account."""
    data = request.get_json(silent=True) or {}
    display_name = str(data.get("display_name") or "").strip()
    email = str(data.get("email") or "").strip().lower()
    password = str(data.get("password") or "")
    college_name = str(data.get("college_name") or "").strip()
    course = str(data.get("course") or "").strip()

    try:
        semester = int(data.get("semester") or 3)
    except (TypeError, ValueError):
        return jsonify({"error": "Semester must be between 1 and 12."}), 400

    if len(display_name) < 2:
        return jsonify({"error": "Please enter your full name (at least 2 characters)."}), 400
    if not EMAIL_RE.match(email):
        return jsonify({"error": "Please enter a valid email address."}), 400
    if len(password) < 6:
        return jsonify({"error": "Password must be at least 6 characters long."}), 400
    if not (1 <= semester <= 12):
        return jsonify({"error": "Semester must be between 1 and 12."}), 400

    if StudentProfile.query.filter_by(email=email).first():
        return jsonify({"error": "An account with this email already exists."}), 409

    sem_id = data.get("semester_id")
    sem_query = Semester.query.filter(
        Semester.course == course,
        Semester.status == "active",
    )
    if sem_id:
        try:
            sem_obj = sem_query.filter(Semester.id == int(sem_id)).first()
        except (TypeError, ValueError):
            sem_obj = None
    else:
        sem_obj = sem_query.filter(Semester.semester_number == semester).first()
    if sem_obj is None:
        return jsonify({"error": "Select an active course and semester configured by the administrator."}), 400
    semester = sem_obj.semester_number
    course = sem_obj.course
    user = StudentProfile(
        display_name=display_name[:120],
        email=email[:160],
        password_hash=generate_password_hash(password),
        college_name=college_name[:160],
        university="AKTU",
        course=course[:120],
        semester=semester,
        active_semester_id=sem_obj.id if sem_obj else None,
        is_active=True,
        daily_study_hours=4.0,
    )
    db.session.add(user)
    db.session.commit()

    old_gid = session.pop("guest_id", None)
    session.pop("guest_mode", None)
    session.pop("guest_course", None)
    session.pop("guest_semester", None)
    session.pop("guest_semester_id", None)
    if old_gid:
        clear_guest_workspace(old_gid)

    session["user_id"] = user.id
    return jsonify(
        {
            "user": user.to_dict(),
            "authenticated": True,
            "guest_mode": False,
            "has_access": True,
            "message": "Account created successfully.",
        }
    ), 201


@auth_bp.post("/auth/login")
def login_user():
    """Authenticate an existing student account."""
    data = request.get_json(silent=True) or {}
    email = str(data.get("email") or "").strip().lower()
    password = str(data.get("password") or "")

    if not email or not password:
        return jsonify({"error": "Email and password are required."}), 400

    user = StudentProfile.query.filter_by(email=email).first()
    if not user or not user.password_hash or not check_password_hash(user.password_hash, password):
        return jsonify({"error": "Invalid email or password."}), 401
    if not user.is_active:
        return jsonify({"error": "Your account has been disabled by an administrator."}), 403

    old_gid = session.pop("guest_id", None)
    session.pop("guest_mode", None)
    session.pop("guest_course", None)
    session.pop("guest_semester", None)
    session.pop("guest_semester_id", None)
    if old_gid:
        clear_guest_workspace(old_gid)

    session["user_id"] = user.id
    return jsonify(
        {
            "user": user.to_dict(),
            "authenticated": True,
            "guest_mode": False,
            "has_access": True,
            "message": f"Welcome back, {user.display_name}.",
        }
    )


@auth_bp.post("/auth/logout")
def logout_user():
    """Sign out of user session or exit Guest Mode."""
    session.pop("user_id", None)
    gid = session.pop("guest_id", None)
    session.pop("guest_mode", None)
    session.pop("guest_course", None)
    session.pop("guest_semester", None)
    session.pop("guest_semester_id", None)
    if gid:
        clear_guest_workspace(gid)
    return jsonify(
        {
            "authenticated": False,
            "guest_mode": False,
            "has_access": False,
            "message": "Signed out successfully.",
        }
    )


@auth_bp.get("/semesters")
def list_available_semesters():
    """List semesters permitted for the current student's academic program (excluding disabled semesters)."""
    err = require_platform_access()
    if err is not None:
        return err

    user = get_current_user()
    sem_id, active_num, course = resolve_user_semester(user)

    sems = (
        Semester.query.filter_by(course=course)
        .filter(Semester.status != "disabled")
        .order_by(Semester.semester_number.asc())
        .all()
    )

    return jsonify(
        {
            "semesters": [s.to_dict() for s in sems],
            "active_semester": active_num,
            "active_semester_id": sem_id,
            "course": course,
        }
    )


@auth_bp.put("/profile/semester")
def switch_active_semester():
    """Switch active semester cleanly without modifying or deleting older semester records."""
    err = require_platform_access()
    if err is not None:
        return err

    data = request.get_json(silent=True) or {}
    semester_id = data.get("semester_id")
    sem_num = data.get("semester")

    sem_obj = None
    user = get_current_user()
    course = (user.course if user else "B.Tech CSE") or "B.Tech CSE"

    if semester_id:
        sem_obj = db.session.get(Semester, int(semester_id))
    elif sem_num is not None:
        try:
            n = int(sem_num)
        except (TypeError, ValueError):
            return jsonify({"error": "Semester must be an integer."}), 400
        sem_obj = Semester.query.filter_by(course=course, semester_number=n).first()

    if sem_obj is None:
        return jsonify({"error": "Requested semester does not exist."}), 404
    allowed_course = (user.course if user else resolve_user_semester(None)[2]) or "B.Tech CSE"
    if sem_obj.course.casefold() != allowed_course.strip().casefold():
        return jsonify({"error": "You can only switch to a semester in your configured course."}), 403
    if sem_obj.status == "disabled":
        return jsonify({"error": f"{sem_obj.name} is currently disabled by administrator."}), 403

    if user is not None:
        user.active_semester_id = sem_obj.id
        user.semester = sem_obj.semester_number
        db.session.commit()
        return jsonify(
            {
                "active_semester": sem_obj.semester_number,
                "active_semester_id": sem_obj.id,
                "semester": sem_obj.to_dict(),
                "profile": user.to_dict(),
                "message": f"Switched to {sem_obj.name}.",
            }
        )

    session["guest_semester"] = sem_obj.semester_number
    session["guest_semester_id"] = sem_obj.id
    return jsonify(
        {
            "active_semester": sem_obj.semester_number,
            "active_semester_id": sem_obj.id,
            "semester": sem_obj.to_dict(),
            "message": f"Switched to {sem_obj.name} (Guest).",
        }
    )


@auth_bp.get("/profile")
def get_profile():
    """Return current authenticated student profile or Guest Mode info."""
    user = get_current_user()
    if user is not None:
        return jsonify({"authenticated": True, "guest_mode": False, "profile": user.to_dict()})

    if is_guest_session():
        ws = get_guest_workspace(get_guest_id())
        g_key = ws.get("ai_key", "")
        masked = f"••••••{g_key[-4:]}" if len(g_key) > 6 else ("••••••" if g_key else "Using Shared Key")
        limit = _get_guest_limit()
        sem_id, sem_num, course = resolve_user_semester(None)
        return jsonify(
            {
                "authenticated": False,
                "guest_mode": True,
                "profile": {
                    "display_name": "Guest",
                    "course": course,
                    "semester": sem_num,
                    "active_semester_id": sem_id,
                    "daily_study_hours": 4.0,
                    "ai_key_configured": bool(g_key),
                    "ai_key_masked": masked,
                    "ai_model": ws.get("ai_model", ""),
                    "guest_ai_limit": limit,
                    "guest_ai_used": ws.get("ai_questions_used", 0),
                },
            }
        )

    return jsonify({"authenticated": False, "guest_mode": False, "profile": None})


@auth_bp.put("/profile")
def update_profile():
    """Update the authenticated student's profile settings."""
    user = get_current_user()
    if user is None:
        return jsonify({"error": "Please sign in with an account to save profile changes."}), 401

    data = request.get_json(silent=True) or {}
    if "display_name" in data and str(data["display_name"]).strip():
        user.display_name = str(data["display_name"]).strip()[:120]
    if "college_name" in data:
        user.college_name = str(data["college_name"] or "").strip()[:160]
    user.university = "AKTU"
    if "course" in data or "semester" in data or "semester_id" in data:
        course = str(data.get("course") or user.course).strip()
        try:
            sem = int(data.get("semester") or user.semester)
        except (TypeError, ValueError):
            return jsonify({"error": "Semester must be an integer."}), 400
        sem_query = Semester.query.filter(
            Semester.course == course,
            Semester.status == "active",
        )
        if data.get("semester_id"):
            try:
                sem_obj = sem_query.filter(Semester.id == int(data["semester_id"])).first()
            except (TypeError, ValueError):
                sem_obj = None
        else:
            sem_obj = sem_query.filter(Semester.semester_number == sem).first()
        if sem_obj is None:
            return jsonify({"error": "Select an active course and semester configured by the administrator."}), 400
        user.course = sem_obj.course
        user.semester = sem_obj.semester_number
        user.active_semester_id = sem_obj.id
    if "daily_study_hours" in data:
        try:
            hrs = float(data["daily_study_hours"])
            if 0.5 <= hrs <= 16.0:
                user.daily_study_hours = round(hrs, 1)
        except (TypeError, ValueError):
            return jsonify({"error": "Daily study hours must be between 0.5 and 16."}), 400

    db.session.commit()
    return jsonify({"profile": user.to_dict(), "message": "Profile updated."})


@auth_bp.get("/profile/semesters")
def get_semester_summary():
    """Return semester-wise saved data counts scoped strictly to the current user."""
    user = get_current_user()
    if user is None:
        return jsonify({"error": "Sign in required to manage semester records."}), 401

    completed = set(user.get_completed_semesters())
    semesters_db = (
        Semester.query.filter_by(course=user.course)
        .order_by(Semester.semester_number.asc())
        .all()
    )
    semesters = []
    seen_nums = set()
    for s_obj in semesters_db:
        if s_obj.semester_number in seen_nums and s_obj.id != user.active_semester_id:
            continue
        seen_nums.add(s_obj.semester_number)
        papers_cnt = SourcePaper.query.filter(user_filter(SourcePaper, user), SourcePaper.semester_id == s_obj.id).count()
        pyqs_cnt = PYQ.query.filter(user_filter(PYQ, user), PYQ.semester_id == s_obj.id).count()
        syl_cnt = SyllabusUnit.query.filter(user_filter(SyllabusUnit, user), SyllabusUnit.semester_id == s_obj.id).count()
        subj_cnt = Subject.query.filter(user_filter(Subject, user), Subject.semester_id == s_obj.id).count()
        gen_cnt = GeneratedPaper.query.filter(user_filter(GeneratedPaper, user), GeneratedPaper.semester_id == s_obj.id).count()
        total_items = papers_cnt + pyqs_cnt + syl_cnt + subj_cnt + gen_cnt
        if s_obj.semester_number == user.semester or s_obj.semester_number in completed or total_items > 0 or s_obj.status == "active":
            semesters.append(
                {
                    "id": s_obj.id,
                    "semester": s_obj.semester_number,
                    "name": s_obj.name,
                    "academic_year": s_obj.academic_year,
                    "status": s_obj.status,
                    "is_active": (s_obj.id == user.active_semester_id) or (s_obj.semester_number == user.semester),
                    "completed": s_obj.semester_number in completed,
                    "papers": papers_cnt,
                    "pyqs": pyqs_cnt,
                    "syllabus_units": syl_cnt,
                    "subjects": subj_cnt,
                    "generated_papers": gen_cnt,
                }
            )
    return jsonify(
        {
            "active_semester": user.semester,
            "active_semester_id": user.active_semester_id,
            "completed_semesters": sorted(completed),
            "semesters": semesters,
        }
    )


@auth_bp.post("/profile/complete-semester")
def complete_and_upgrade_semester():
    """Mark current semester completed and switch to next active semester (preserving all old data)."""
    user = get_current_user()
    if user is None:
        return jsonify({"error": "Sign in required."}), 401

    current_sem = int(user.semester or 3)
    completed = set(user.get_completed_semesters())
    completed.add(current_sem)
    user.completed_semesters_json = json.dumps(sorted(completed))

    next_sem = next((s for s in range(current_sem + 1, 9) if s not in completed), current_sem)
    user.semester = next_sem
    sem_obj = Semester.query.filter_by(
        course=user.course,
        semester_number=next_sem,
        status="active",
    ).first()
    user.active_semester_id = sem_obj.id if sem_obj else None
    db.session.commit()

    return jsonify(
        {
            "profile": user.to_dict(),
            "completed_semester": current_sem,
            "new_semester": next_sem,
            "message": (
                f"Semester {current_sem} marked completed and upgraded to Semester {next_sem}. Old records remain preserved."
                if next_sem != current_sem
                else f"Semester {current_sem} marked completed."
            ),
        }
    )


@auth_bp.delete("/profile/semester/<int:sem>")
def delete_semester_data(sem: int):
    """Delete only the current user's academic data for a specific semester."""
    user = get_current_user()
    if user is None:
        return jsonify({"error": "Sign in required."}), 401
    if not (1 <= sem <= 12):
        return jsonify({"error": "Invalid semester number."}), 400

    del_pyqs = PYQ.query.filter(PYQ.user_id == user.id, PYQ.semester == sem).delete(synchronize_session=False)
    del_papers = SourcePaper.query.filter(SourcePaper.user_id == user.id, SourcePaper.semester == sem).delete(synchronize_session=False)
    del_syl = SyllabusUnit.query.filter(SyllabusUnit.user_id == user.id, SyllabusUnit.semester == sem).delete(synchronize_session=False)
    del_subj = Subject.query.filter(Subject.user_id == user.id, Subject.semester == sem).delete(synchronize_session=False)
    del_gen = GeneratedPaper.query.filter(GeneratedPaper.user_id == user.id, GeneratedPaper.semester == sem).delete(synchronize_session=False)
    db.session.commit()

    return jsonify(
        {
            "deleted_semester": sem,
            "deleted": {
                "pyqs": del_pyqs,
                "papers": del_papers,
                "syllabus_units": del_syl,
                "subjects": del_subj,
                "generated_papers": del_gen,
            },
            "message": f"Deleted your Semester {sem} academic data ({del_papers} papers, {del_pyqs} PYQs). Calendar & To-Do tasks were preserved.",
        }
    )


@auth_bp.put("/profile/password")
def update_user_password():
    """Allow logged-in user to change their own password."""
    user = get_current_user()
    if user is None:
        return jsonify({"error": "Please sign in with an account to change your password."}), 401

    data = request.get_json(silent=True) or {}
    current_pw = str(data.get("current_password") or "")
    new_pw = str(data.get("new_password") or "")
    if not user.password_hash or not check_password_hash(user.password_hash, current_pw):
        return jsonify({"error": "Current password is incorrect."}), 401
    if len(new_pw) < 6:
        return jsonify({"error": "New password must be at least 6 characters long."}), 400

    user.password_hash = generate_password_hash(new_pw)
    db.session.commit()
    return jsonify({"updated": True, "message": "Password changed successfully."})


@auth_bp.put("/profile/ai-config")
def update_user_ai_config():
    """Save or clear personal AI settings (or temporary Guest AI settings)."""
    from services.ai_service import clean_api_key, clean_model_name, get_effective_ai_config

    user = get_current_user()
    if user is not None:
        data = request.get_json(silent=True) or {}
        if data.get("clear_key") is True:
            user.gemini_api_key = ""
        elif "api_key" in data and str(data["api_key"]).strip():
            user.gemini_api_key = clean_api_key(str(data["api_key"]))

        if "model" in data:
            raw_model = str(data["model"] or "").strip()
            user.gemini_model = clean_model_name(raw_model)[:100] if raw_model else ""

        db.session.commit()
        effective = get_effective_ai_config()
        return jsonify(
            {
                "profile": user.to_dict(),
                "effective_ai": {
                    "provider": effective["provider"],
                    "model": effective["model"],
                    "api_key_configured": bool(effective["api_key"]),
                    "source": effective["source"],
                },
                "message": f"Personal AI settings saved ({effective['provider']} • {effective['model']}).",
            }
        )

    if is_guest_session():
        ws = get_guest_workspace(get_guest_id())
        data = request.get_json(silent=True) or {}
        if data.get("clear_key") is True:
            ws["ai_key"] = ""
        elif "api_key" in data and str(data["api_key"]).strip():
            ws["ai_key"] = clean_api_key(str(data["api_key"]))
        if "model" in data:
            raw_m = str(data["model"] or "").strip()
            ws["ai_model"] = clean_model_name(raw_m)[:100] if raw_m else ""
        effective = get_effective_ai_config()
        return jsonify(
            {
                "guest_mode": True,
                "effective_ai": {
                    "provider": effective["provider"],
                    "model": effective["model"],
                    "api_key_configured": bool(effective["api_key"]),
                    "source": effective["source"],
                },
                "message": f"Temporary Guest AI settings updated ({effective['model']}).",
            }
        )

    return jsonify({"error": "Please sign in or enter Guest Mode to configure AI settings."}), 401


@auth_bp.post("/profile/ai-test")
def test_user_ai_config():
    """Test the logged-in user's (or guest's) API key and model live."""
    from services.ai_service import clean_api_key, clean_model_name, get_effective_ai_config, test_gemini_connection

    if get_current_user() is None and not is_guest_session():
        return jsonify({"error": "Please sign in or continue as guest to test AI settings."}), 401

    data = request.get_json(silent=True) or {}
    effective = get_effective_ai_config()
    test_key = clean_api_key(str(data.get("api_key") or "")) or effective["api_key"]
    test_model = clean_model_name(str(data.get("model") or effective["model"]))

    result = test_gemini_connection(test_key, test_model)
    return jsonify(result), (200 if result.get("ok") else 400)


@auth_bp.post("/profile/ai-models")
def list_user_ai_models():
    """Fetch available Gemini models for the logged-in user's or guest's API key."""
    from services.ai_service import clean_api_key, get_effective_ai_config, list_available_gemini_models

    if get_current_user() is None and not is_guest_session():
        return jsonify({"error": "Please sign in or continue as guest to fetch models."}), 401

    data = request.get_json(silent=True) or {}
    effective = get_effective_ai_config()
    key = clean_api_key(str(data.get("api_key") or "")) or effective["api_key"]
    result = list_available_gemini_models(key)
    return jsonify(result), (200 if result.get("ok") else 400)
