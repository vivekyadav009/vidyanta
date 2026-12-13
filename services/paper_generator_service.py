"""Random / Mock Exam Paper Generator backed strictly by SQLite PYQs."""

import random
from typing import Dict, List, Optional
from models import PYQ, Subject
from services.pyq_analysis_service import compute_pyq_repetition_map


def _select_questions_for_bucket(
    candidates: List[PYQ],
    count: int,
    rep_map: Dict[int, Dict],
    prioritize_repeated: bool,
    used_ids: set,
    used_clusters: set,
) -> List[PYQ]:
    """Select up to `count` unique-concept questions from candidates."""
    if count <= 0 or not candidates:
        return []

    available = [
        q
        for q in candidates
        if q.id not in used_ids
        and rep_map.get(q.id, {}).get("cluster_id", q.concept_key) not in used_clusters
    ]

    if prioritize_repeated:
        grouped: Dict[int, List[PYQ]] = {}
        for q in available:
            freq = rep_map.get(q.id, {}).get("frequency", 1)
            grouped.setdefault(freq, []).append(q)
        ordered: List[PYQ] = []
        for freq in sorted(grouped.keys(), reverse=True):
            tier = grouped[freq]
            random.shuffle(tier)
            ordered.extend(tier)
        available = ordered
    else:
        random.shuffle(available)

    chosen: List[PYQ] = []
    for q in available:
        cid = rep_map.get(q.id, {}).get("cluster_id", q.concept_key)
        if q.id in used_ids or cid in used_clusters:
            continue
        chosen.append(q)
        used_ids.add(q.id)
        used_clusters.add(cid)
        if len(chosen) >= count:
            break

    return chosen


def _select_questions_co_balanced(
    candidates: List[PYQ],
    count: int,
    target_cos: List[int],
    rep_map: Dict[int, Dict],
    prioritize_repeated: bool,
    used_ids: set,
    used_clusters: set,
) -> List[PYQ]:
    """Select `count` questions covering every CO/Unit first, then distributing evenly."""
    if count <= 0 or not candidates:
        return []
    cos = target_cos or [1, 2, 3, 4, 5]
    chosen: List[PYQ] = []

    # Pass 1: pick 1 question per CO so all Units/COs are represented
    for co in cos:
        if len(chosen) >= count:
            break
        co_pool = [q for q in candidates if q.unit == co]
        picked = _select_questions_for_bucket(
            co_pool, 1, rep_map, prioritize_repeated, used_ids, used_clusters
        )
        chosen.extend(picked)

    # Pass 2: cycle remaining slots round-robin across COs to stay CO-balanced
    if len(chosen) < count:
        progress = True
        while len(chosen) < count and progress:
            progress = False
            for co in cos:
                if len(chosen) >= count:
                    break
                co_pool = [q for q in candidates if q.unit == co]
                picked = _select_questions_for_bucket(
                    co_pool, 1, rep_map, prioritize_repeated, used_ids, used_clusters
                )
                if picked:
                    chosen.extend(picked)
                    progress = True

    # Pass 3: fill any leftover slots from general candidates
    if len(chosen) < count:
        extra = _select_questions_for_bucket(
            candidates, count - len(chosen), rep_map, prioritize_repeated, used_ids, used_clusters
        )
        chosen.extend(extra)

    return chosen


def _pick_for_co_slot(
    co: int,
    needed: int,
    preferred_candidates: List[PYQ],
    fallback_candidates: List[PYQ],
    any_unit_fallback: List[PYQ],
    rep_map: Dict[int, Dict],
    prioritize_repeated: bool,
    used_ids: set,
    used_clusters: set,
    warnings: List[str],
    slot_label: str,
) -> List[PYQ]:
    """Pick `needed` questions strictly for a specific CO/Unit slot, with explicit fallback."""
    chosen = _select_questions_for_bucket(
        [q for q in preferred_candidates if q.unit == co],
        needed,
        rep_map,
        prioritize_repeated,
        used_ids,
        used_clusters,
    )
    if len(chosen) < needed:
        extra_same_co = _select_questions_for_bucket(
            [q for q in fallback_candidates if q.unit == co],
            needed - len(chosen),
            rep_map,
            prioritize_repeated,
            used_ids,
            used_clusters,
        )
        chosen.extend(extra_same_co)
    if len(chosen) < needed:
        warnings.append(
            f"{slot_label}: only {len(chosen)}/{needed} CO{co} (Unit {co}) questions available in pool."
        )
        extra_other = _select_questions_for_bucket(
            any_unit_fallback,
            needed - len(chosen),
            rep_map,
            prioritize_repeated,
            used_ids,
            used_clusters,
        )
        chosen.extend(extra_other)
    return chosen


