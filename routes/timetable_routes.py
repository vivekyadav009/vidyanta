"""Semester-aware Subjects CRUD and Smart Calendar session routes."""

from datetime import date, datetime
from types import SimpleNamespace
from flask import Blueprint, jsonify, request
from models import Subject, TimetableSession, db
from services.auth_helpers import (
    get_current_user,
    get_guest_id,
    is_guest_session,
    require_platform_access,
    resolve_user_semester,
    user_filter,
)
from services.guest_store import get_guest_workspace, next_id
from services.migrations import get_or_resolve_semester
from services.timetable_service import generate_smart_timetable

timetable_bp = Blueprint("timetable", __name__, url_prefix="/api")


@timetable_bp.before_request
def _check_access():
    return require_platform_access()


# -------------------- Semester-Scoped Subjects CRUD --------------------

@timetable_bp.get("/subjects")
def list_subjects():
    """List enrolled subjects strictly scoped to the current user & active semester."""
    user = get_current_user()
    sem_id, active_sem, _course = resolve_user_semester(user)

    if is_guest_session():
        ws = get_guest_workspace(get_guest_id())
        items = sorted(
            [s for s in ws["subjects"] if s.get("semester") == active_sem],
            key=lambda s: (s.get("exam_date") or "9999-12-31", s["code"]),
        )
        return jsonify({"subjects": items, "active_semester": active_sem})

    q = Subject.query.filter(user_filter(Subject, user))
    if sem_id is not None:
        q = q.filter(Subject.semester_id == sem_id)
    else:
        q = q.filter(Subject.semester == active_sem)
    subjects = q.order_by(Subject.exam_date.asc(), Subject.code.asc()).all()
    return jsonify({"subjects": [s.to_dict() for s in subjects], "active_semester": active_sem})


@timetable_bp.post("/subjects")
def create_subject():
    """Create a subject strictly under a specific semester (allowing same subject name across different semesters)."""
    data = request.get_json(silent=True) or {}
    code = str(data.get("code") or "").strip().upper()[:32]
    name = str(data.get("name") or "").strip()[:160]
    course = str(data.get("course") or "B.Tech CSE").strip()[:120] or "B.Tech CSE"

    if not code or not name:
        return jsonify({"error": "Subject code and name are required."}), 400

    user = get_current_user()
    default_sem_id, default_sem_num, user_course = resolve_user_semester(user)
    try:
        semester = int(data.get("semester") or default_sem_num)
        difficulty = max(1, min(5, int(data.get("difficulty") or 3)))
        prep_pct = max(0, min(100, int(data.get("preparation_percent") or 0)))
        total_units = max(1, min(10, int(data.get("total_units") or 5)))
        completed_units = max(0, min(total_units, int(data.get("completed_units") or 0)))
    except (TypeError, ValueError):
        return jsonify({"error": "Numeric fields for subject must be valid integers."}), 400

    exam_date = str(data.get("exam_date") or "").strip() or None
    if exam_date:
        try:
            datetime.strptime(exam_date, "%Y-%m-%d")
        except ValueError:
            return jsonify({"error": "Exam date must use YYYY-MM-DD format."}), 400

    if is_guest_session():
        ws = get_guest_workspace(get_guest_id())
        if any(s["code"] == code and s["semester"] == semester for s in ws["subjects"]):
            return jsonify({"error": f"Subject {code} already exists in Semester {semester}."}), 409
        subj = {
            "id": next_id(ws),
            "code": code,
            "name": name,
            "course": course,
            "semester": semester,
            "exam_date": exam_date,
            "difficulty": difficulty,
            "preparation_percent": prep_pct,
            "completed_units": completed_units,
            "total_units": total_units,
        }
        ws["subjects"].append(subj)
        return jsonify({"subject": subj}), 201

    sem_obj = get_or_resolve_semester(semester, course or user_course, data.get("semester_id") or (default_sem_id if semester == default_sem_num else None))
    if sem_obj is None:
        return jsonify({"error": "Target semester does not exist."}), 400
    if sem_obj.status == "disabled":
        return jsonify({"error": f"{sem_obj.name} is currently disabled."}), 403

    if Subject.query.filter_by(user_id=user.id if user else None, semester_id=sem_obj.id, code=code).first():
        return jsonify({"error": f"Subject {code} already exists in {sem_obj.name}."}), 409

    subject = Subject(
        user_id=user.id if user else None,
        semester_id=sem_obj.id,
        course=sem_obj.course,
        code=code,
        name=name,
        semester=sem_obj.semester_number,
        exam_date=exam_date,
        difficulty=difficulty,
        preparation_percent=prep_pct,
        completed_units=completed_units,
        total_units=total_units,
    )
    db.session.add(subject)
    db.session.commit()
    return jsonify({"subject": subject.to_dict()}), 201


