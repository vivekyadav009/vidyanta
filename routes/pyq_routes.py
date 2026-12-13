"""PYQ Explorer, Bookmark, Progress, Export, Repetition Override, and .pdf/.txt Paper Upload routes."""

import csv
import hashlib
import io
import json
from types import SimpleNamespace
from flask import Blueprint, Response, jsonify, request
from sqlalchemy import or_
from models import (
    Bookmark,
    PYQ,
    PYQClusterOverride,
    PYQProgress,
    Semester,
    SourcePaper,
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
from services.guest_store import get_guest_workspace, next_id, now_iso
from services.migrations import get_or_resolve_semester
from services.pyq_analysis_service import (
    _load_db_overrides,
    compute_pyq_repetition_map,
    get_top_repeated_topics,
)
from services.txt_parser_service import (
    SAMPLE_PAPER_TEMPLATE,
    extract_paper_metadata,
    extract_text_from_pdf_bytes,
    infer_question_type,
    infer_topic,
    normalize_concept_key,
    parse_question_paper_text,
)

pyq_bp = Blueprint("pyq", __name__, url_prefix="/api/pyqs")

ALLOWED_EXTENSIONS = (".pdf", ".txt")


@pyq_bp.before_request
def _check_access():
    if request.endpoint == "pyq.download_sample_template":
        return None
    return require_platform_access()


def _active_scope_query(model, user, semester_id, semester):
    query = model.query.filter(user_filter(model, user))
    if semester_id is not None:
        return query.filter(model.semester_id == semester_id)
    if user is None:
        return query.filter(False)
    return query.filter(model.user_id == user.id, model.semester == semester)


def _load_scoped_pyqs_and_facets():
    """Load PYQs, papers, bookmarks, progress, and repetition map scoped strictly to current user & active semester."""
    user = get_current_user()
    sem_id, active_sem, _course = resolve_user_semester(user)

    if is_guest_session():
        ws = get_guest_workspace(get_guest_id())
        all_pyqs = [SimpleNamespace(**q) for q in ws["pyqs"] if q.get("semester") == active_sem]
        all_papers = [p for p in ws["source_papers"] if p.get("semester") == active_sem]
        shared_pyqs = PYQ.query.filter_by(user_id=None)
        shared_papers = SourcePaper.query.filter_by(user_id=None)
        if sem_id is not None:
            shared_pyqs = shared_pyqs.filter(PYQ.semester_id == sem_id)
            shared_papers = shared_papers.filter(SourcePaper.semester_id == sem_id)
        else:
            shared_pyqs = shared_pyqs.filter(False)
            shared_papers = shared_papers.filter(False)
        all_pyqs.extend(
            SimpleNamespace(**{**q.to_dict(), "id": -q.id, "paper_id": -q.paper_id})
            for q in shared_pyqs.all()
        )
        all_papers.extend(
            {**paper.to_dict(), "id": -paper.id, "question_count": paper.pyqs.count()}
            for paper in shared_papers.all()
        )
        overrides = {}
        for ov in ws.get("cluster_overrides", []):
            a, b = min(ov["pyq_id_a"], ov["pyq_id_b"]), max(ov["pyq_id_a"], ov["pyq_id_b"])
            overrides[(a, b)] = ov["action"]
        rep_map = compute_pyq_repetition_map(all_pyqs, overrides=overrides) if all_pyqs else {}
        bookmarks = ws["bookmarks"]
        progresses = ws["pyq_progress"]
        return user, sem_id, active_sem, all_pyqs, all_papers, rep_map, bookmarks, progresses

    base_pyq_q = _active_scope_query(PYQ, user, sem_id, active_sem)
    base_paper_q = _active_scope_query(SourcePaper, user, sem_id, active_sem)

    all_pyqs = base_pyq_q.all()
    all_papers = base_paper_q.all()
    overrides = _load_db_overrides(user_id=user.id if user else None, semester_id=sem_id)
    rep_map = compute_pyq_repetition_map(all_pyqs, overrides=overrides)

    sem_pyq_ids = {q.id for q in all_pyqs}
    bm_q = Bookmark.query.filter(user_filter(Bookmark, user))
    prog_q = PYQProgress.query.filter(user_filter(PYQProgress, user))
    if sem_pyq_ids:
        bm_q = bm_q.filter(Bookmark.pyq_id.in_(sem_pyq_ids))
        prog_q = prog_q.filter(PYQProgress.pyq_id.in_(sem_pyq_ids))
    else:
        bm_q = bm_q.filter(False)
        prog_q = prog_q.filter(False)

    bookmarks = {b.pyq_id: {"notes": b.notes} for b in bm_q.all()}
    progresses = {p.pyq_id: {"status": p.status} for p in prog_q.all()}
    return user, sem_id, active_sem, all_pyqs, all_papers, rep_map, bookmarks, progresses


def _filter_pyq_list(all_pyqs, rep_map, bookmarks, progresses):
    subject_code = (request.args.get("subject_code") or "").strip().upper()
    subject_id = request.args.get("subject_id", type=int)
    paper_id = request.args.get("paper_id", type=int)
    year = request.args.get("year", type=int)
    unit = request.args.get("unit", type=int)
    marks = request.args.get("marks", type=int)
    question_type = (request.args.get("question_type") or "").strip()
    search = (request.args.get("search") or "").strip()
    repeated_only = request.args.get("repeated_only", "false").lower() == "true"
    bookmarked_only = request.args.get("bookmarked_only", "false").lower() == "true"

    rows = []
    for q in all_pyqs:
        if subject_id and getattr(q, "subject_id", None) != subject_id:
            continue
        elif subject_code and q.subject_code != subject_code:
            continue
        if paper_id and q.paper_id != paper_id:
            continue
        if year and q.year != year:
            continue
        if unit and q.unit != unit:
            continue
        if marks and q.marks != marks:
            continue
        if question_type and (q.question_type or "").lower() != question_type.lower():
            continue
        if search:
            s_low = search.lower()
            if not any(
                s_low in str(getattr(q, f, "") or "").lower()
                for f in ("question_text", "topic", "subject_name", "subject_code")
            ):
                continue

        rep = rep_map.get(
            q.id,
            {
                "frequency": 1,
                "occurrence_count": 1,
                "years": [q.year] if q.year else [],
                "is_repeated": False,
                "label": f"Asked in {q.year}" if q.year else "Uploaded",
            },
        )
        bm = bookmarks.get(q.id)
        prog = progresses.get(q.id)
        if repeated_only and not rep["is_repeated"]:
            continue
        if bookmarked_only and bm is None:
            continue

        d = q.to_dict() if hasattr(q, "to_dict") else dict(vars(q))
        d["repetition"] = rep
        d["bookmarked"] = bm is not None
        d["bookmark_notes"] = bm["notes"] if bm else ""
        d["practice_status"] = prog["status"] if prog else None
        rows.append(d)

    rows.sort(
        key=lambda x: (
            x.get("subject_code") or "",
            -(x.get("year") or 0),
            x.get("section") or "Z",
            x.get("unit") if x.get("unit") is not None else 99,
            x["id"],
        )
    )
    return rows


@pyq_bp.get("")
def list_pyqs():
    """List PYQs strictly scoped to active semester & user, with facets and subject summary."""
    _user, sem_id, active_sem, all_pyqs, all_papers, rep_map, bookmarks, progresses = _load_scoped_pyqs_and_facets()
    items = _filter_pyq_list(all_pyqs, rep_map, bookmarks, progresses)

    subj_stats = {}
    for q in all_pyqs:
        key = getattr(q, "subject_id", None) or q.subject_code
        entry = subj_stats.setdefault(
            key,
            {
                "subject_id": getattr(q, "subject_id", None),
                "code": q.subject_code,
                "name": q.subject_name,
                "semester": q.semester,
                "semester_id": getattr(q, "semester_id", None),
                "question_count": 0,
                "years": set(),
                "units": set(),
                "marks_counts": {},
                "paper_ids": set(),
            },
        )
        entry["question_count"] += 1
        if q.year:
            entry["years"].add(q.year)
        if q.unit is not None:
            entry["units"].add(q.unit)
        if q.marks is not None:
            entry["marks_counts"][str(q.marks)] = entry["marks_counts"].get(str(q.marks), 0) + 1
        entry["paper_ids"].add(q.paper_id)

    subject_cards = [
        {
            "subject_id": v["subject_id"],
            "code": v["code"],
            "name": v["name"],
            "semester": v["semester"],
            "semester_id": v["semester_id"],
            "question_count": v["question_count"],
            "paper_count": len(v["paper_ids"]),
            "years": sorted(v["years"], reverse=True),
            "units": sorted(v["units"]),
            "marks_distribution": v["marks_counts"],
        }
        for v in sorted(subj_stats.values(), key=lambda x: x["code"])
    ]

    available_subjects = sorted({(q.subject_code, q.subject_name) for q in all_pyqs})
    available_years = sorted({q.year for q in all_pyqs if q.year}, reverse=True)
    available_units = sorted({q.unit for q in all_pyqs if q.unit is not None})
    available_marks = sorted({q.marks for q in all_pyqs if q.marks is not None})

    return jsonify(
        {
            "active_semester": active_sem,
            "active_semester_id": sem_id,
            "pyqs": items,
            "total": len(items),
            "subject_cards": subject_cards,
            "facets": {
                "subjects": [{"code": c, "name": n} for c, n in available_subjects],
                "years": available_years,
                "units": available_units,
                "marks": available_marks,
            },
            "summary": {
                "total_in_db": len(all_pyqs),
                "papers_count": len(all_papers),
                "practiced_count": len(progresses),
                "bookmarked_count": len(bookmarks),
                "repeated_count": sum(1 for q in all_pyqs if rep_map.get(q.id, {}).get("is_repeated")),
            },
        }
    )


@pyq_bp.get("/export")
def export_filtered_pyqs():
    """Download filtered PYQ list for the active semester as TXT, CSV, or JSON."""
    _user, _sem_id, active_sem, all_pyqs, _all_papers, rep_map, bookmarks, progresses = _load_scoped_pyqs_and_facets()
    items = _filter_pyq_list(all_pyqs, rep_map, bookmarks, progresses)
    fmt = (request.args.get("format") or "txt").strip().lower()
    subj = (request.args.get("subject_code") or f"Sem{active_sem}").strip().upper()

    if fmt == "json":
        return Response(
            json.dumps({"semester": active_sem, "count": len(items), "questions": items}, indent=2),
            mimetype="application/json",
            headers={"Content-Disposition": f"attachment; filename={subj}_PYQs.json"},
        )
    if fmt == "csv":
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(["Subject Code", "Subject Name", "Semester", "Year", "Unit", "Marks", "Type", "Topic", "Repetition", "Question"])
        for q in items:
            writer.writerow([
                q["subject_code"],
                q["subject_name"],
                q["semester"],
                q.get("year") or "",
                q.get("unit") if q.get("unit") is not None else "",
                q.get("marks") if q.get("marks") is not None else "",
                q.get("question_type") or "",
                q.get("topic") or "",
                q.get("repetition", {}).get("label", ""),
                q["question_text"],
            ])
        return Response(
            buf.getvalue(),
            mimetype="text/csv",
            headers={"Content-Disposition": f"attachment; filename={subj}_PYQs.csv"},
        )

    lines = [
        f"Previous Year Questions — Semester {active_sem} ({subj})",
        f"Total Questions: {len(items)}",
        "=" * 64,
        "",
    ]
    for idx, q in enumerate(items, start=1):
        meta_parts = [f"{q['subject_code']} ({q.get('year') or 'N/A'})"]
        if q.get("unit") is not None:
            meta_parts.append(f"Unit {q['unit']}")
        if q.get("marks") is not None:
            meta_parts.append(f"{q['marks']}M")
        meta_parts.append(q.get("question_type") or "Theory")
        if q.get("repetition", {}).get("is_repeated"):
            meta_parts.append(q["repetition"]["label"])
        lines.append(f"{idx}. [{' | '.join(meta_parts)}]")
        lines.append(f"   {q['question_text']}")
        lines.append("")

    return Response(
        "\n".join(lines),
        mimetype="text/plain",
        headers={"Content-Disposition": f"attachment; filename={subj}_PYQs.txt"},
    )


@pyq_bp.get("/repeated")
def list_repeated_topics():
    """Return top repeated PYQ clusters strictly scoped to active semester & user."""
    subject_code = (request.args.get("subject_code") or "").strip().upper() or None
    subject_id = request.args.get("subject_id", type=int)
    limit = request.args.get("limit", default=20, type=int)
    repeated_only = request.args.get("repeated_only", "false").lower() == "true"

    user = get_current_user()
    guest_ws = get_guest_workspace(get_guest_id()) if is_guest_session() else None
    sem_id, active_sem, _course = resolve_user_semester(user)
    if guest_ws is not None:
        shared_q = PYQ.query.filter_by(user_id=None)
        if sem_id is not None:
            shared_q = shared_q.filter(PYQ.semester_id == sem_id)
        else:
            shared_q = shared_q.filter(False)
        guest_ws = {
            **guest_ws,
            "pyqs": [
                *guest_ws["pyqs"],
                *[
                    {**q.to_dict(), "id": -q.id, "paper_id": -q.paper_id}
                    for q in shared_q.all()
                ],
            ],
        }

    return jsonify(
        {
            "active_semester": active_sem,
            "active_semester_id": sem_id,
            "repeated_topics": get_top_repeated_topics(
                subject_code=subject_code,
                subject_id=subject_id,
                limit=limit,
                repeated_only=repeated_only,
                guest_ws=guest_ws,
                semester=active_sem,
                semester_id=None if guest_ws is not None else sem_id,
                user_id=user.id if user else None,
            ),
        }
    )


@pyq_bp.post("/repeated/override")
def override_repeated_cluster():
    """Manually link or unlink two PYQs in repeated-question clustering."""
    data = request.get_json(silent=True) or {}
    action = str(data.get("action") or "").strip().lower()
    if action not in ("link", "unlink", "reset"):
        return jsonify({"error": "Action must be 'link', 'unlink', or 'reset'."}), 400
    try:
        id_a = int(data.get("pyq_id_a"))
        id_b = int(data.get("pyq_id_b"))
    except (TypeError, ValueError):
        return jsonify({"error": "Valid pyq_id_a and pyq_id_b integers are required."}), 400
    if id_a == id_b:
        return jsonify({"error": "Cannot link/unlink a question with itself."}), 400
    lo, hi = min(id_a, id_b), max(id_a, id_b)

    if is_guest_session():
        ws = get_guest_workspace(get_guest_id())
        ws["cluster_overrides"] = [
            ov for ov in ws.get("cluster_overrides", [])
            if not (min(ov["pyq_id_a"], ov["pyq_id_b"]) == lo and max(ov["pyq_id_a"], ov["pyq_id_b"]) == hi)
        ]
        if action != "reset":
            ws["cluster_overrides"].append({"pyq_id_a": lo, "pyq_id_b": hi, "action": action})
        return jsonify({"updated": True, "action": action})

    user = get_current_user()
    qa = db.session.get(PYQ, lo)
    qb = db.session.get(PYQ, hi)
    if qa is None or qb is None:
        return jsonify({"error": "PYQ not found."}), 404
    if qa.semester_id != qb.semester_id or qa.subject_id != qb.subject_id:
        return jsonify({"error": "Can only cluster questions belonging to the same semester and subject."}), 400

    existing = PYQClusterOverride.query.filter_by(
        user_id=user.id if user else None, pyq_id_a=lo, pyq_id_b=hi
    ).first()
    if action == "reset":
        if existing:
            db.session.delete(existing)
    elif existing:
        existing.action = action
    else:
        db.session.add(
            PYQClusterOverride(
                user_id=user.id if user else None,
                semester_id=qa.semester_id,
                subject_id=qa.subject_id,
                pyq_id_a=lo,
                pyq_id_b=hi,
                action=action,
            )
        )
    db.session.commit()
    return jsonify({"updated": True, "action": action})


@pyq_bp.get("/papers")
def list_source_papers():
    """List uploaded source question papers for the active semester (without exposing internal paper codes)."""
    user = get_current_user()
    sem_id, active_sem, _course = resolve_user_semester(user)

    if is_guest_session():
        ws = get_guest_workspace(get_guest_id())
        out = []
        for sp in ws["source_papers"]:
            if sp.get("semester") != active_sem:
                continue
            q_count = sum(1 for q in ws["pyqs"] if q["paper_id"] == sp["id"])
            clean_sp = {k: v for k, v in sp.items() if k != "paper_code"}
            out.append({**clean_sp, "question_count": q_count})
        shared_q = SourcePaper.query.filter_by(user_id=None)
        if sem_id is not None:
            shared_q = shared_q.filter(SourcePaper.semester_id == sem_id)
        else:
            shared_q = shared_q.filter(False)
        out.extend(
            {
                **paper.to_dict(),
                "id": -paper.id,
                "question_count": paper.pyqs.count(),
            }
            for paper in shared_q.order_by(SourcePaper.subject_code.asc(), SourcePaper.year.desc()).all()
        )
        return jsonify({"papers": out})

    q = _active_scope_query(SourcePaper, user, sem_id, active_sem)
    papers = q.order_by(SourcePaper.subject_code.asc(), SourcePaper.year.desc(), SourcePaper.id.desc()).all()

    out = []
    for sp in papers:
        d = sp.to_dict()
        d["question_count"] = sp.pyqs.count()
        out.append(d)
    return jsonify({"papers": out})


@pyq_bp.get("/papers/<int(signed=True):paper_id>/questions")
def get_paper_questions(paper_id: int):
    """Fetch all questions belonging to a specific uploaded source paper."""
    if is_guest_session():
        ws = get_guest_workspace(get_guest_id())
        sp = next((p for p in ws["source_papers"] if p["id"] == paper_id), None)
        if sp is not None:
            qs = [q for q in ws["pyqs"] if q["paper_id"] == paper_id]
            clean_sp = {k: v for k, v in sp.items() if k != "paper_code"}
            return jsonify({"paper": clean_sp, "questions": qs})
        if paper_id < 0:
            sem_id, active_sem, _course = resolve_user_semester()
            shared_query = SourcePaper.query.filter_by(id=-paper_id, user_id=None)
            if sem_id is not None:
                shared_query = shared_query.filter(SourcePaper.semester_id == sem_id)
            else:
                shared_query = shared_query.filter(False)
            shared_paper = shared_query.first()
            if shared_paper is not None:
                questions = [
                    {**q.to_dict(), "id": -q.id, "paper_id": -q.paper_id}
                    for q in shared_paper.pyqs.order_by(PYQ.id.asc()).all()
                ]
                return jsonify(
                    {
                        "paper": {**shared_paper.to_dict(), "id": -shared_paper.id},
                        "questions": questions,
                    }
                )
        return jsonify({"error": "Source paper not found."}), 404

    user = get_current_user()
    sem_id, active_sem, _course = resolve_user_semester(user)
    sp = _active_scope_query(SourcePaper, user, sem_id, active_sem).filter(SourcePaper.id == paper_id).first()
    if sp is None:
        return jsonify({"error": "Source paper not found."}), 404
    qs = PYQ.query.filter_by(paper_id=sp.id).order_by(PYQ.id.asc()).all()
    return jsonify({"paper": sp.to_dict(), "questions": [q.to_dict() for q in qs]})


@pyq_bp.put("/papers/<int(signed=True):paper_id>")
def update_source_paper(paper_id: int):
    """Update uploaded paper details (subject name, year, semester, course)."""
    data = request.get_json(silent=True) or {}
    if is_guest_session():
        ws = get_guest_workspace(get_guest_id())
        sp = next((p for p in ws["source_papers"] if p["id"] == paper_id), None)
        if sp is None:
            return jsonify({"error": "Source paper not found."}), 404
        if "subject_name" in data and str(data["subject_name"]).strip():
            sp["subject_name"] = str(data["subject_name"]).strip()[:160]
        if "year" in data:
            sp["year"] = int(data["year"])
        if "semester" in data:
            sp["semester"] = int(data["semester"])
        for q in ws["pyqs"]:
            if q["paper_id"] == paper_id:
                q["subject_name"] = sp["subject_name"]
                q["year"] = sp["year"]
                q["semester"] = sp["semester"]
        return jsonify({"paper": {k: v for k, v in sp.items() if k != "paper_code"}, "message": "Paper updated."})

    user = get_current_user()
    sem_id, active_sem, _course = resolve_user_semester(user)
    sp = _active_scope_query(SourcePaper, user, sem_id, active_sem).filter(SourcePaper.id == paper_id).first()
    if sp is None:
        return jsonify({"error": "Source paper not found."}), 404
    if sp.user_id is None:
        return jsonify({"error": "Shared papers can be viewed but not edited."}), 403

    if "subject_name" in data and str(data["subject_name"]).strip():
        sp.subject_name = str(data["subject_name"]).strip()[:160]
    if "course" in data and str(data["course"]).strip():
        sp.course = str(data["course"]).strip()[:120]
    if "year" in data:
        try:
            yr = int(data["year"])
            if not (2000 <= yr <= 2035):
                return jsonify({"error": "Academic Year must be between 2000 and 2035."}), 400
            sp.year = yr
        except (TypeError, ValueError):
            return jsonify({"error": "Academic Year must be a valid integer."}), 400

    if "semester_id" in data or "semester" in data:
        sem_obj = get_or_resolve_semester(
            int(data.get("semester") or sp.semester),
            sp.course,
            data.get("semester_id"),
        )
        if sem_obj is None:
            return jsonify({"error": "Selected semester was not found."}), 404
        if sem_obj.status == "disabled":
            return jsonify({"error": f"{sem_obj.name} is disabled by administrator."}), 403
        sp.semester_id = sem_obj.id
        sp.semester = sem_obj.semester_number
        sp.semester_uncertain = False

        # Ensure a subject exists under target semester without colliding across semesters
        target_subj = Subject.query.filter_by(
            user_id=user.id if user else None,
            semester_id=sem_obj.id,
            code=sp.subject_code,
        ).first()
        if target_subj is None:
            target_subj = Subject(
                user_id=user.id if user else None,
                semester_id=sem_obj.id,
                course=sp.course,
                code=sp.subject_code,
                name=sp.subject_name,
                semester=sem_obj.semester_number,
            )
            db.session.add(target_subj)
            db.session.flush()
        sp.subject_id = target_subj.id

    PYQ.query.filter_by(paper_id=sp.id).update(
        {
            "semester_id": sp.semester_id,
            "semester": sp.semester,
            "subject_id": sp.subject_id,
            "subject_name": sp.subject_name,
            "year": sp.year,
        }
    )
    db.session.commit()
    return jsonify({"paper": sp.to_dict(), "message": f"Updated {sp.subject_name} ({sp.year})."})


@pyq_bp.post("/papers/<int(signed=True):paper_id>/reprocess")
def reprocess_source_paper(paper_id: int):
    """Re-parse a saved paper's raw text into editable preview questions without overwriting yet."""
    if is_guest_session():
        ws = get_guest_workspace(get_guest_id())
        sp = next((p for p in ws["source_papers"] if p["id"] == paper_id), None)
        if sp is None:
            return jsonify({"error": "Source paper not found."}), 404
        raw_text = sp.get("raw_text") or "\n".join(q["question_text"] for q in ws["pyqs"] if q["paper_id"] == paper_id)
        parsed = parse_question_paper_text(raw_text)
        clean_sp = {k: v for k, v in sp.items() if k != "paper_code"}
        return jsonify({"paper": clean_sp, "raw_text": raw_text, "parsed_questions": parsed, "count": len(parsed)})

    user = get_current_user()
    sem_id, active_sem, _course = resolve_user_semester(user)
    sp = _active_scope_query(SourcePaper, user, sem_id, active_sem).filter(SourcePaper.id == paper_id).first()
    if sp is None:
        return jsonify({"error": "Source paper not found."}), 404
    parsed = parse_question_paper_text(sp.raw_text)
    return jsonify({"paper": sp.to_dict(), "raw_text": sp.raw_text, "parsed_questions": parsed, "count": len(parsed)})


@pyq_bp.delete("/papers/<int(signed=True):paper_id>")
def delete_source_paper(paper_id: int):
    """Delete an uploaded source paper and all its extracted PYQs."""
    if is_guest_session():
        ws = get_guest_workspace(get_guest_id())
        before = len(ws["source_papers"])
        ws["source_papers"] = [p for p in ws["source_papers"] if p["id"] != paper_id]
        if len(ws["source_papers"]) == before:
            return jsonify({"error": "Source paper not found."}), 404
        ws["pyqs"] = [q for q in ws["pyqs"] if q["paper_id"] != paper_id]
        return jsonify({"deleted": True})

    user = get_current_user()
    sp = SourcePaper.query.filter(user_filter(SourcePaper, user), SourcePaper.id == paper_id).first()
    if sp is None:
        return jsonify({"error": "Source paper not found."}), 404
    if sp.user_id is None:
        return jsonify({"error": "Shared papers can be viewed but not deleted."}), 403
    db.session.delete(sp)
    db.session.commit()
    return jsonify({"deleted": True})


@pyq_bp.put("/<int(signed=True):pyq_id>")
def update_pyq_question(pyq_id: int):
    """Edit an individual saved PYQ question (text, unit, marks, section, question type)."""
    data = request.get_json(silent=True) or {}
    if is_guest_session():
        ws = get_guest_workspace(get_guest_id())
        q = next((x for x in ws["pyqs"] if x["id"] == pyq_id), None)
        if pyq_id < 0:
            return jsonify({"error": "Shared questions can be viewed but not edited."}), 403
        if q is None:
            return jsonify({"error": "Question not found."}), 404
        if "question_text" in data and str(data["question_text"]).strip():
            q["question_text"] = str(data["question_text"]).strip()
            q["concept_key"] = normalize_concept_key(q["question_text"])
        if "unit" in data:
            q["unit"] = int(data["unit"]) if data["unit"] not in (None, "", "none") else None
        if "marks" in data:
            q["marks"] = int(data["marks"]) if data["marks"] not in (None, "", "none") else None
        if "section" in data:
            q["section"] = str(data["section"] or "").strip().upper()[:1] or None
        if "question_type" in data and str(data["question_type"]).strip():
            q["question_type"] = str(data["question_type"]).strip()[:40]
        return jsonify({"pyq": q})

    user = get_current_user()
    sem_id, active_sem, _course = resolve_user_semester(user)
    q = _active_scope_query(PYQ, user, sem_id, active_sem).filter(PYQ.id == pyq_id).first()
    if q is None:
        return jsonify({"error": "Question not found."}), 404
    if q.user_id is None:
        return jsonify({"error": "Shared questions can be viewed but not edited."}), 403
    if "question_text" in data and str(data["question_text"]).strip():
        q.question_text = str(data["question_text"]).strip()
        q.concept_key = normalize_concept_key(q.question_text)
        if not data.get("topic"):
            q.topic = infer_topic(q.question_text)
    if "unit" in data:
        u_val = data["unit"]
        q.unit = max(1, min(5, int(u_val))) if u_val not in (None, "", "none") else None
    if "marks" in data:
        m_val = data["marks"]
        q.marks = max(1, min(30, int(m_val))) if m_val not in (None, "", "none") else None
    if "section" in data:
        s_val = str(data["section"] or "").strip().upper()[:1]
        q.section = s_val if s_val in ("A", "B", "C") else None
    if "question_type" in data and str(data["question_type"]).strip():
        q.question_type = str(data["question_type"]).strip()[:40]
    if "topic" in data and str(data["topic"]).strip():
        q.topic = str(data["topic"]).strip()[:120]

    db.session.commit()
    return jsonify({"pyq": q.to_dict()})


@pyq_bp.delete("/<int(signed=True):pyq_id>")
def delete_pyq_question(pyq_id: int):
    """Delete an individual saved PYQ question."""
    if is_guest_session():
        ws = get_guest_workspace(get_guest_id())
        if pyq_id < 0:
            return jsonify({"error": "Shared questions can be viewed but not deleted."}), 403
        before = len(ws["pyqs"])
        ws["pyqs"] = [q for q in ws["pyqs"] if q["id"] != pyq_id]
        if len(ws["pyqs"]) == before:
            return jsonify({"error": "Question not found."}), 404
        return jsonify({"deleted": True})

    user = get_current_user()
    sem_id, active_sem, _course = resolve_user_semester(user)
    q = _active_scope_query(PYQ, user, sem_id, active_sem).filter(PYQ.id == pyq_id).first()
    if q is None:
        return jsonify({"error": "Question not found."}), 404
    if q.user_id is None:
        return jsonify({"error": "Shared questions can be viewed but not deleted."}), 403
    db.session.delete(q)
    db.session.commit()
    return jsonify({"deleted": True})


@pyq_bp.get("/sample-template")
def download_sample_template():
    """Download sample .txt question paper format template."""
    return Response(
        SAMPLE_PAPER_TEMPLATE,
        mimetype="text/plain",
        headers={"Content-Disposition": "attachment; filename=Sample_Paper_Template.txt"},
    )


@pyq_bp.post("/parse-preview")
def parse_preview():
    """Parse an uploaded .pdf / .txt file without saving yet. Validates file type and size."""
    raw_text = ""
    filename = "pasted_paper.txt"

    if "file" in request.files and request.files["file"].filename:
        uploaded = request.files["file"]
        filename = (uploaded.filename or "").strip()
        if not filename.lower().endswith(ALLOWED_EXTENSIONS):
            return jsonify({"error": "Unsupported file type. Only .pdf and .txt files are allowed."}), 400
        raw_bytes = uploaded.read()
        if len(raw_bytes) == 0:
            return jsonify({"error": "Uploaded file is empty."}), 400
        if len(raw_bytes) > 4 * 1024 * 1024:
            return jsonify({"error": "Uploaded file exceeds the 4 MB limit."}), 400

        is_pdf = filename.lower().endswith(".pdf") or raw_bytes[:4] == b"%PDF"
        if is_pdf:
            try:
                raw_text = extract_text_from_pdf_bytes(raw_bytes)
            except Exception as exc:
                return jsonify({"error": f"Could not read PDF file: {exc}"}), 400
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
        return jsonify({"error": "Please upload a valid .pdf or .txt file with readable text."}), 400

    detected_meta = extract_paper_metadata(raw_text)
    parsed = parse_question_paper_text(raw_text)
    if not parsed:
        return jsonify(
            {
                "error": "No questions could be parsed from this file. Check that it contains selectable text (not a flat image-only scan)."
            }
        ), 400

    return jsonify(
        {
            "filename": filename,
            "raw_text": raw_text,
            "detected_meta": detected_meta,
            "parsed_questions": parsed,
            "count": len(parsed),
        }
    )


@pyq_bp.post("/import")
def import_parsed_paper():
    """Validate metadata, check duplicates, and save reviewed paper & questions under strict semester & subject."""
    data = request.get_json(silent=True) or {}
    subject_code = str(data.get("subject_code") or "").strip().upper()[:32]
    subject_name = str(data.get("subject_name") or "").strip()[:160]
    university = str(data.get("university") or "AKTU").strip()[:80] or "AKTU"
    course = str(data.get("course") or "B.Tech CSE").strip()[:120] or "B.Tech CSE"
    source_filename = str(data.get("source_filename") or "uploaded_paper.pdf").strip()[:255]
    raw_text = str(data.get("raw_text") or "").strip()
    questions = data.get("questions") or []
    replace_paper_id = data.get("replace_paper_id")

    if not subject_code or not subject_name:
        return jsonify({"error": "Subject Code and Subject Name are required."}), 400
    if not isinstance(questions, list) or len(questions) == 0:
        return jsonify({"error": "At least one parsed question is required to save."}), 400

    try:
        year = int(data.get("year") or 0)
    except (TypeError, ValueError):
        return jsonify({"error": "Academic Year must be a valid integer."}), 400
    if not (2000 <= year <= 2035):
        return jsonify({"error": "Academic Year must be between 2000 and 2035."}), 400

    semester_id_arg = data.get("semester_id")
    sem_num_arg = data.get("semester")
    if sem_num_arg is None and not semester_id_arg:
        return jsonify({"error": "Please select a valid Semester."}), 400

    try:
        semester = int(sem_num_arg) if sem_num_arg is not None else 0
    except (TypeError, ValueError):
        return jsonify({"error": "Semester must be a valid integer."}), 400

    if not raw_text:
        raw_text = "\n".join(str(q.get("question_text", "")) for q in questions)
    content_hash = hashlib.sha256(raw_text.encode("utf-8", errors="ignore")).hexdigest()

    if is_guest_session():
        ws = get_guest_workspace(get_guest_id())
        if not (1 <= semester <= 12):
            return jsonify({"error": "Semester must be between 1 and 12."}), 400
        # Duplicate check in guest store
        for existing_sp in ws["source_papers"]:
            if (
                existing_sp.get("semester") == semester
                and existing_sp.get("subject_code") == subject_code
                and existing_sp.get("year") == year
                and existing_sp.get("content_hash") == content_hash
            ):
                return jsonify({"error": f"Duplicate paper upload: {subject_code} ({year}) for Semester {semester} is already uploaded."}), 409

        if not any(s["code"] == subject_code and s["semester"] == semester for s in ws["subjects"]):
            ws["subjects"].append(
                {
                    "id": next_id(ws),
                    "code": subject_code,
                    "name": subject_name,
                    "course": course,
                    "semester": semester,
                    "exam_date": None,
                    "difficulty": 3,
                    "preparation_percent": 0,
                    "completed_units": 0,
                    "total_units": 5,
                }
            )
        paper_dict = {
            "id": next_id(ws),
            "university": university,
            "course": course,
            "semester": semester,
            "subject_code": subject_code,
            "subject_name": subject_name,
            "year": year,
            "source_filename": source_filename,
            "content_hash": content_hash,
            "raw_text": raw_text,
            "created_at": now_iso(),
        }
        ws["source_papers"].append(paper_dict)
        added = 0
        for item in questions:
            q_text = str(item.get("question_text") or "").strip()
            if len(q_text) < 4:
                continue
            raw_unit = item.get("unit")
            unit = max(1, min(5, int(raw_unit))) if raw_unit not in (None, "", "none") else None
            raw_marks = item.get("marks")
            marks = int(raw_marks) if raw_marks not in (None, "", "none") else None
            raw_sec = str(item.get("section") or "").strip().upper()[:1]
            section = raw_sec if raw_sec in ("A", "B", "C") else None
            ws["pyqs"].append(
                {
                    "id": next_id(ws),
                    "paper_id": paper_dict["id"],
                    "subject_code": subject_code,
                    "subject_name": subject_name,
                    "semester": semester,
                    "year": year,
                    "unit": unit,
                    "marks": marks,
                    "section": section,
                    "question_type": str(item.get("question_type") or infer_question_type(q_text, marks or 7)).strip(),
                    "topic": str(item.get("topic") or infer_topic(q_text)).strip()[:120],
                    "concept_key": str(item.get("concept_key") or normalize_concept_key(q_text)).strip()[:120],
                    "question_text": q_text,
                    "created_at": now_iso(),
                }
            )
            added += 1
        if not added:
            return jsonify({"error": "No valid questions remained after validation."}), 400
        return jsonify(
            {
                "paper": {k: v for k, v in paper_dict.items() if k != "paper_code"},
                "imported_count": added,
                "message": f"Imported {added} questions for {subject_code} ({subject_name}) in Semester {semester}.",
            }
        ), 201

    user = get_current_user()
    sem_obj = get_or_resolve_semester(semester or 3, course, semester_id_arg)
    if sem_obj is None:
        return jsonify({"error": "Selected semester does not exist in Semester Management."}), 400
    if sem_obj.status != "active":
        return jsonify({"error": f"Uploads are blocked because {sem_obj.name} is currently {sem_obj.status}."}), 403
    semester = sem_obj.semester_number

    # Strictly scope Subject lookup to (user_id, semester_id, code) — never match across semesters!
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
            semester=semester,
            difficulty=3,
            preparation_percent=0,
            completed_units=0,
            total_units=5,
        )
        db.session.add(subj)
        db.session.flush()

    if replace_paper_id:
        old_sp = SourcePaper.query.filter(
            user_filter(SourcePaper, user), SourcePaper.id == int(replace_paper_id)
        ).first()
        if old_sp is None:
            db.session.rollback()
            return jsonify({"error": "Source paper not found."}), 404
        if old_sp.user_id is None:
            db.session.rollback()
            return jsonify({"error": "Shared papers can be viewed but not replaced."}), 403
        db.session.delete(old_sp)
        db.session.flush()
    else:
        dup = SourcePaper.query.filter_by(
            user_id=user.id if user else None,
            semester_id=sem_obj.id,
            subject_id=subj.id,
            year=year,
            content_hash=content_hash,
        ).first()
        if dup is not None:
            return jsonify(
                {
                    "error": f"Duplicate upload detected: {subject_name} ({year}) is already saved in {sem_obj.name}."
                }
            ), 409

    paper = SourcePaper(
        user_id=user.id if user else None,
        semester_id=sem_obj.id,
        subject_id=subj.id,
        paper_code="",
        university=university,
        course=course,
        semester=semester,
        subject_code=subject_code,
        subject_name=subject_name,
        year=year,
        source_filename=source_filename,
        content_hash=content_hash,
        semester_uncertain=False,
        raw_text=raw_text,
    )
    db.session.add(paper)
    db.session.flush()

    syl_units_by_num = {
        su.unit_number: su.to_dict()
        for su in SyllabusUnit.query.filter_by(
            user_id=user.id if user else None,
            semester_id=sem_obj.id,
            subject_code=subject_code,
        ).all()
    }

    def _align_chapter_topic(unit_num, q_text: str, default_topic: str) -> str:
        if unit_num is None:
            return default_topic
        su = syl_units_by_num.get(unit_num)
        if not su:
            return default_topic
        q_low = q_text.lower()
        for ch in su.get("chapters") or []:
            ch_name = str(ch.get("chapter") or "").strip()
            ch_topics = ch.get("topics") or []
            if ch_name and ch_name.lower() in q_low:
                return ch_name[:120]
            for t in ch_topics:
                words = [w for w in str(t).lower().split() if len(w) >= 4]
                if words and any(w in q_low for w in words):
                    return (ch_name or su.get("unit_title") or default_topic)[:120]
        return default_topic

    created_pyqs = []
    for item in questions:
        q_text = str(item.get("question_text") or "").strip()
        if len(q_text) < 4:
            continue
        raw_unit = item.get("unit")
        unit = max(1, min(5, int(raw_unit))) if raw_unit not in (None, "", "none") else None
        raw_marks = item.get("marks")
        marks = int(raw_marks) if raw_marks not in (None, "", "none") else None
        raw_sec = str(item.get("section") or "").strip().upper()[:1]
        section = raw_sec if raw_sec in ("A", "B", "C") else None

        q_type = str(item.get("question_type") or infer_question_type(q_text, marks if marks is not None else 7)).strip()
        raw_topic = str(item.get("topic") or infer_topic(q_text)).strip()[:120]
        topic = _align_chapter_topic(unit, q_text, raw_topic)
        concept_key = str(item.get("concept_key") or normalize_concept_key(q_text)).strip()[:120]

        pyq = PYQ(
            user_id=user.id if user else None,
            paper_id=paper.id,
            semester_id=sem_obj.id,
            subject_id=subj.id,
            subject_code=subject_code,
            subject_name=subject_name,
            semester=semester,
            year=year,
            unit=unit,
            marks=marks,
            section=section,
            question_type=q_type,
            topic=topic,
            concept_key=concept_key,
            question_text=q_text,
        )
        db.session.add(pyq)
        created_pyqs.append(pyq)

    if not created_pyqs:
        db.session.rollback()
        return jsonify({"error": "No valid questions remained after validation."}), 400

    db.session.commit()
    return jsonify(
        {
            "paper": paper.to_dict(),
            "imported_count": len(created_pyqs),
            "message": f"Imported {len(created_pyqs)} questions for {subject_name} in {sem_obj.name}.",
        }
    ), 201