def _format_question_item(q: PYQ, number_label: str, assigned_marks: int, rep_map: Dict[int, Dict]) -> Dict:
    rep = rep_map.get(
        q.id,
        {"frequency": 1, "years": [q.year], "label": f"Asked in {q.year}", "is_repeated": False},
    )
    unit_val = getattr(q, "unit", None)
    co_label = f"CO{unit_val}" if unit_val is not None else None
    cit_unit = f"CO{unit_val} (Unit {unit_val}) • " if unit_val is not None else ""
    return {
        "number": number_label,
        "id": q.id,
        "subject_code": q.subject_code,
        "unit": unit_val,
        "co": co_label,
        "marks": assigned_marks,
        "original_marks": getattr(q, "marks", None),
        "year": q.year,
        "section": q.section,
        "topic": q.topic,
        "question_type": q.question_type,
        "question_text": q.question_text,
        "citation": f"AKTU {q.subject_code} ({q.year}) • {cit_unit}{rep['label']}",
        "frequency": rep["frequency"],
        "is_repeated": rep["is_repeated"],
    }


def generate_mock_paper(
    subject_code: str,
    units: Optional[List[int]] = None,
    pattern: str = "aktu_70",
    section_counts: Optional[Dict[str, int]] = None,
    section_marks: Optional[Dict[str, int]] = None,
    prioritize_repeated: bool = True,
    question_types: Optional[List[str]] = None,
    year: Optional[int] = None,
    guest_ws: Optional[Dict] = None,
    semester: Optional[int] = None,
    semester_id: Optional[int] = None,
    subject_id: Optional[int] = None,
    user_id: Optional[int] = None,
    include_shared: bool = True,
) -> Dict:
    """
    Generate a balanced mock exam paper strictly from uploaded PYQs scoped to semester & user.
    """
    subject_code = (subject_code or "").strip().upper()
    clean_units = {int(u) for u in (units or []) if str(u).isdigit()}
    clean_types = {t.strip().lower() for t in (question_types or []) if t and t.strip()}

    if guest_ws is not None:
        from types import SimpleNamespace

        all_subject_pyqs = [
            SimpleNamespace(**q)
            for q in guest_ws.get("pyqs", [])
            if q.get("subject_code") == subject_code
            and (semester is None or q.get("semester") == int(semester))
        ]
        pool = [
            q
            for q in all_subject_pyqs
            if (not clean_units or q.unit in clean_units)
            and (not year or q.year == int(year))
            and (not clean_types or q.question_type.lower() in clean_types)
        ]
    else:
        from sqlalchemy import or_

        query = PYQ.query
        if user_id is not None and include_shared:
            query = query.filter(or_(PYQ.user_id == user_id, PYQ.user_id.is_(None)))
        elif user_id is not None:
            query = query.filter(PYQ.user_id == user_id)
        else:
            query = query.filter(False)
        if subject_id is not None:
            query = query.filter(PYQ.subject_id == int(subject_id))
        else:
            query = query.filter(PYQ.subject_code == subject_code)
        if semester_id is not None:
            query = query.filter(PYQ.semester_id == int(semester_id))
        elif semester is not None:
            query = query.filter(PYQ.semester == int(semester))

        all_subject_pyqs = query.all()

        filtered_query = query
        if clean_units:
            filtered_query = filtered_query.filter(PYQ.unit.in_(clean_units))
        if year:
            filtered_query = filtered_query.filter(PYQ.year == int(year))
        pool = filtered_query.all()
        if clean_types:
            pool = [q for q in pool if q.question_type.lower() in clean_types]

    if not pool:
        return {
            "error": f"No uploaded exam questions found for {subject_code} matching the selected filters.",
            "pool_count": 0,
        }

    rep_map = compute_pyq_repetition_map(all_subject_pyqs)

    if pattern == "aktu_70":
        # Fetch pool counts matching AKTU exam structure: 7 in A, 5 in B (attempt 3), 10 in C (5 pairs a/b, attempt 1 each)
        counts = {"A": 7, "B": 5, "C": 10}
        attempt_limits = {"A": 7, "B": 3, "C": 5}
        marks_cfg = {"A": 2, "B": 7, "C": 7}
        time_allowed = "3 HRS"
    elif pattern == "midterm_30":
        counts = {"A": 5, "B": 3, "C": 2}
        attempt_limits = {"A": 5, "B": 2, "C": 1}
        marks_cfg = {"A": 2, "B": 7, "C": 6}
        time_allowed = "1.5 HRS"
    else:
        counts = {
            "A": max(0, int((section_counts or {}).get("A", 5))),
            "B": max(0, int((section_counts or {}).get("B", 3))),
            "C": max(0, int((section_counts or {}).get("C", 3))),
        }
        attempt_limits = dict(counts)
        marks_cfg = {
            "A": int((section_marks or {}).get("A", 2)),
            "B": int((section_marks or {}).get("B", 7)),
            "C": int((section_marks or {}).get("C", 7)),
        }
        time_allowed = "3 HRS"

    used_ids: set = set()
    used_clusters: set = set()
    warnings: List[str] = []

    sections_out = []
    all_question_ids: List[int] = []
    total_marks = 0

    target_cos = sorted(clean_units) if clean_units else [1, 2, 3, 4, 5]

    for sec_key in ("A", "B", "C"):
        req_count = counts.get(sec_key, 0)
        if req_count <= 0:
            continue
        target_marks = marks_cfg.get(sec_key, 7 if sec_key != "A" else 2)

        if sec_key == "A":
            candidates = [q for q in pool if q.section == "A" or (q.marks is not None and q.marks <= 2)]
            exact_candidates = [q for q in candidates if q.section == "A"]
            chosen = _select_questions_co_balanced(
                exact_candidates, req_count, target_cos, rep_map, prioritize_repeated, used_ids, used_clusters
            )
            if len(chosen) < req_count:
                extra = _select_questions_co_balanced(
                    candidates, req_count - len(chosen), target_cos, rep_map, prioritize_repeated, used_ids, used_clusters
                )
                chosen.extend(extra)

            if len(chosen) < req_count:
                warnings.append(f"Section A: found {len(chosen)}/{req_count} 2-mark PYQs in {subject_code}.")
            q_items = [
                _format_question_item(q, f"1{chr(97 + idx)}", target_marks, rep_map)
                for idx, q in enumerate(chosen)
            ]
            sec_marks_sum = len(q_items) * target_marks
            all_question_ids.extend(q["id"] for q in q_items)
            sections_out.append(
                {
                    "section": "A",
                    "title": "SECTION A",
                    "instruction": f"1. Attempt all questions in brief. ({target_marks} × {len(q_items):02d} = {sec_marks_sum:02d})",
                    "marks_each": target_marks,
                    "section_total_marks": sec_marks_sum,
                    "questions": q_items,
                }
            )
            total_marks += sec_marks_sum

        elif sec_key == "B":
            candidates = [q for q in pool if q.section == "B" or q.marks in (5, 7, 10)]
            exact_candidates = [q for q in candidates if q.section == "B"]
            if pattern in ("aktu_70", "midterm_30"):
                # AKTU Section B maps 2a->CO1, 2b->CO2, 2c->CO3, 2d->CO4, 2e->CO5
                chosen = []
                for idx in range(req_count):
                    slot_co = target_cos[idx % len(target_cos)]
                    picked = _pick_for_co_slot(
                        co=slot_co,
                        needed=1,
                        preferred_candidates=exact_candidates,
                        fallback_candidates=candidates,
                        any_unit_fallback=candidates,
                        rep_map=rep_map,
                        prioritize_repeated=prioritize_repeated,
                        used_ids=used_ids,
                        used_clusters=used_clusters,
                        warnings=warnings,
                        slot_label=f"Section B (2{chr(97 + idx)})",
                    )
                    chosen.extend(picked)
            else:
                chosen = _select_questions_co_balanced(
                    exact_candidates, req_count, target_cos, rep_map, prioritize_repeated, used_ids, used_clusters
                )
                if len(chosen) < req_count:
                    extra = _select_questions_co_balanced(
                        candidates, req_count - len(chosen), target_cos, rep_map, prioritize_repeated, used_ids, used_clusters
                    )
                    chosen.extend(extra)

            attempt_n = min(attempt_limits["B"], len(chosen))
            if pattern == "aktu_70" and len(chosen) < 3:
                warnings.append(f"Section B: found {len(chosen)} PYQs (at least 3 needed for 21 marks).")
            elif pattern != "aktu_70" and len(chosen) < req_count:
                warnings.append(f"Section B: found {len(chosen)}/{req_count} PYQs.")
            q_items = [
                _format_question_item(q, f"2{chr(97 + idx)}", target_marks, rep_map)
                for idx, q in enumerate(chosen)
            ]
            sec_marks_sum = attempt_n * target_marks
            all_question_ids.extend(q["id"] for q in q_items)
            sections_out.append(
                {
                    "section": "B",
                    "title": "SECTION B",
                    "instruction": (
                        f"2. Attempt any {attempt_n} of the following: ({target_marks:02d} × {attempt_n} = {sec_marks_sum:02d})"
                        if pattern in ("aktu_70", "midterm_30")
                        else f"2. Attempt all {len(q_items)} questions: ({target_marks:02d} × {len(q_items)} = {sec_marks_sum:02d})"
                    ),
                    "marks_each": target_marks,
                    "section_total_marks": sec_marks_sum,
                    "questions": q_items,
                }
            )
            total_marks += sec_marks_sum

        else:  # Section C
            candidates = [q for q in pool if q.section == "C" or q.marks in (7, 10)]
            exact_candidates = [q for q in candidates if q.section == "C"]
            if pattern in ("aktu_70", "midterm_30"):
                # AKTU Section C: Q3=CO1, Q4=CO2, Q5=CO3, Q6=CO4, Q7=CO5 (2 parts each)
                max_groups = attempt_limits["C"]
                groups = []
                q_items = []
                for g_idx in range(max_groups):
                    q_num = 3 + g_idx
                    slot_co = target_cos[g_idx % len(target_cos)]
                    pair = _pick_for_co_slot(
                        co=slot_co,
                        needed=2,
                        preferred_candidates=exact_candidates,
                        fallback_candidates=candidates,
                        any_unit_fallback=candidates,
                        rep_map=rep_map,
                        prioritize_repeated=prioritize_repeated,
                        used_ids=used_ids,
                        used_clusters=used_clusters,
                        warnings=warnings,
                        slot_label=f"Section C Q{q_num}",
                    )
                    if not pair:
                        continue
                    parts = []
                    for p_idx, item_q in enumerate(pair[:2]):
                        part_letter = "a" if p_idx == 0 else "b"
                        item = _format_question_item(item_q, f"{q_num}{part_letter}", target_marks, rep_map)
                        parts.append(item)
                        q_items.append(item)
                        all_question_ids.append(item["id"])
                    groups.append(
                        {
                            "question_number": q_num,
                            "co": f"CO{slot_co}",
                            "instruction": f"{q_num}. Attempt any one part of the following: ({target_marks:02d} × 1 = {target_marks:02d})",
                            "parts": parts,
                        }
                    )
                if len(groups) < max_groups:
                    warnings.append(
                        f"Section C: generated {len(groups)}/{max_groups} question groups ({len(groups) * target_marks} marks) from available pool."
                    )
                sec_marks_sum = len(groups) * target_marks
                sections_out.append(
                    {
                        "section": "C",
                        "title": "SECTION C",
                        "instruction": f"Attempt any one part from each question (Q3–Q{2 + len(groups)}). ({target_marks:02d} × {len(groups)} = {sec_marks_sum:02d})",
                        "marks_each": target_marks,
                        "section_total_marks": sec_marks_sum,
                        "groups": groups,
                        "questions": q_items,
                    }
                )
                total_marks += sec_marks_sum
            else:
                chosen = _select_questions_co_balanced(
                    exact_candidates, req_count, target_cos, rep_map, prioritize_repeated, used_ids, used_clusters
                )
                if len(chosen) < req_count:
                    extra = _select_questions_co_balanced(
                        candidates, req_count - len(chosen), target_cos, rep_map, prioritize_repeated, used_ids, used_clusters
                    )
                    chosen.extend(extra)
                if len(chosen) < req_count:
                    warnings.append(f"Section C: found {len(chosen)}/{req_count} PYQs.")
                q_items = [
                    _format_question_item(q, f"{3 + idx}", target_marks, rep_map)
                    for idx, q in enumerate(chosen)
                ]
                sec_marks_sum = len(q_items) * target_marks
                all_question_ids.extend(q["id"] for q in q_items)
                sections_out.append(
                    {
                        "section": "C",
                        "title": "SECTION C",
                        "instruction": f"Attempt all {len(q_items)} questions: ({target_marks:02d} × {len(q_items)} = {sec_marks_sum:02d})",
                        "marks_each": target_marks,
                        "section_total_marks": sec_marks_sum,
                        "questions": q_items,
                    }
                )
                total_marks += sec_marks_sum

    if guest_ws is not None:
        subj_dict = next(
            (
                s
                for s in guest_ws.get("subjects", [])
                if s.get("code") == subject_code
                and (semester is None or s.get("semester") == int(semester))
            ),
            None,
        )
        subject_name = subj_dict["name"] if subj_dict else pool[0].subject_name
        out_semester = subj_dict["semester"] if subj_dict else pool[0].semester
    else:
        subj_q = Subject.query
        if subject_id is not None:
            subj = subj_q.filter_by(id=int(subject_id)).first()
        else:
            if semester_id is not None:
                subj_q = subj_q.filter_by(semester_id=int(semester_id))
            elif semester is not None:
                subj_q = subj_q.filter_by(semester=int(semester))
            subj = subj_q.filter_by(code=subject_code).first()
        subject_name = subj.name if subj else pool[0].subject_name
        out_semester = subj.semester if subj else pool[0].semester

    return {
        "title": f"B.Tech (SEM {out_semester}) Theory Examination — {subject_code} {subject_name}",
        "subject_code": subject_code,
        "subject_name": subject_name,
        "semester": out_semester,
        "pattern": pattern,
        "mode": "Prioritize Repeated PYQs" if prioritize_repeated else "Pure Random",
        "time_allowed": time_allowed,
        "total_marks": total_marks,
        "question_count": len(all_question_ids),
        "question_ids": all_question_ids,
        "sections": sections_out,
        "warnings": warnings,
        "pool_count": len(pool),
    }


