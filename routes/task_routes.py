"""Academic To-Do List CRUD routes (DB for registered users, temp store for guests)."""

from datetime import date, datetime
from flask import Blueprint, jsonify, request
from models import Task, db
from services.auth_helpers import (
    get_current_user,
    get_guest_id,
    is_guest_session,
    require_platform_access,
    resolve_user_semester,
    user_filter,
)
from services.guest_store import get_guest_workspace, next_id, now_iso

task_bp = Blueprint("tasks", __name__, url_prefix="/api/tasks")


@task_bp.before_request
def _check_access():
    return require_platform_access()


@task_bp.get("")
def list_tasks():
    """List current user's tasks with optional status, priority, and subject filters."""
    status = (request.args.get("status") or "").strip().lower()
    priority = (request.args.get("priority") or "").strip().lower()
    subject_code = (request.args.get("subject_code") or "").strip().upper()

    if is_guest_session():
        ws = get_guest_workspace(get_guest_id())
        all_tasks = ws["tasks"]
        filtered = [
            t
            for t in all_tasks
            if (status not in ("pending", "completed") or t["status"] == status)
            and (priority not in ("low", "medium", "high") or t["priority"] == priority)
            and (not subject_code or t.get("subject_code") == subject_code)
        ]
        return jsonify(
            {
                "tasks": list(reversed(filtered)),
                "counts": {
                    "total": len(all_tasks),
                    "pending": sum(1 for t in all_tasks if t["status"] == "pending"),
                    "completed": sum(1 for t in all_tasks if t["status"] == "completed"),
                },
            }
        )

    user = get_current_user()
    base_q = Task.query.filter(user_filter(Task, user))
    query = base_q
    if status in ("pending", "completed"):
        query = query.filter_by(status=status)
    if priority in ("low", "medium", "high"):
        query = query.filter_by(priority=priority)
    if subject_code:
        query = query.filter_by(subject_code=subject_code)

    tasks = query.order_by(Task.status.desc(), Task.due_date.asc(), Task.id.desc()).all()
    all_tasks = base_q.all()
    return jsonify(
        {
            "tasks": [t.to_dict() for t in tasks],
            "counts": {
                "total": len(all_tasks),
                "pending": sum(1 for t in all_tasks if t.status == "pending"),
                "completed": sum(1 for t in all_tasks if t.status == "completed"),
            },
        }
    )


@task_bp.post("")
def create_task():
    """Create a new academic task scoped to the current user."""
    data = request.get_json(silent=True) or {}
    title = str(data.get("title") or "").strip()
    if not title:
        return jsonify({"error": "Task title is required."}), 400

    priority = str(data.get("priority") or "medium").strip().lower()
    if priority not in ("low", "medium", "high"):
        priority = "medium"

    status = str(data.get("status") or "pending").strip().lower()
    if status not in ("pending", "completed"):
        status = "pending"

    est = data.get("estimated_minutes", 45)
    try:
        estimated_minutes = max(5, min(600, int(est)))
    except (TypeError, ValueError):
        estimated_minutes = 45

    due_date = str(data.get("due_date") or "").strip() or None
    if due_date:
        try:
            parsed_due = datetime.strptime(due_date, "%Y-%m-%d").date()
        except ValueError:
            return jsonify({"error": "Due date must use YYYY-MM-DD format."}), 400
        if parsed_due < date.today():
            return jsonify({"error": "Cannot schedule a task for a past date before today."}), 400

    if is_guest_session():
        ws = get_guest_workspace(get_guest_id())
        rec = {
            "id": next_id(ws),
            "title": title[:200],
            "description": str(data.get("description") or "").strip(),
            "subject_code": str(data.get("subject_code") or "").strip().upper() or None,
            "priority": priority,
            "status": status,
            "due_date": due_date,
            "estimated_minutes": estimated_minutes,
            "created_at": now_iso(),
        }
        ws["tasks"].append(rec)
        return jsonify({"task": rec}), 201

    user = get_current_user()
    sem_id, _sem_num, _course = resolve_user_semester(user)
    task = Task(
        user_id=user.id if user else None,
        semester_id=sem_id,
        title=title[:200],
        description=str(data.get("description") or "").strip(),
        subject_code=str(data.get("subject_code") or "").strip().upper() or None,
        priority=priority,
        status=status,
        due_date=due_date,
        estimated_minutes=estimated_minutes,
    )
    db.session.add(task)
    db.session.commit()
    return jsonify({"task": task.to_dict()}), 201


@task_bp.put("/<int:task_id>")
def update_task(task_id: int):
    """Update task fields or toggle completion status."""
    data = request.get_json(silent=True) or {}
    if is_guest_session():
        ws = get_guest_workspace(get_guest_id())
        task = next((t for t in ws["tasks"] if t["id"] == task_id), None)
        if task is None:
            return jsonify({"error": "Task not found."}), 404
        if "title" in data and str(data["title"]).strip():
            task["title"] = str(data["title"]).strip()[:200]
        if "description" in data:
            task["description"] = str(data["description"] or "").strip()
        if "subject_code" in data:
            task["subject_code"] = str(data["subject_code"] or "").strip().upper() or None
        if "priority" in data and str(data["priority"]).lower() in ("low", "medium", "high"):
            task["priority"] = str(data["priority"]).lower()
        if "status" in data and str(data["status"]).lower() in ("pending", "completed"):
            task["status"] = str(data["status"]).lower()
        if "due_date" in data:
            task["due_date"] = str(data["due_date"] or "").strip() or None
        if "estimated_minutes" in data:
            try:
                task["estimated_minutes"] = max(5, min(600, int(data["estimated_minutes"])))
            except (TypeError, ValueError):
                pass
        return jsonify({"task": task})

    user = get_current_user()
    task = Task.query.filter(user_filter(Task, user), Task.id == task_id).first()
    if task is None:
        return jsonify({"error": "Task not found."}), 404

    if "title" in data and str(data["title"]).strip():
        task.title = str(data["title"]).strip()[:200]
    if "description" in data:
        task.description = str(data["description"] or "").strip()
    if "subject_code" in data:
        task.subject_code = str(data["subject_code"] or "").strip().upper() or None
    if "priority" in data and str(data["priority"]).lower() in ("low", "medium", "high"):
        task.priority = str(data["priority"]).lower()
    if "status" in data and str(data["status"]).lower() in ("pending", "completed"):
        task.status = str(data["status"]).lower()
    if "due_date" in data:
        task.due_date = str(data["due_date"] or "").strip() or None
    if "estimated_minutes" in data:
        try:
            task.estimated_minutes = max(5, min(600, int(data["estimated_minutes"])))
        except (TypeError, ValueError):
            pass

    db.session.commit()
    return jsonify({"task": task.to_dict()})


@task_bp.delete("/<int:task_id>")
def delete_task(task_id: int):
    """Delete an academic task."""
    if is_guest_session():
        ws = get_guest_workspace(get_guest_id())
        before = len(ws["tasks"])
        ws["tasks"] = [t for t in ws["tasks"] if t["id"] != task_id]
        if len(ws["tasks"]) == before:
            return jsonify({"error": "Task not found."}), 404
        return jsonify({"deleted": True})

    user = get_current_user()
    task = Task.query.filter(user_filter(Task, user), Task.id == task_id).first()
    if task is None:
        return jsonify({"error": "Task not found."}), 404
    db.session.delete(task)
    db.session.commit()
    return jsonify({"deleted": True})
