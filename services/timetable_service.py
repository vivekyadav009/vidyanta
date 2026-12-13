"""Deterministic priority-weighted Smart Study Timetable scheduler."""

from datetime import date, datetime, timedelta
from typing import Dict, List, Optional
from models import PYQ, Subject


def _compute_subject_priority(subject: Subject, today: date) -> Dict:
    """
    Compute deterministic priority score:
    - 45% exam countdown urgency
    - 35% syllabus gap (incomplete units & low readiness %)
    - 20% subject difficulty
    """
    if subject.exam_date:
        try:
            exam_dt = datetime.strptime(subject.exam_date, "%Y-%m-%d").date()
            days_left = (exam_dt - today).days
        except ValueError:
            days_left = 20
    else:
        days_left = 20

    if days_left <= 3:
        urgency = 1.0
    elif days_left <= 7:
        urgency = 0.85
    elif days_left <= 14:
        urgency = 0.65
    elif days_left <= 25:
        urgency = 0.45
    else:
        urgency = 0.25

    prep_gap = max(0.0, min(1.0, (100 - (subject.preparation_percent or 0)) / 100.0))
    total_units = max(1, subject.total_units or 5)
    completed_units = max(0, min(total_units, subject.completed_units or 0))
    unit_gap = (total_units - completed_units) / total_units
    syllabus_gap = 0.5 * prep_gap + 0.5 * unit_gap

    diff_val = max(1, min(5, subject.difficulty or 3))
    difficulty_weight = diff_val / 5.0

    score = round(0.45 * urgency + 0.35 * syllabus_gap + 0.20 * difficulty_weight, 4)

    return {
        "subject": subject,
        "days_left": days_left,
        "urgency": round(urgency, 3),
        "syllabus_gap": round(syllabus_gap, 3),
        "difficulty_weight": round(difficulty_weight, 3),
        "score": score,
    }


def _build_topic_queue(subject: Subject, guest_ws: Optional[Dict] = None) -> List[Dict]:
    """Build deterministic ordered study topics for a subject using incomplete units & PYQs."""
    total_units = max(1, subject.total_units or 5)
    completed_units = max(0, min(total_units, subject.completed_units or 0))

    if guest_ws is not None:
        from types import SimpleNamespace

        pyqs = sorted(
            [SimpleNamespace(**q) for q in guest_ws.get("pyqs", []) if q.get("subject_code") == subject.code],
            key=lambda q: (q.unit, -q.marks, q.id),
        )
    else:
        from sqlalchemy import or_

        pyq_query = PYQ.query.filter_by(subject_code=subject.code)
        if subject.semester_id is not None:
            pyq_query = pyq_query.filter(PYQ.semester_id == subject.semester_id)
        else:
            pyq_query = pyq_query.filter(PYQ.semester == subject.semester)
        if subject.user_id is None:
            pyq_query = pyq_query.filter(PYQ.user_id.is_(None))
        else:
            pyq_query = pyq_query.filter(or_(PYQ.user_id == subject.user_id, PYQ.user_id.is_(None)))
        pyqs = pyq_query.order_by(PYQ.unit.asc(), PYQ.marks.desc(), PYQ.id.asc()).all()
    topics_by_unit: Dict[int, List[str]] = {}
    for q in pyqs:
        topics_by_unit.setdefault(q.unit, [])
        if q.topic and q.topic not in topics_by_unit[q.unit]:
            topics_by_unit[q.unit].append(q.topic)

    queue: List[Dict] = []
    # Prioritize incomplete units first, then revision of completed units
    unit_order = list(range(completed_units + 1, total_units + 1)) + list(
        range(1, completed_units + 1)
    )
    for unit_num in unit_order:
        unit_topics = topics_by_unit.get(unit_num, [])
        if unit_topics:
            topic_str = f"Unit {unit_num}: {', '.join(unit_topics[:2])}"
        else:
            topic_str = f"Unit {unit_num}: Core Concepts & PYQ Drills"
        session_type = (
            "Concept & PYQ" if unit_num > completed_units else "PYQ Revision"
        )
        queue.append({"topic": topic_str, "session_type": session_type})

    if not queue:
        queue.append({"topic": f"{subject.name} Full Syllabus PYQs", "session_type": "PYQ Revision"})
    return queue


