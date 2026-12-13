"""Random / Mock Exam Paper Generator routes (DB for users, temp store for guests)."""

import json
from types import SimpleNamespace
from flask import Blueprint, Response, jsonify, request
from models import GeneratedPaper, PYQ, Subject, db
from services.ai_service import get_ai_provider
from services.auth_helpers import (
    get_current_user,
    get_guest_id,
    is_guest_session,
    require_platform_access,
    resolve_user_semester,
    user_filter,
)
from services.guest_store import get_guest_workspace, next_id, now_iso
from services.paper_generator_service import format_paper_as_txt, generate_mock_paper
from services.pyq_analysis_service import _load_db_overrides, compute_pyq_repetition_map

paper_bp = Blueprint("paper", __name__, url_prefix="/api/papers")


def _guest_workspace_with_shared_pyqs(workspace, semester_id, semester):
    """Expose shared database PYQs to guest-only generation without persisting them in the guest store."""
    shared = PYQ.query.filter_by(user_id=None)
    if semester_id is not None:
        shared = shared.filter(PYQ.semester_id == semester_id)
    else:
        shared = shared.filter(False)
    return {
        **workspace,
        "pyqs": [
            *workspace["pyqs"],
            *[
                {**question.to_dict(), "id": -question.id, "paper_id": -question.paper_id}
                for question in shared.all()
            ],
        ],
    }


@paper_bp.before_request
def _check_access():
    return require_platform_access()


@paper_bp.post("/generate")
def generate_paper_endpoint():
    """Generate a mock question paper strictly from active semester's uploaded PYQs."""
    data = request.get_json(silent=True) or {}
    subject_code = str(data.get("subject_code") or "").strip().upper()
    subject_id = data.get("subject_id")
    if not subject_code and not subject_id:
        return jsonify({"error": "Please select a subject to generate a mock paper."}), 400

    units = data.get("units")
    pattern = str(data.get("pattern") or "aktu_70")
    section_counts = data.get("section_counts")
    section_marks = data.get("section_marks")
    prioritize_repeated = bool(data.get("prioritize_repeated", True))
    question_types = data.get("question_types")
    year = data.get("year")
    user = get_current_user()
    guest_ws = get_guest_workspace(get_guest_id()) if is_guest_session() else None
    sem_id, active_sem, _course = resolve_user_semester(user)
    if guest_ws is not None:
        guest_ws = _guest_workspace_with_shared_pyqs(guest_ws, sem_id, active_sem)

    result = generate_mock_paper(
        subject_code=subject_code,
        units=units,
        pattern=pattern,
        section_counts=section_counts,
        section_marks=section_marks,
        prioritize_repeated=prioritize_repeated,
        question_types=question_types,
        year=year,
        guest_ws=guest_ws,
        semester=active_sem,
        semester_id=None if guest_ws is not None else sem_id,
        subject_id=int(subject_id) if subject_id else None,
        user_id=user.id if user else None,
        include_shared=sem_id is not None,
    )
    if "error" in result:
        return jsonify(result), 400
    return jsonify(result)


@paper_bp.post("/save")
def save_generated_paper():
    """Save a generated mock paper to DB (registered users) or temporary Guest store."""
    data = request.get_json(silent=True) or {}
    title = str(data.get("title") or "").strip()
    subject_code = str(data.get("subject_code") or "").strip().upper()
    total_marks = int(data.get("total_marks") or 0)
    question_ids = data.get("question_ids") or []

    if not title or not subject_code or not question_ids:
        return jsonify({"error": "Title, subject_code, and question_ids are required."}), 400

    user = get_current_user()
    sem_id, active_sem, _course = resolve_user_semester(user)

    if is_guest_session():
        ws = get_guest_workspace(get_guest_id())
        rec = {
            "id": next_id(ws),
            "title": title[:200],
            "subject_code": subject_code,
            "semester": active_sem,
            "total_marks": total_marks,
            "question_ids_json": json.dumps([int(qid) for qid in question_ids]),
            "created_at": now_iso(),
        }
        ws["generated_papers"].append(rec)
        return jsonify({"saved_paper": rec, "message": "Saved temporarily in Guest session."}), 201

    subj = Subject.query.filter(
        user_filter(Subject, user),
        Subject.semester_id == sem_id if sem_id is not None else Subject.semester == active_sem,
        Subject.code == subject_code,
    ).first()
    record = GeneratedPaper(
        user_id=user.id if user else None,
        semester_id=sem_id,
        subject_id=subj.id if subj else None,
        title=title[:200],
        subject_code=subject_code,
        semester=int(data.get("semester") or active_sem),
        total_marks=total_marks,
        question_ids_json=json.dumps([int(qid) for qid in question_ids]),
    )
    db.session.add(record)
    db.session.commit()
    return jsonify({"saved_paper": record.to_dict(), "message": "Mock paper saved to history."}), 201


