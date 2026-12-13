"""Course-wise & Semester-wise interactive Syllabus upload and tracker routes (Registered Users Only)."""

import json
from flask import Blueprint, jsonify, request
from models import PYQ, Subject, SyllabusUnit, db
from services.auth_helpers import (
    get_current_user,
    is_guest_session,
    resolve_user_semester,
    user_filter,
)
from services.migrations import get_or_resolve_semester
from services.txt_parser_service import (
    extract_paper_metadata,
    extract_text_from_pdf_bytes,
    parse_syllabus_text,
)

syllabus_bp = Blueprint("syllabus", __name__, url_prefix="/api/syllabus")


@syllabus_bp.before_request
def _require_registered_user():
    """Guests may view shared syllabi; uploads and personal tracking require sign-in."""
    if is_guest_session() and request.method == "GET" and request.endpoint == "syllabus.list_syllabus":
        return None
    if is_guest_session():
        return (
            jsonify(
                {
                    "error": "Syllabus upload and tracking are available only for registered accounts. Please sign in or create an account."
                }
            ),
            403,
        )
    if get_current_user() is None:
        return jsonify({"error": "Authentication required. Please sign in or register."}), 401
    return None


def _sync_subject_readiness_from_syllabus(subject_id: int) -> None:
    """Recalculate Subject completed_units and preparation_percent from syllabus checklist."""
    subj = db.session.get(Subject, subject_id)
    if not subj:
        return
    units = SyllabusUnit.query.filter_by(subject_id=subject_id).all()
    if not units:
        return
    total_t = 0
    done_t = 0
    done_u = 0
    for u in units:
        d = u.to_dict()
        t_len = len(d["topics"])
        c_len = len(d["completed_topics"])
        total_t += t_len
        done_t += c_len
        if t_len > 0 and c_len >= t_len:
            done_u += 1
    subj.total_units = len(units)
    subj.completed_units = done_u
    subj.preparation_percent = round((done_t / total_t) * 100) if total_t else 0
    db.session.commit()


@syllabus_bp.get("")
def list_syllabus():
    """List syllabus units strictly scoped to active semester & user, enriched with PYQ counts."""
    course = (request.args.get("course") or "").strip()
    subject_code = (request.args.get("subject_code") or "").strip().upper()
    user = get_current_user()
    sem_id, active_sem, _course = resolve_user_semester(user)

    syl_q = SyllabusUnit.query.filter(user_filter(SyllabusUnit, user))
    pyq_q = PYQ.query.filter(user_filter(PYQ, user))
    if sem_id is not None:
        syl_q = syl_q.filter(SyllabusUnit.semester_id == sem_id)
        pyq_q = pyq_q.filter(PYQ.semester_id == sem_id)
    else:
        if user is None:
            syl_q = syl_q.filter(False)
            pyq_q = pyq_q.filter(False)
        else:
            syl_q = syl_q.filter(SyllabusUnit.user_id == user.id, SyllabusUnit.semester == active_sem)
            pyq_q = pyq_q.filter(PYQ.user_id == user.id, PYQ.semester == active_sem)

    raw_units = [
        u.to_dict()
        for u in syl_q.order_by(SyllabusUnit.subject_code.asc(), SyllabusUnit.unit_number.asc()).all()
    ]
    pyq_counts = {}
    for q in pyq_q.all():
        if q.unit is not None:
            key = (q.subject_code, q.unit)
            pyq_counts[key] = pyq_counts.get(key, 0) + 1

    courses = sorted({u["course"] for u in raw_units if u.get("course")})
    filtered = [
        u
        for u in raw_units
        if (not course or u.get("course", "").lower() == course.lower())
        and (not subject_code or u["subject_code"] == subject_code)
    ]
    filtered.sort(key=lambda u: (u["course"], u["semester"], u["subject_code"], u["unit_number"]))

    enriched = [
        {**u, "pyq_count": pyq_counts.get((u["subject_code"], u["unit_number"]), 0)}
        for u in filtered
    ]

    subjects_summary = {}
    for u in enriched:
        sc = u["subject_code"]
        entry = subjects_summary.setdefault(
            sc,
            {
                "subject_id": u.get("subject_id"),
                "subject_code": sc,
                "subject_name": u["subject_name"],
                "course": u["course"],
                "semester": u["semester"],
                "unit_count": 0,
                "total_topics": 0,
                "completed_topics": 0,
                "units": [],
            },
        )
        entry["unit_count"] += 1
        entry["total_topics"] += len(u.get("topics", []))
        entry["completed_topics"] += len(u.get("completed_topics", []))
        entry["units"].append(u)

    for entry in subjects_summary.values():
        tot = entry["total_topics"]
        entry["progress_percent"] = round((entry["completed_topics"] / tot) * 100) if tot else 0

    return jsonify(
        {
            "active_semester": active_sem,
            "active_semester_id": sem_id,
            "courses": courses,
            "subjects": list(subjects_summary.values()),
            "total_units": len(enriched),
        }
    )