@pyq_bp.post("/<int(signed=True):pyq_id>/bookmark")
def toggle_or_update_bookmark(pyq_id: int):
    """Add, update note, or remove a PYQ bookmark for the current user."""
    if is_guest_session():
        ws = get_guest_workspace(get_guest_id())
        found = any(q["id"] == pyq_id for q in ws["pyqs"])
        if pyq_id < 0:
            sem_id, _sem, _course = resolve_user_semester()
            shared_query = PYQ.query.filter_by(id=-pyq_id, user_id=None)
            shared_query = (
                shared_query.filter(PYQ.semester_id == sem_id)
                if sem_id is not None
                else shared_query.filter(False)
            )
            found = shared_query.first() is not None
        if not found:
            return jsonify({"error": "PYQ not found."}), 404
        data = request.get_json(silent=True) or {}
        action = data.get("action")
        existing = ws["bookmarks"].get(pyq_id)
        if action == "remove" or (action is None and existing is not None and "notes" not in data):
            ws["bookmarks"].pop(pyq_id, None)
            return jsonify({"bookmarked": False, "notes": ""})
        notes = str(data.get("notes") or "").strip()
        ws["bookmarks"][pyq_id] = {"notes": notes, "created_at": now_iso()}
        return jsonify({"bookmarked": True, "notes": notes})

    user = get_current_user()
    sem_id, active_sem, _course = resolve_user_semester(user)
    pyq = _active_scope_query(PYQ, user, sem_id, active_sem).filter(PYQ.id == pyq_id).first()
    if pyq is None:
        return jsonify({"error": "PYQ not found."}), 404

    data = request.get_json(silent=True) or {}
    action = data.get("action")
    existing = Bookmark.query.filter_by(user_id=user.id if user else None, pyq_id=pyq_id).first()

    if action == "remove" or (action is None and existing is not None and "notes" not in data):
        if existing:
            db.session.delete(existing)
            db.session.commit()
        return jsonify({"bookmarked": False, "notes": ""})

    notes = str(data.get("notes") or "").strip()
    if existing:
        existing.notes = notes
    else:
        existing = Bookmark(user_id=user.id if user else None, pyq_id=pyq_id, notes=notes)
        db.session.add(existing)

    db.session.commit()
    return jsonify({"bookmarked": True, "notes": existing.notes})


