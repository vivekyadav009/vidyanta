"""Session authentication, user data isolation, and semester scope helpers."""

from typing import List, Optional, Tuple
from flask import jsonify, session
from sqlalchemy import or_
from models import Semester, StudentProfile, db


def get_current_user() -> Optional[StudentProfile]:
    """Return the signed-in StudentProfile if present and active, else None."""
    uid = session.get("user_id")
    if not uid:
        return None
    user = db.session.get(StudentProfile, int(uid))
    if user is None or not user.is_active:
        return None
    return user


def user_filter(model_cls, user: Optional[StudentProfile] = None):
    """Scope database queries to the current user's records (plus legacy unowned rows)."""
    if user is None:
        user = get_current_user()
    if user is None:
        return model_cls.user_id.is_(None)
    return or_(model_cls.user_id == user.id, model_cls.user_id.is_(None))


def is_guest_session() -> bool:
    """Return True when the current session is an active Guest session."""
    return bool(session.get("guest_mode") and session.get("guest_id") and not session.get("user_id"))


def get_guest_id() -> Optional[str]:
    if is_guest_session():
        return str(session.get("guest_id"))
    return None


def require_platform_access() -> Optional[Tuple]:
    """Ensure caller is either an active authenticated user or in Guest Mode."""
    uid = session.get("user_id")
    if uid:
        user = db.session.get(StudentProfile, int(uid))
        if user is None:
            session.pop("user_id", None)
        elif not user.is_active:
            session.pop("user_id", None)
            return jsonify({"error": "Your account has been disabled by an administrator."}), 403
        else:
            return None
    if is_guest_session():
        return None
    return jsonify({"error": "Authentication required. Please sign in, register, or continue as guest."}), 401


def resolve_user_semester(user: Optional[StudentProfile] = None) -> Tuple[Optional[int], int, str]:
    """Return (semester_id, semester_number, course) for the current user or guest."""
    if user is None:
        user = get_current_user()

    if user is not None:
        course = (user.course or "B.Tech CSE").strip() or "B.Tech CSE"
        if user.active_semester_id:
            sem_obj = db.session.get(Semester, int(user.active_semester_id))
            if (
                sem_obj is not None
                and sem_obj.status != "disabled"
                and sem_obj.course.casefold() == course.casefold()
            ):
                return sem_obj.id, sem_obj.semester_number, sem_obj.course
        sem_num = int(user.semester or 3)
        sem_obj = (
            Semester.query.filter_by(course=course, semester_number=sem_num)
            .filter(Semester.status != "disabled")
            .first()
        )
        if sem_obj is not None:
            user.active_semester_id = sem_obj.id
            user.semester = sem_obj.semester_number
            db.session.commit()
            return sem_obj.id, sem_obj.semester_number, sem_obj.course
        return None, sem_num, course

    # Guest session
    g_sem_id = session.get("guest_semester_id")
    if g_sem_id:
        sem_obj = db.session.get(Semester, int(g_sem_id))
        if (
            sem_obj is not None
            and sem_obj.status == "active"
            and sem_obj.course.casefold() == str(session.get("guest_course") or "").casefold()
        ):
            return sem_obj.id, sem_obj.semester_number, sem_obj.course

    g_sem_num = int(session.get("guest_semester") or 3)
    g_course = str(session.get("guest_course") or "").strip()
    if not g_course:
        return None, g_sem_num, ""
    sem_obj = (
        Semester.query.filter_by(course=g_course, semester_number=g_sem_num, status="active")
        .first()
    )
    if sem_obj is not None:
        return sem_obj.id, sem_obj.semester_number, sem_obj.course
    return None, g_sem_num, g_course


def get_active_semester_scope() -> Tuple[int, List[int]]:
    """Return (active_semester_number, completed_semesters) for the current user or Guest session."""
    user = get_current_user()
    if user is not None:
        _sid, sem_num, _course = resolve_user_semester(user)
        return sem_num, user.get_completed_semesters()
    return int(session.get("guest_semester") or 3), []