@syllabus_bp.post("/parse-preview")
def parse_syllabus_preview():
    """Parse an uploaded .pdf / .txt syllabus cleanly into units and sub-chapters."""
    raw_text = ""
    filename = "syllabus.txt"

    if "file" in request.files and request.files["file"].filename:
        uploaded = request.files["file"]
        filename = uploaded.filename
        raw_bytes = uploaded.read()
        is_pdf = filename.lower().endswith(".pdf") or raw_bytes[:4] == b"%PDF"
        if is_pdf:
            try:
                raw_text = extract_text_from_pdf_bytes(raw_bytes)
            except Exception as exc:
                return jsonify({"error": f"Could not read syllabus PDF: {exc}"}), 400
        else:
            try:
                raw_text = raw_bytes.decode("utf-8")
            except UnicodeDecodeError:
                raw_text = raw_bytes.decode("latin-1", errors="replace")
    else:
        data = request.get_json(silent=True) or {}
        raw_text = str(data.get("raw_text") or "")
        filename = str(data.get("filename") or filename)

    if not raw_text.strip():
        return jsonify({"error": "Please upload a .pdf/.txt syllabus file or paste syllabus text."}), 400

    meta = extract_paper_metadata(raw_text)
    units = parse_syllabus_text(raw_text)

    if not units:
        return jsonify({"error": "Could not detect syllabus units or topics in the provided text."}), 400

    return jsonify(
        {
            "filename": filename,
            "detected_meta": meta,
            "units": units,
            "count": len(units),
            "analyzed_by": "Structured Chapter Parser",
        }
    )


@syllabus_bp.post("/import")
def import_syllabus():
    """Save course-wise & semester-scoped syllabus units into SQLite."""
    user = get_current_user()
    data = request.get_json(silent=True) or {}
    subject_code = str(data.get("subject_code") or "").strip().upper()[:32]
    subject_name = str(data.get("subject_name") or "").strip()[:160]
    course = str(data.get("course") or "B.Tech CSE").strip()[:120] or "B.Tech CSE"
    units = data.get("units") or []

    try:
        semester = int(data.get("semester") or 3)
    except (TypeError, ValueError):
        return jsonify({"error": "Semester must be an integer."}), 400

    if not subject_code or not subject_name:
        return jsonify({"error": "Subject Code and Subject Name are required."}), 400
    if not isinstance(units, list) or len(units) == 0:
        return jsonify({"error": "At least one syllabus unit is required."}), 400

    sem_obj = get_or_resolve_semester(semester, course, data.get("semester_id"))
    if sem_obj is None:
        return jsonify({"error": "Selected semester not found."}), 400
    if sem_obj.status != "active":
        return jsonify({"error": f"{sem_obj.name} is currently {sem_obj.status}."}), 403

    subj = Subject.query.filter_by(
        user_id=user.id if user else None,
        semester_id=sem_obj.id,
        code=subject_code,
    ).first()
    if subj is None:
        subj = Subject(
            user_id=user.id if user else None,
            semester_id=sem_obj.id,
            course=course,
            code=subject_code,
            name=subject_name,
            semester=sem_obj.semester_number,
            difficulty=3,
            preparation_percent=0,
            completed_units=0,
            total_units=len(units),
        )
        db.session.add(subj)
        db.session.flush()

    SyllabusUnit.query.filter_by(
        user_id=user.id if user else None,
        semester_id=sem_obj.id,
        subject_code=subject_code,
    ).delete(synchronize_session=False)

    for u in units:
        u_num = int(u.get("unit_number") or 1)
        u_title = str(u.get("unit_title") or f"Unit {u_num}")[:200]
        topics = [str(t).strip() for t in (u.get("topics") or []) if str(t).strip()]
        chapters = u.get("chapters") or [{"chapter": u_title, "topics": topics}]
        db.session.add(
            SyllabusUnit(
                user_id=user.id if user else None,
                semester_id=sem_obj.id,
                subject_id=subj.id,
                subject_code=subject_code,
                subject_name=subject_name,
                course=course,
                semester=sem_obj.semester_number,
                unit_number=u_num,
                unit_title=u_title,
                chapters_json=json.dumps(chapters),
                topics_json=json.dumps(topics),
                completed_topics_json="[]",
            )
        )
    db.session.commit()
    _sync_subject_readiness_from_syllabus(subj.id)
    return jsonify({"imported_units": len(units), "message": f"Saved {len(units)} syllabus units for {subject_name} ({sem_obj.name})."}), 201