@timetable_bp.put("/subjects/<int:subject_id>")
def update_subject(subject_id: int):
    """Update an enrolled subject."""
    data = request.get_json(silent=True) or {}
    if is_guest_session():
        ws = get_guest_workspace(get_guest_id())
        subj = next((s for s in ws["subjects"] if s["id"] == subject_id), None)
        if subj is None:
            return jsonify({"error": "Subject not found."}), 404
        if "code" in data and str(data["code"]).strip():
            new_code = str(data["code"]).strip().upper()[:32]
            if any(
                s["code"] == new_code and s["semester"] == subj["semester"] and s["id"] != subject_id
                for s in ws["subjects"]
            ):
                return jsonify({"error": f"Subject {new_code} already exists in this semester."}), 409
            subj["code"] = new_code
        if "name" in data and str(data["name"]).strip():
            subj["name"] = str(data["name"]).strip()[:160]
        if "exam_date" in data:
            subj["exam_date"] = str(data["exam_date"] or "").strip() or None
        if "difficulty" in data:
            subj["difficulty"] = max(1, min(5, int(data["difficulty"])))
        if "preparation_percent" in data:
            subj["preparation_percent"] = max(0, min(100, int(data["preparation_percent"])))
        if "total_units" in data:
            subj["total_units"] = max(1, min(10, int(data["total_units"])))
        if "completed_units" in data:
            subj["completed_units"] = max(0, min(subj["total_units"], int(data["completed_units"])))
        return jsonify({"subject": subj})

    user = get_current_user()
    subject = Subject.query.filter(user_filter(Subject, user), Subject.id == subject_id).first()
    if subject is None:
        return jsonify({"error": "Subject not found."}), 404

    if "code" in data and str(data["code"]).strip():
        new_code = str(data["code"]).strip().upper()[:32]
        conflict = Subject.query.filter(
            Subject.user_id == subject.user_id,
            Subject.semester_id == subject.semester_id,
            Subject.code == new_code,
            Subject.id != subject_id,
        ).first()
        if conflict:
            return jsonify({"error": f"Subject {new_code} already exists in this semester."}), 409
        subject.code = new_code
    if "name" in data and str(data["name"]).strip():
        subject.name = str(data["name"]).strip()[:160]
    if "exam_date" in data:
        ex = str(data["exam_date"] or "").strip() or None
        if ex:
            try:
                datetime.strptime(ex, "%Y-%m-%d")
            except ValueError:
                return jsonify({"error": "Exam date must use YYYY-MM-DD format."}), 400
        subject.exam_date = ex
    if "difficulty" in data:
        subject.difficulty = max(1, min(5, int(data["difficulty"])))
    if "preparation_percent" in data:
        subject.preparation_percent = max(0, min(100, int(data["preparation_percent"])))
    if "total_units" in data:
        subject.total_units = max(1, min(10, int(data["total_units"])))
    if "completed_units" in data:
        subject.completed_units = max(0, min(subject.total_units, int(data["completed_units"])))

    db.session.commit()
    return jsonify({"subject": subject.to_dict()})


@timetable_bp.delete("/subjects/<int:subject_id>")
def delete_subject(subject_id: int):
    """Delete an enrolled subject."""
    if is_guest_session():
        ws = get_guest_workspace(get_guest_id())
        before = len(ws["subjects"])
        ws["subjects"] = [s for s in ws["subjects"] if s["id"] != subject_id]
        if len(ws["subjects"]) == before:
            return jsonify({"error": "Subject not found."}), 404
        return jsonify({"deleted": True})

    user = get_current_user()
    subject = Subject.query.filter(user_filter(Subject, user), Subject.id == subject_id).first()
    if subject is None:
        return jsonify({"error": "Subject not found."}), 404
    db.session.delete(subject)
    db.session.commit()
    return jsonify({"deleted": True})


# -------------------- Smart Calendar & Study Sessions --------------------