def _minutes_to_hhmm(total_minutes: int) -> str:
    hrs = (total_minutes // 60) % 24
    mins = total_minutes % 60
    return f"{hrs:02d}:{mins:02d}"


def _hhmm_to_minutes(hhmm: str) -> int:
    try:
        parts = hhmm.strip().split(":")
        return int(parts[0]) * 60 + int(parts[1])
    except (ValueError, IndexError):
        return 18 * 60


def generate_smart_timetable(
    subjects: List[Subject],
    horizon_days: int = 7,
    daily_hours: float = 4.0,
    start_time: str = "18:00",
    include_weekends: bool = True,
    start_date: Optional[date] = None,
    guest_ws: Optional[Dict] = None,
) -> Dict:
    """
    Deterministically schedule study sessions across `horizon_days`.

    Returns:
        {
            "sessions": [dict, ...],
            "priorities": [dict, ...],
            "study_days": int,
            "total_minutes": int
        }
    """
    if not subjects:
        return {
            "sessions": [],
            "priorities": [],
            "study_days": 0,
            "total_minutes": 0,
            "error": "No enrolled subjects available to schedule.",
        }

    base_date = start_date or date.today()
    horizon_days = max(1, min(30, int(horizon_days)))
    daily_minutes_budget = max(60, min(12 * 60, int(round(float(daily_hours) * 60))))
    slot_duration = 60 if daily_minutes_budget % 60 == 0 or daily_minutes_budget < 180 else 60
    slots_per_day = max(1, daily_minutes_budget // slot_duration)
    start_min = _hhmm_to_minutes(start_time)

    prioritized = sorted(
        [_compute_subject_priority(s, base_date) for s in subjects],
        key=lambda item: (-item["score"], item["days_left"], item["subject"].code),
    )

    # Build deterministic weighted rotation pattern (e.g., higher priority gets more slots)
    total_score = sum(p["score"] for p in prioritized) or 1.0
    study_dates: List[date] = []
    for offset in range(horizon_days):
        cand = base_date + timedelta(days=offset)
        if not include_weekends and cand.weekday() >= 5:
            continue
        study_dates.append(cand)

    if not study_dates:
        # If horizon fell purely on weekend and weekends disabled, fallback to horizon dates
        study_dates = [base_date + timedelta(days=offset) for offset in range(horizon_days)]

    total_slots = len(study_dates) * slots_per_day

    # Largest-remainder allocation for deterministic slot counts per subject
    raw_allocs = [(p["score"] / total_score) * total_slots for p in prioritized]
    slot_counts = [max(1, int(val)) for val in raw_allocs]
    # Trim or add slots deterministically to match total_slots
    while sum(slot_counts) > total_slots:
        # Remove from lowest priority subject that has > 1 slot
        for idx in range(len(slot_counts) - 1, -1, -1):
            if slot_counts[idx] > 1 and sum(slot_counts) > total_slots:
                slot_counts[idx] -= 1
        if all(c <= 1 for c in slot_counts):
            break
    while sum(slot_counts) < total_slots:
        for idx in range(len(slot_counts)):
            if sum(slot_counts) < total_slots:
                slot_counts[idx] += 1

    # Interleave slots deterministically (round-robin proportional spread across days)
    remaining = list(slot_counts)
    ordered_subject_indices: List[int] = []
    while sum(remaining) > 0 and len(ordered_subject_indices) < total_slots:
        for idx in range(len(prioritized)):
            if remaining[idx] > 0:
                ordered_subject_indices.append(idx)
                remaining[idx] -= 1
                if len(ordered_subject_indices) >= total_slots:
                    break

    topic_queues = [_build_topic_queue(p["subject"], guest_ws=guest_ws) for p in prioritized]
    topic_cursors = [0 for _ in prioritized]

    sessions: List[Dict] = []
    slot_cursor = 0
    for day_dt in study_dates:
        current_min = start_min
        for _ in range(slots_per_day):
            if slot_cursor >= len(ordered_subject_indices):
                break
            subj_idx = ordered_subject_indices[slot_cursor]
            slot_cursor += 1

            subj = prioritized[subj_idx]["subject"]
            queue = topic_queues[subj_idx]
            t_item = queue[topic_cursors[subj_idx] % len(queue)]
            topic_cursors[subj_idx] += 1

            # Avoid starting past midnight cleanly
            end_min = current_min + slot_duration
            sessions.append(
                {
                    "subject_code": subj.code,
                    "subject_name": subj.name,
                    "topic": t_item["topic"],
                    "date": day_dt.isoformat(),
                    "start_time": _minutes_to_hhmm(current_min),
                    "end_time": _minutes_to_hhmm(end_min),
                    "duration_minutes": slot_duration,
                    "session_type": t_item["session_type"],
                    "difficulty": subj.difficulty,
                    "completed": False,
                }
            )
            # 10-minute short break between consecutive 60-minute study blocks
            current_min = end_min + 10

    priority_summary = [
        {
            "subject_code": p["subject"].code,
            "subject_name": p["subject"].name,
            "priority_score": p["score"],
            "days_left": p["days_left"],
            "urgency": p["urgency"],
            "syllabus_gap": p["syllabus_gap"],
            "difficulty_weight": p["difficulty_weight"],
            "allocated_sessions": slot_counts[idx],
        }
        for idx, p in enumerate(prioritized)
    ]

    return {
        "sessions": sessions,
        "priorities": priority_summary,
        "study_days": len(study_dates),
        "total_minutes": sum(s["duration_minutes"] for s in sessions),
    }