def format_paper_as_txt(paper_data: Dict, include_citations: bool = True) -> str:
    """Format a generated mock paper dictionary as downloadable plain text."""
    lines = [
        "=" * 72,
        f"B.TECH (SEM {paper_data.get('semester', '')}) THEORY EXAMINATION",
        f"Subject Code: {paper_data.get('subject_code', '')} | Subject: {paper_data.get('subject_name', '')}",
        f"TIME: {paper_data.get('time_allowed', '3 HRS')} | M.MARKS: {paper_data.get('total_marks', 0)}",
        "Note: Attempt all Sections. In case of any missing data, choose suitably.",
        "=" * 72,
        "",
    ]
    for sec in paper_data.get("sections", []):
        lines.append(sec["title"])
        lines.append(sec.get("instruction", ""))
        lines.append("-" * 60)
        if sec.get("groups"):
            for grp in sec["groups"]:
                lines.append(grp["instruction"])
                for q in grp["parts"]:
                    u_tag = f"[Unit {q['unit']}] " if q.get("unit") is not None else ""
                    m_tag = f" ({q['marks']}M)" if q.get("marks") is not None else ""
                    lines.append(f"  {q['number']}. {u_tag}{q['question_text']}{m_tag}")
                    if include_citations:
                        lines.append(f"      Source: {q['citation']}")
        else:
            for q in sec.get("questions", []):
                u_tag = f"[Unit {q['unit']}] " if q.get("unit") is not None else ""
                m_tag = f" ({q['marks']}M)" if q.get("marks") is not None else ""
                lines.append(f"{q['number']}. {u_tag}{q['question_text']}{m_tag}")
                if include_citations:
                    lines.append(f"     Source: {q['citation']}")
        lines.append("")
    return "\n".join(lines)