@timetable_bp.get("/timetable/sessions")
def list_sessions():
    """List scheduled study sessions for the current user, optionally filtered by date."""
    filter_date = (request.args.get("date") or "").strip()
    if is_guest_session():
        ws = get_guest_workspace(get_guest_id())
        rows = [s for s in ws["timetable_sessions"] if not filter_date or s["date"] == filter_date]
        rows.sort(key=lambda s: (s["date"], s["start_time"], s["id"]))
        return jsonify({"sessions": rows})

    user = get_current_user()
    query = TimetableSession.query.filter(user_filter(TimetableSession, user))
    if filter_date:
        query = query.filter_by(date=filter_date)
    rows = query.order_by(TimetableSession.date.asc(), TimetableSession.start_time.asc(), TimetableSession.id.asc()).all()
    return jsonify({"sessions": [s.to_dict() for s in rows]})


@timetable_bp.post("/timetable/generate")
def generate_timetable():
    """Run deterministic priority-weighted timetable generator for active semester subjects."""
    data = request.get_json(silent=True) or {}
    horizon_days = int(data.get("horizon_days") or 7)
    daily_hours = float(data.get("daily_hours") or 4.0)
    start_time = str(data.get("start_time") or "18:00").strip()
    include_weekends = bool(data.get("include_weekends", True))
    replace_existing = bool(data.get("replace_existing", True))
    user = get_current_user()
    sem_id, active_sem, _course = resolve_user_semester(user)

    if is_guest_session():
        ws = get_guest_workspace(get_guest_id())
        subj_objs = [
            SimpleNamespace(**s)
            for s in sorted(
                [x for x in ws["subjects"] if x.get("semester") == active_sem],
                key=lambda x: x["code"],
            )
        ]
        result = generate_smart_timetable(
            subjects=subj_objs,
            horizon_days=horizon_days,
            daily_hours=daily_hours,
            start_time=start_time,
            include_weekends=include_weekends,
            start_date=date.today(),
            guest_ws=ws,
        )
        if "error" in result:
            return jsonify(result), 400
        today_str = date.today().isoformat()
        if replace_existing:
            ws["timetable_sessions"] = [
                s for s in ws["timetable_sessions"] if not (s["date"] >= today_str and not s["completed"])
            ]
        created = []
        for item in result["sessions"]:
            rec = {**item, "id": next_id(ws)}
            ws["timetable_sessions"].append(rec)
            created.append(rec)
        return jsonify(
            {
                "sessions": created,
                "priorities": result["priorities"],
                "study_days": result["study_days"],
                "total_minutes": result["total_minutes"],
                "message": f"Generated {len(created)} study sessions across {result['study_days']} days.",
            }
        ), 201

    subj_q = Subject.query.filter(user_filter(Subject, user))
    if sem_id is not None:
        subj_q = subj_q.filter(Subject.semester_id == sem_id)
    else:
        subj_q = subj_q.filter(Subject.semester == active_sem)
    subjects = subj_q.order_by(Subject.code.asc()).all()
    result = generate_smart_timetable(
        subjects=subjects,
        horizon_days=horizon_days,
        daily_hours=daily_hours,
        start_time=start_time,
        include_weekends=include_weekends,
        start_date=date.today(),
    )
    if "error" in result:
        return jsonify(result), 400

    if replace_existing:
        today_str = date.today().isoformat()
        TimetableSession.query.filter(
            user_filter(TimetableSession, user),
            TimetableSession.date >= today_str,
            TimetableSession.completed.is_(False),
        ).delete(synchronize_session=False)

    created = []
    for item in result["sessions"]:
        sess = TimetableSession(
            user_id=user.id if user else None,
            semester_id=sem_id,
            subject_code=item["subject_code"],
            subject_name=item["subject_name"],
            topic=item["topic"],
            date=item["date"],
            start_time=item["start_time"],
            end_time=item["end_time"],
            duration_minutes=item["duration_minutes"],
            session_type=item["session_type"],
            difficulty=item["difficulty"],
            completed=False,
        )
        db.session.add(sess)
        created.append(sess)

    db.session.commit()
    return jsonify(
        {
            "sessions": [s.to_dict() for s in created],
            "priorities": result["priorities"],
            "study_days": result["study_days"],
            "total_minutes": result["total_minutes"],
            "message": f"Generated {len(created)} study sessions across {result['study_days']} days.",
        }
    ), 201