@paper_bp.get("/history")
def list_saved_papers():
    """List saved generated mock papers strictly for the active semester & user."""
    user = get_current_user()
    sem_id, active_sem, _course = resolve_user_semester(user)

    if is_guest_session():
        ws = get_guest_workspace(get_guest_id())
        out = []
        for r in reversed(ws["generated_papers"]):
            if r.get("semester", active_sem) != active_sem:
                continue
            q_ids = json.loads(r["question_ids_json"])
            out.append({**r, "question_ids": q_ids, "question_count": len(q_ids)})
        return jsonify({"history": out})

    q = GeneratedPaper.query.filter(user_filter(GeneratedPaper, user))
    if sem_id is not None:
        q = q.filter(GeneratedPaper.semester_id == sem_id)
    else:
        q = q.filter(GeneratedPaper.semester == active_sem)
    rows = q.order_by(GeneratedPaper.id.desc()).all()
    out = []
    for r in rows:
        d = r.to_dict()
        try:
            d["question_ids"] = json.loads(r.question_ids_json)
        except json.JSONDecodeError:
            d["question_ids"] = []
        d["question_count"] = len(d["question_ids"])
        out.append(d)
    return jsonify({"history": out})


@paper_bp.get("/history/<int:paper_id>")
def get_saved_paper_detail(paper_id: int):
    """Hydrate a saved mock paper from its stored PYQ IDs."""
    user = get_current_user()
    if is_guest_session():
        ws = get_guest_workspace(get_guest_id())
        record_dict = next((r for r in ws["generated_papers"] if r["id"] == paper_id), None)
        if record_dict is None:
            return jsonify({"error": "Saved paper not found."}), 404
        q_ids = json.loads(record_dict["question_ids_json"])
        sem_id, active_sem, _course = resolve_user_semester(user)
        ws = _guest_workspace_with_shared_pyqs(ws, sem_id, active_sem)
        pyq_map = {q["id"]: SimpleNamespace(**q) for q in ws["pyqs"] if q["id"] in q_ids}
        all_subject_pyqs = [
            SimpleNamespace(**q)
            for q in ws["pyqs"]
            if q["subject_code"] == record_dict["subject_code"]
            and q.get("semester") == record_dict.get("semester", q.get("semester"))
        ]
        record = SimpleNamespace(**record_dict)
        pyqs = [pyq_map[qid] for qid in q_ids if qid in pyq_map]
        overrides = {}
    else:
        record = GeneratedPaper.query.filter(
            user_filter(GeneratedPaper, user), GeneratedPaper.id == paper_id
        ).first()
        if record is None:
            return jsonify({"error": "Saved paper not found."}), 404
        try:
            q_ids = json.loads(record.question_ids_json)
        except json.JSONDecodeError:
            q_ids = []
        pyqs = PYQ.query.filter(PYQ.id.in_(q_ids)).all() if q_ids else []
        pyq_map = {q.id: q for q in pyqs}
        subj_q = PYQ.query.filter(user_filter(PYQ, user), PYQ.subject_code == record.subject_code)
        if record.semester_id is not None:
            subj_q = subj_q.filter(PYQ.semester_id == record.semester_id)
        else:
            subj_q = subj_q.filter(PYQ.semester == record.semester)
        all_subject_pyqs = subj_q.all()
        overrides = _load_db_overrides(user_id=user.id if user else None, semester_id=record.semester_id)

    rep_map = compute_pyq_repetition_map(all_subject_pyqs, overrides=overrides)
    sections_dict = {"A": [], "B": [], "C": []}
    for qid in q_ids:
        q = pyq_map.get(qid)
        if q is None:
            continue
        sec = q.section if q.section in sections_dict else ("A" if (q.marks or 7) <= 2 else "B")
        rep = rep_map.get(q.id, {"frequency": 1, "label": f"Asked in {q.year}", "is_repeated": False})
        u_txt = f" • Unit {q.unit}" if q.unit is not None else ""
        sections_dict[sec].append(
            {
                "number": f"{sec}{len(sections_dict[sec]) + 1}",
                "id": q.id,
                "subject_code": q.subject_code,
                "unit": q.unit,
                "marks": q.marks if q.marks is not None else (2 if sec == "A" else 7),
                "year": q.year,
                "section": sec,
                "topic": q.topic,
                "question_text": q.question_text,
                "citation": f"AKTU {q.subject_code} ({q.year}){u_txt} • {rep['label']}",
                "frequency": rep["frequency"],
                "is_repeated": rep["is_repeated"],
            }
        )

    section_titles = {"A": "SECTION A", "B": "SECTION B", "C": "SECTION C"}
    sections_out = []
    for sec in ("A", "B", "C"):
        items = sections_dict[sec]
        if not items:
            continue
        if sec == "A":
            sec_obj = {
                "section": "A",
                "title": section_titles["A"],
                "instruction": f"1. Attempt all questions in brief. (2 × {len(items):02d} = {2 * len(items):02d})",
                "section_total_marks": sum((item["marks"] or 2) for item in items),
                "questions": items,
            }
        elif sec == "B":
            att = min(3, len(items))
            sec_obj = {
                "section": "B",
                "title": section_titles["B"],
                "instruction": f"2. Attempt any {att} of the following: (07 × {att} = {7 * att:02d})",
                "section_total_marks": 7 * att,
                "questions": items,
            }
        else:
            groups = []
            for idx in range(0, len(items), 2):
                q_num = 3 + (idx // 2)
                parts = items[idx : idx + 2]
                groups.append(
                    {
                        "question_number": q_num,
                        "instruction": f"{q_num}. Attempt any one part of the following: (07 × 1 = 07)",
                        "parts": parts,
                    }
                )
            sec_obj = {
                "section": "C",
                "title": section_titles["C"],
                "instruction": f"Attempt any one part from each question (Q3–Q{2 + len(groups)}). (07 × {len(groups)} = {7 * len(groups):02d})",
                "section_total_marks": 7 * len(groups),
                "groups": groups,
                "questions": items,
            }
        sections_out.append(sec_obj)

    return jsonify(
        {
            "id": record.id,
            "title": record.title,
            "subject_code": record.subject_code,
            "subject_name": pyqs[0].subject_name if pyqs else record.subject_code,
            "semester": pyqs[0].semester if pyqs else getattr(record, "semester", ""),
            "time_allowed": "3 Hours",
            "total_marks": record.total_marks,
            "question_ids": q_ids,
            "sections": sections_out,
            "created_at": record.created_at if isinstance(record.created_at, str) else (record.created_at.isoformat() if record.created_at else None),
        }
    )


@paper_bp.delete("/history/<int:paper_id>")
def delete_saved_paper(paper_id: int):
    """Delete a saved mock paper record."""
    if is_guest_session():
        ws = get_guest_workspace(get_guest_id())
        before = len(ws["generated_papers"])
        ws["generated_papers"] = [r for r in ws["generated_papers"] if r["id"] != paper_id]
        if len(ws["generated_papers"]) == before:
            return jsonify({"error": "Saved paper not found."}), 404
        return jsonify({"deleted": True})

    user = get_current_user()
    record = GeneratedPaper.query.filter(
        user_filter(GeneratedPaper, user), GeneratedPaper.id == paper_id
    ).first()
    if record is None:
        return jsonify({"error": "Saved paper not found."}), 404
    db.session.delete(record)
    db.session.commit()
    return jsonify({"deleted": True})


@paper_bp.post("/export-txt")
def export_paper_txt():
    """Export a generated mock paper structure as downloadable .txt file."""
    data = request.get_json(silent=True) or {}
    include_citations = bool(data.get("include_citations", True))
    txt_content = format_paper_as_txt(data, include_citations=include_citations)
    subject_code = str(data.get("subject_code") or "Mock").replace(" ", "_")
    return Response(
        txt_content,
        mimetype="text/plain",
        headers={"Content-Disposition": f"attachment; filename={subject_code}_Mock_Paper.txt"},
    )


@paper_bp.post("/answer-key")
def generate_question_answer_key():
    """Generate an AI answer key for a specific PYQ."""
    data = request.get_json(silent=True) or {}
    question_text = str(data.get("question_text") or "").strip()
    subject_code = str(data.get("subject_code") or "").strip().upper() or None
    marks = int(data.get("marks") or 7)

    if len(question_text) < 4:
        return jsonify({"error": "Valid question text is required."}), 400

    mode = "2-Mark Answer" if marks <= 2 else "7-Mark Answer"
    guest_ws = get_guest_workspace(get_guest_id()) if is_guest_session() else None
    provider = get_ai_provider()
    result = provider.ask(question=question_text, mode=mode, subject_code=subject_code, guest_ws=guest_ws)
    return jsonify(result)