@syllabus_bp.post("/units/<int:unit_id>/toggle-topic")
def toggle_syllabus_topic(unit_id: int):
    """Toggle completion of a syllabus topic and sync Subject readiness %."""
    user = get_current_user()
    data = request.get_json(silent=True) or {}
    topic = str(data.get("topic") or "").strip()
    if not topic:
        return jsonify({"error": "Topic name is required."}), 400

    unit = SyllabusUnit.query.filter(user_filter(SyllabusUnit, user), SyllabusUnit.id == unit_id).first()
    if unit is None:
        return jsonify({"error": "Syllabus unit not found."}), 404
    if unit.user_id is None:
        return jsonify({"error": "Shared syllabi are read-only."}), 403
    d = unit.to_dict()
    done = list(d["completed_topics"])
    if topic in done:
        done.remove(topic)
    else:
        done.append(topic)
    unit.completed_topics_json = json.dumps(done)
    db.session.commit()
    if unit.subject_id:
        _sync_subject_readiness_from_syllabus(unit.subject_id)
    return jsonify({"unit": unit.to_dict()})


@syllabus_bp.post("/units/<int:unit_id>/toggle-all")
def toggle_all_unit_topics(unit_id: int):
    """Tick or untick all topics in a syllabus unit at once."""
    user = get_current_user()
    data = request.get_json(silent=True) or {}
    mark_done = bool(data.get("completed", True))
    unit = SyllabusUnit.query.filter(user_filter(SyllabusUnit, user), SyllabusUnit.id == unit_id).first()
    if unit is None:
        return jsonify({"error": "Syllabus unit not found."}), 404
    if unit.user_id is None:
        return jsonify({"error": "Shared syllabi are read-only."}), 403
    d = unit.to_dict()
    unit.completed_topics_json = json.dumps(d["topics"] if mark_done else [])
    db.session.commit()
    if unit.subject_id:
        _sync_subject_readiness_from_syllabus(unit.subject_id)
    return jsonify({"unit": unit.to_dict()})


@syllabus_bp.delete("/<subject_code>")
def delete_subject_syllabus(subject_code: str):
    """Delete all syllabus units for a subject in the active semester."""
    user = get_current_user()
    if user is None:
        return jsonify({"error": "Sign in to delete your syllabus."}), 401
    sem_id, active_sem, _course = resolve_user_semester(user)
    code = subject_code.strip().upper()
    q = SyllabusUnit.query.filter_by(user_id=user.id, subject_code=code)
    if sem_id is not None:
        q = q.filter(SyllabusUnit.semester_id == sem_id)
    else:
        q = q.filter(SyllabusUnit.semester == active_sem)
    deleted = q.delete(synchronize_session=False)
    if not deleted:
        return jsonify({"error": "Syllabus not found."}), 404
    db.session.commit()
    return jsonify({"deleted": True})