@timetable_bp.post("/timetable/sessions")
def create_session():
    """Manually add a study session."""
    data = request.get_json(silent=True) or {}
    subject_code = str(data.get("subject_code") or "").strip().upper()
    subject_name = str(data.get("subject_name") or "").strip()
    topic = str(data.get("topic") or "").strip()
    sess_date = str(data.get("date") or date.today().isoformat()).strip()
    start_time = str(data.get("start_time") or "18:00").strip()
    end_time = str(data.get("end_time") or "19:00").strip()
    duration_minutes = int(data.get("duration_minutes") or 60)
    session_type = str(data.get("session_type") or "Concept & PYQ").strip()
    difficulty = max(1, min(5, int(data.get("difficulty") or 3)))

    if not subject_code or not topic:
        return jsonify({"error": "Subject code and topic are required."}), 400

    if is_guest_session():
        ws = get_guest_workspace(get_guest_id())
        if not subject_name:
            found = next((s for s in ws["subjects"] if s["code"] == subject_code), None)
            subject_name = found["name"] if found else subject_code
        rec = {
            "id": next_id(ws),
            "subject_code": subject_code,
            "subject_name": subject_name,
            "topic": topic[:200],
            "date": sess_date,
            "start_time": start_time,
            "end_time": end_time,
            "duration_minutes": max(15, duration_minutes),
            "session_type": session_type[:40],
            "difficulty": difficulty,
            "completed": bool(data.get("completed", False)),
        }
        ws["timetable_sessions"].append(rec)
        return jsonify({"session": rec}), 201

    user = get_current_user()
    sem_id, _active_sem, _course = resolve_user_semester(user)
    if not subject_name:
        subj = Subject.query.filter(
            user_filter(Subject, user),
            Subject.semester_id == sem_id if sem_id is not None else Subject.semester == _active_sem,
            Subject.code == subject_code,
        ).first()
        subject_name = subj.name if subj else subject_code

    sess = TimetableSession(
        user_id=user.id if user else None,
        semester_id=sem_id,
        subject_code=subject_code,
        subject_name=subject_name,
        topic=topic[:200],
        date=sess_date,
        start_time=start_time,
        end_time=end_time,
        duration_minutes=max(15, duration_minutes),
        session_type=session_type[:40],
        difficulty=difficulty,
        completed=bool(data.get("completed", False)),
    )
    db.session.add(sess)
    db.session.commit()
    return jsonify({"session": sess.to_dict()}), 201


@timetable_bp.put("/timetable/sessions/<int:session_id>")
def update_session(session_id: int):
    """Update a study session or toggle completion."""
    data = request.get_json(silent=True) or {}
    if is_guest_session():
        ws = get_guest_workspace(get_guest_id())
        sess = next((s for s in ws["timetable_sessions"] if s["id"] == session_id), None)
        if sess is None:
            return jsonify({"error": "Study session not found."}), 404
        for field in ("subject_code", "subject_name", "topic", "date", "start_time", "end_time", "session_type"):
            if field in data and str(data[field]).strip():
                val = str(data[field]).strip()
                if field == "subject_code":
                    val = val.upper()
                sess[field] = val
        if "duration_minutes" in data:
            sess["duration_minutes"] = max(15, int(data["duration_minutes"]))
        if "difficulty" in data:
            sess["difficulty"] = max(1, min(5, int(data["difficulty"])))
        if "completed" in data:
            sess["completed"] = bool(data["completed"])
        return jsonify({"session": sess})

    user = get_current_user()
    sess = TimetableSession.query.filter(
        user_filter(TimetableSession, user), TimetableSession.id == session_id
    ).first()
    if sess is None:
        return jsonify({"error": "Study session not found."}), 404

    for field in ("subject_code", "subject_name", "topic", "date", "start_time", "end_time", "session_type"):
        if field in data and str(data[field]).strip():
            val = str(data[field]).strip()
            if field == "subject_code":
                val = val.upper()
            setattr(sess, field, val)
    if "duration_minutes" in data:
        sess.duration_minutes = max(15, int(data["duration_minutes"]))
    if "difficulty" in data:
        sess.difficulty = max(1, min(5, int(data["difficulty"])))
    if "completed" in data:
        sess.completed = bool(data["completed"])

    db.session.commit()
    return jsonify({"session": sess.to_dict()})


@timetable_bp.delete("/timetable/sessions/<int:session_id>")
def delete_session(session_id: int):
    """Delete a study session."""
    if is_guest_session():
        ws = get_guest_workspace(get_guest_id())
        before = len(ws["timetable_sessions"])
        ws["timetable_sessions"] = [s for s in ws["timetable_sessions"] if s["id"] != session_id]
        if len(ws["timetable_sessions"]) == before:
            return jsonify({"error": "Study session not found."}), 404
        return jsonify({"deleted": True})

    user = get_current_user()
    sess = TimetableSession.query.filter(
        user_filter(TimetableSession, user), TimetableSession.id == session_id
    ).first()
    if sess is None:
        return jsonify({"error": "Study session not found."}), 404
    db.session.delete(sess)
    db.session.commit()
    return jsonify({"deleted": True})
