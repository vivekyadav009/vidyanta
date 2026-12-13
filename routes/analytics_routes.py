"""Progress Analytics & Dashboard KPI aggregation routes."""

from datetime import date, timedelta
from types import SimpleNamespace
from flask import Blueprint, jsonify
from models import Bookmark, GeneratedPaper, PYQ, PYQProgress, Subject, Task, TimetableSession
from services.auth_helpers import (
    get_current_user,
    get_guest_id,
    is_guest_session,
    require_platform_access,
    resolve_user_semester,
    user_filter,
)
from services.guest_store import get_guest_workspace
from services.pyq_analysis_service import (
    _load_db_overrides,
    compute_pyq_repetition_map,
    get_top_repeated_topics,
)

analytics_bp = Blueprint("analytics", __name__, url_prefix="/api/analytics")


@analytics_bp.before_request
def _check_access():
    return require_platform_access()


@analytics_bp.get("/overview")
def analytics_overview():
    """Return computed KPIs, subject readiness, study hours, PYQ progress, and weekly activity scoped to user & semester."""
    today = date.today()
    today_str = today.isoformat()
    user = get_current_user()
    sem_id, active_sem, _course = resolve_user_semester(user)

    if is_guest_session():
        ws = get_guest_workspace(get_guest_id())
        subjects = [
            SimpleNamespace(**s)
            for s in sorted(
                [x for x in ws["subjects"] if x.get("semester") == active_sem],
                key=lambda x: (x.get("exam_date") or "9999-12-31", x["code"]),
            )
        ]
        all_pyqs = [SimpleNamespace(**q) for q in ws["pyqs"] if q.get("semester") == active_sem]
        sem_pyq_ids = {q.id for q in all_pyqs}
        bookmarks_count = sum(1 for pid in ws["bookmarks"] if pid in sem_pyq_ids)
        progresses = [
            SimpleNamespace(pyq_id=pid, status=val["status"])
            for pid, val in ws["pyq_progress"].items()
            if pid in sem_pyq_ids
        ]
        tasks = [SimpleNamespace(**t) for t in ws["tasks"]]
        sessions = [SimpleNamespace(**s) for s in ws["timetable_sessions"]]
        generated_count = sum(
            1 for gp in ws["generated_papers"] if gp.get("semester", active_sem) == active_sem
        )
        guest_ws = ws
        overrides = {}
    else:
        subj_q = Subject.query.filter(user_filter(Subject, user))
        pyq_q = PYQ.query.filter(user_filter(PYQ, user))
        gen_q = GeneratedPaper.query.filter(user_filter(GeneratedPaper, user))
        if sem_id is not None:
            subj_q = subj_q.filter(Subject.semester_id == sem_id)
            pyq_q = pyq_q.filter(PYQ.semester_id == sem_id)
            gen_q = gen_q.filter(GeneratedPaper.semester_id == sem_id)
        else:
            if user is None:
                subj_q = subj_q.filter(False)
                pyq_q = pyq_q.filter(False)
                gen_q = gen_q.filter(False)
            else:
                subj_q = subj_q.filter(Subject.user_id == user.id, Subject.semester == active_sem)
                pyq_q = pyq_q.filter(PYQ.user_id == user.id, PYQ.semester == active_sem)
                gen_q = gen_q.filter(GeneratedPaper.user_id == user.id, GeneratedPaper.semester == active_sem)

        subjects = subj_q.order_by(Subject.exam_date.asc(), Subject.code.asc()).all()
        all_pyqs = pyq_q.all()
        sem_pyq_ids = {q.id for q in all_pyqs}
        bookmarks_count = (
            Bookmark.query.filter(user_filter(Bookmark, user), Bookmark.pyq_id.in_(sem_pyq_ids)).count()
            if sem_pyq_ids
            else 0
        )
        progresses = (
            PYQProgress.query.filter(user_filter(PYQProgress, user), PYQProgress.pyq_id.in_(sem_pyq_ids)).all()
            if sem_pyq_ids
            else []
        )
        tasks = Task.query.filter(user_filter(Task, user)).all()
        sessions = TimetableSession.query.filter(user_filter(TimetableSession, user)).all()
        generated_count = gen_q.count()
        guest_ws = None
        overrides = _load_db_overrides(user_id=user.id if user else None, semester_id=sem_id)

    rep_map = compute_pyq_repetition_map(all_pyqs, overrides=overrides) if all_pyqs else {}
    repeated_pyq_count = sum(1 for q in all_pyqs if rep_map.get(q.id, {}).get("is_repeated"))

    progress_by_status = {"Practiced": 0, "Revised": 0, "Confident": 0}
    progress_by_subject = {}
    pyq_subject_lookup = {q.id: getattr(q, "subject_id", None) or q.subject_code for q in all_pyqs}
    for p in progresses:
        if p.status in progress_by_status:
            progress_by_status[p.status] += 1
        s_key = pyq_subject_lookup.get(p.pyq_id)
        if s_key:
            progress_by_subject[s_key] = progress_by_subject.get(s_key, 0) + 1

    pending_tasks = [t for t in tasks if t.status == "pending"]
    completed_tasks = [t for t in tasks if t.status == "completed"]
    today_sessions = [s for s in sessions if s.date == today_str]
    today_completed = sum(1 for s in today_sessions if s.completed)

    week_days = [(today - timedelta(days=offset)) for offset in range(6, -1, -1)]
    weekly_study = []
    for day_dt in week_days:
        d_str = day_dt.isoformat()
        day_sess = [s for s in sessions if s.date == d_str]
        logged_mins = sum(s.duration_minutes for s in day_sess if s.completed)
        planned_mins = sum(s.duration_minutes for s in day_sess)
        weekly_study.append(
            {
                "date": d_str,
                "label": day_dt.strftime("%a"),
                "logged_hours": round(logged_mins / 60.0, 2),
                "planned_hours": round(planned_mins / 60.0, 2),
            }
        )

    total_logged_hours = round(sum(s.duration_minutes for s in sessions if s.completed) / 60.0, 1)
    total_planned_hours = round(sum(s.duration_minutes for s in sessions) / 60.0, 1)

    subject_readiness = []
    for s in subjects:
        s_key = getattr(s, "id", None) or s.code
        subj_pyqs = [
            q for q in all_pyqs if (getattr(q, "subject_id", None) or q.subject_code) == s_key or q.subject_code == s.code
        ]
        practiced = progress_by_subject.get(s_key, 0)
        subject_readiness.append(
            {
                "id": getattr(s, "id", None),
                "code": s.code,
                "name": s.name,
                "semester": s.semester,
                "preparation_percent": s.preparation_percent,
                "completed_units": s.completed_units,
                "total_units": s.total_units,
                "exam_date": s.exam_date,
                "difficulty": s.difficulty,
                "pyq_total": len(subj_pyqs),
                "pyq_practiced": practiced,
            }
        )

    return jsonify(
        {
            "today": today_str,
            "active_semester": active_sem,
            "active_semester_id": sem_id,
            "kpis": {
                "total_pyqs": len(all_pyqs),
                "practiced_pyqs": len(progresses),
                "bookmarked_pyqs": bookmarks_count,
                "repeated_pyqs": repeated_pyq_count,
                "enrolled_subjects": len(subjects),
                "tasks_total": len(tasks),
                "tasks_pending": len(pending_tasks),
                "tasks_completed": len(completed_tasks),
                "today_sessions_total": len(today_sessions),
                "today_sessions_completed": today_completed,
                "total_sessions": len(sessions),
                "generated_papers_count": generated_count,
                "total_logged_hours": total_logged_hours,
                "total_planned_hours": total_planned_hours,
            },
            "subject_readiness": subject_readiness,
            "pyq_progress_breakdown": progress_by_status,
            "weekly_study": weekly_study,
            "top_repeated": get_top_repeated_topics(
                limit=5,
                guest_ws=guest_ws,
                semester=active_sem,
                semester_id=None if guest_ws is not None else sem_id,
                user_id=user.id if user else None,
            ),
        }
    )