@pyq_bp.post("/<int(signed=True):pyq_id>/progress")
def set_pyq_progress(pyq_id: int):
    """Set or clear practice status (Practiced, Revised, Confident) for the current user."""
    if is_guest_session():
        ws = get_guest_workspace(get_guest_id())
        found = any(q["id"] == pyq_id for q in ws["pyqs"])
        if pyq_id < 0:
            sem_id, _sem, _course = resolve_user_semester()
            shared_query = PYQ.query.filter_by(id=-pyq_id, user_id=None)
            shared_query = (
                shared_query.filter(PYQ.semester_id == sem_id)
                if sem_id is not None
                else shared_query.filter(False)
            )
            found = shared_query.first() is not None
        if not found:
            return jsonify({"error": "PYQ not found."}), 404
        data = request.get_json(silent=True) or {}
        status = str(data.get("status") or "").strip()
        if not status or status.lower() == "none":
            ws["pyq_progress"].pop(pyq_id, None)
            return jsonify({"status": None})
        allowed = {"Practiced", "Revised", "Confident"}
        if status not in allowed:
            return jsonify({"error": f"Status must be one of {sorted(allowed)}."}), 400
        ws["pyq_progress"][pyq_id] = {"status": status, "updated_at": now_iso()}
        return jsonify({"status": status})

    user = get_current_user()
    sem_id, active_sem, _course = resolve_user_semester(user)
    pyq = _active_scope_query(PYQ, user, sem_id, active_sem).filter(PYQ.id == pyq_id).first()
    if pyq is None:
        return jsonify({"error": "PYQ not found."}), 404

    data = request.get_json(silent=True) or {}
    status = str(data.get("status") or "").strip()
    existing = PYQProgress.query.filter_by(user_id=user.id if user else None, pyq_id=pyq_id).first()

    if not status or status.lower() == "none":
        if existing:
            db.session.delete(existing)
            db.session.commit()
        return jsonify({"status": None})

    allowed = {"Practiced", "Revised", "Confident"}
    if status not in allowed:
        return jsonify({"error": f"Status must be one of {sorted(allowed)}."}), 400

    if existing:
        existing.status = status
    else:
        existing = PYQProgress(user_id=user.id if user else None, pyq_id=pyq_id, status=status)
        db.session.add(existing)

    db.session.commit()
    return jsonify({"status": existing.status})
