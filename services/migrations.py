"""Safe, idempotent backward-compatible SQLite migrations and data backfill."""

import hashlib
from typing import Dict, Optional
from sqlalchemy import inspect, text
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
from services.txt_parser_service import extract_paper_metadata


def _table_columns(table_name: str) -> Dict[str, dict]:
    insp = inspect(db.engine)
    if table_name not in insp.get_table_names():
        return {}
    return {col["name"]: col for col in insp.get_columns(table_name)}


def _add_column_if_missing(table_name: str, col_name: str, ddl: str) -> None:
    cols = _table_columns(table_name)
    if cols and col_name not in cols:
        db.session.execute(text(f"ALTER TABLE {table_name} ADD COLUMN {col_name} {ddl}"))
        db.session.commit()


def _get_table_sql(table_name: str) -> str:
    row = db.session.execute(
        text("SELECT sql FROM sqlite_master WHERE type='table' AND name=:n"),
        {"n": table_name},
    ).fetchone()
    return (row[0] or "") if row else ""


def _rebuild_subjects_if_legacy() -> None:
    """Drop legacy global UNIQUE constraint on subjects.code while preserving all rows."""
    sql = _get_table_sql("subjects")
    if not sql:
        return
    # Check if old global unique index on code exists
    idxs = inspect(db.engine).get_indexes("subjects")
    uqs = inspect(db.engine).get_unique_constraints("subjects")
    has_global_code_uq = any(
        ix.get("unique") and ix.get("column_names") == ["code"] for ix in idxs
    ) or any(uq.get("column_names") == ["code"] for uq in uqs)
    if not has_global_code_uq and "code VARCHAR(32) NOT NULL UNIQUE" not in sql:
        return

    db.session.execute(text("PRAGMA foreign_keys=OFF"))
    db.session.execute(text("DROP TABLE IF EXISTS subjects_new"))
    db.session.execute(
        text(
            """
            CREATE TABLE subjects_new (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER REFERENCES student_profile(id) ON DELETE CASCADE,
                semester_id INTEGER REFERENCES semesters(id) ON DELETE CASCADE,
                course VARCHAR(120) NOT NULL DEFAULT 'B.Tech CSE',
                code VARCHAR(32) NOT NULL,
                name VARCHAR(160) NOT NULL,
                semester INTEGER NOT NULL DEFAULT 3,
                exam_date VARCHAR(10),
                difficulty INTEGER NOT NULL DEFAULT 3,
                preparation_percent INTEGER NOT NULL DEFAULT 0,
                completed_units INTEGER NOT NULL DEFAULT 0,
                total_units INTEGER NOT NULL DEFAULT 5,
                CONSTRAINT uq_subject_user_sem_code UNIQUE (user_id, semester_id, code)
            )
            """
        )
    )
    cols = _table_columns("subjects")
    user_expr = "user_id" if "user_id" in cols else "NULL"
    sem_id_expr = "semester_id" if "semester_id" in cols else "NULL"
    course_expr = "course" if "course" in cols else "'B.Tech CSE'"
    db.session.execute(
        text(
            f"""
            INSERT INTO subjects_new (
                id, user_id, semester_id, course, code, name, semester,
                exam_date, difficulty, preparation_percent, completed_units, total_units
            )
            SELECT
                id, {user_expr}, {sem_id_expr}, {course_expr}, code, name, semester,
                exam_date, difficulty, preparation_percent, completed_units, total_units
            FROM subjects
            """
        )
    )
    db.session.execute(text("DROP TABLE subjects"))
    db.session.execute(text("ALTER TABLE subjects_new RENAME TO subjects"))
    db.session.execute(text("CREATE INDEX IF NOT EXISTS ix_subjects_code ON subjects (code)"))
    db.session.execute(text("CREATE INDEX IF NOT EXISTS ix_subjects_semester ON subjects (semester)"))
    db.session.execute(text("CREATE INDEX IF NOT EXISTS ix_subjects_exam_date ON subjects (exam_date)"))
    db.session.execute(text("CREATE INDEX IF NOT EXISTS ix_subjects_user_id ON subjects (user_id)"))
    db.session.execute(text("CREATE INDEX IF NOT EXISTS ix_subjects_semester_id ON subjects (semester_id)"))
    db.session.execute(text("CREATE INDEX IF NOT EXISTS ix_subjects_sem_id_code ON subjects (semester_id, code)"))
    db.session.execute(text("PRAGMA foreign_keys=ON"))
    db.session.commit()


def _rebuild_pyqs_if_not_null_metadata() -> None:
    """Allow NULL marks/unit/section on pyqs so missing paper metadata is never fabricated."""
    cols = _table_columns("pyqs")
    if not cols:
        return
    needs_rebuild = (
        cols.get("unit", {}).get("nullable") is False
        or cols.get("marks", {}).get("nullable") is False
        or cols.get("section", {}).get("nullable") is False
    )
    if not needs_rebuild:
        return

    db.session.execute(text("PRAGMA foreign_keys=OFF"))
    db.session.execute(text("DROP TABLE IF EXISTS pyqs_new"))
    db.session.execute(
        text(
            """
            CREATE TABLE pyqs_new (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER REFERENCES student_profile(id) ON DELETE CASCADE,
                paper_id INTEGER NOT NULL REFERENCES source_papers(id) ON DELETE CASCADE,
                semester_id INTEGER REFERENCES semesters(id) ON DELETE CASCADE,
                subject_id INTEGER REFERENCES subjects(id) ON DELETE CASCADE,
                subject_code VARCHAR(32) NOT NULL,
                subject_name VARCHAR(160) NOT NULL,
                semester INTEGER NOT NULL DEFAULT 3,
                year INTEGER NOT NULL,
                unit INTEGER,
                marks INTEGER,
                section VARCHAR(16),
                question_type VARCHAR(40) NOT NULL DEFAULT 'Theory',
                topic VARCHAR(120) NOT NULL DEFAULT 'General',
                concept_key VARCHAR(120) NOT NULL,
                question_text TEXT NOT NULL,
                created_at DATETIME NOT NULL
            )
            """
        )
    )
    user_expr = "user_id" if "user_id" in cols else "NULL"
    sem_id_expr = "semester_id" if "semester_id" in cols else "NULL"
    subj_id_expr = "subject_id" if "subject_id" in cols else "NULL"
    db.session.execute(
        text(
            f"""
            INSERT INTO pyqs_new (
                id, user_id, paper_id, semester_id, subject_id, subject_code, subject_name,
                semester, year, unit, marks, section, question_type, topic, concept_key,
                question_text, created_at
            )
            SELECT
                id, {user_expr}, paper_id, {sem_id_expr}, {subj_id_expr}, subject_code, subject_name,
                semester, year, unit, marks, section, question_type, topic, concept_key,
                question_text, created_at
            FROM pyqs
            """
        )
    )
    db.session.execute(text("DROP TABLE pyqs"))
    db.session.execute(text("ALTER TABLE pyqs_new RENAME TO pyqs"))
    db.session.execute(text("CREATE INDEX IF NOT EXISTS ix_pyqs_paper_id ON pyqs (paper_id)"))
    db.session.execute(text("CREATE INDEX IF NOT EXISTS ix_pyqs_subject_code ON pyqs (subject_code)"))
    db.session.execute(text("CREATE INDEX IF NOT EXISTS ix_pyqs_semester ON pyqs (semester)"))
    db.session.execute(text("CREATE INDEX IF NOT EXISTS ix_pyqs_year ON pyqs (year)"))
    db.session.execute(text("CREATE INDEX IF NOT EXISTS ix_pyqs_unit ON pyqs (unit)"))
    db.session.execute(text("CREATE INDEX IF NOT EXISTS ix_pyqs_marks ON pyqs (marks)"))
    db.session.execute(text("CREATE INDEX IF NOT EXISTS ix_pyqs_question_type ON pyqs (question_type)"))
    db.session.execute(text("CREATE INDEX IF NOT EXISTS ix_pyqs_concept_key ON pyqs (concept_key)"))
    db.session.execute(text("CREATE INDEX IF NOT EXISTS ix_pyqs_subject_year ON pyqs (subject_code, year)"))
    db.session.execute(text("CREATE INDEX IF NOT EXISTS ix_pyqs_subject_unit_marks ON pyqs (subject_code, unit, marks)"))
    db.session.execute(text("CREATE INDEX IF NOT EXISTS ix_pyqs_sem_subj ON pyqs (semester_id, subject_id)"))
    db.session.execute(text("CREATE INDEX IF NOT EXISTS ix_pyqs_user_id ON pyqs (user_id)"))
    db.session.execute(text("PRAGMA foreign_keys=ON"))
    db.session.commit()


def _rebuild_syllabus_units_if_legacy() -> None:
    """Update syllabus_units uniqueness from (subject_code, unit_number) to (user_id, semester_id, subject_code, unit_number)."""
    uqs = inspect(db.engine).get_unique_constraints("syllabus_units")
    has_old_uq = any(uq.get("column_names") == ["subject_code", "unit_number"] for uq in uqs)
    if not has_old_uq:
        return

    cols = _table_columns("syllabus_units")
    user_expr = "user_id" if "user_id" in cols else "NULL"
    sem_id_expr = "semester_id" if "semester_id" in cols else "NULL"
    subj_id_expr = "subject_id" if "subject_id" in cols else "NULL"
    chap_expr = "chapters_json" if "chapters_json" in cols else "'[]'"

    db.session.execute(text("PRAGMA foreign_keys=OFF"))
    db.session.execute(text("DROP TABLE IF EXISTS syllabus_units_new"))
    db.session.execute(
        text(
            """
            CREATE TABLE syllabus_units_new (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER REFERENCES student_profile(id) ON DELETE CASCADE,
                semester_id INTEGER REFERENCES semesters(id) ON DELETE CASCADE,
                subject_id INTEGER REFERENCES subjects(id) ON DELETE CASCADE,
                subject_code VARCHAR(32) NOT NULL,
                subject_name VARCHAR(160) NOT NULL,
                course VARCHAR(120) NOT NULL DEFAULT 'B.Tech CSE',
                semester INTEGER NOT NULL DEFAULT 3,
                unit_number INTEGER NOT NULL,
                unit_title VARCHAR(200) NOT NULL,
                chapters_json TEXT NOT NULL DEFAULT '[]',
                topics_json TEXT NOT NULL DEFAULT '[]',
                completed_topics_json TEXT NOT NULL DEFAULT '[]',
                updated_at DATETIME NOT NULL,
                CONSTRAINT uq_syllabus_user_sem_subj_unit UNIQUE (user_id, semester_id, subject_code, unit_number)
            )
            """
        )
    )
    db.session.execute(
        text(
            f"""
            INSERT INTO syllabus_units_new (
                id, user_id, semester_id, subject_id, subject_code, subject_name,
                course, semester, unit_number, unit_title, chapters_json,
                topics_json, completed_topics_json, updated_at
            )
            SELECT
                id, {user_expr}, {sem_id_expr}, {subj_id_expr}, subject_code, subject_name,
                course, semester, unit_number, unit_title, {chap_expr},
                topics_json, completed_topics_json, updated_at
            FROM syllabus_units
            """
        )
    )
    db.session.execute(text("DROP TABLE syllabus_units"))
    db.session.execute(text("ALTER TABLE syllabus_units_new RENAME TO syllabus_units"))
    db.session.execute(text("CREATE INDEX IF NOT EXISTS ix_syllabus_units_subject_code ON syllabus_units (subject_code)"))
    db.session.execute(text("CREATE INDEX IF NOT EXISTS ix_syllabus_units_semester_id ON syllabus_units (semester_id)"))
    db.session.execute(text("CREATE INDEX IF NOT EXISTS ix_syllabus_units_subject_id ON syllabus_units (subject_id)"))
    db.session.execute(text("CREATE INDEX IF NOT EXISTS ix_syllabus_units_user_id ON syllabus_units (user_id)"))
    db.session.execute(text("PRAGMA foreign_keys=ON"))
    db.session.commit()


def _rebuild_user_pyq_link_table_if_legacy(table_name: str, extra_col: str, extra_ddl: str) -> None:
    """Replace legacy UNIQUE(pyq_id) with UNIQUE(user_id, pyq_id) preserving all rows."""
    idxs = inspect(db.engine).get_indexes(table_name)
    uqs = inspect(db.engine).get_unique_constraints(table_name)
    sql = _get_table_sql(table_name)
    has_old = (
        any(ix.get("unique") and ix.get("column_names") == ["pyq_id"] for ix in idxs)
        or any(uq.get("column_names") == ["pyq_id"] for uq in uqs)
        or "pyq_id INTEGER NOT NULL UNIQUE" in sql
    )
    if not has_old:
        return
    cols = _table_columns(table_name)
    user_expr = "user_id" if "user_id" in cols else "NULL"
    db.session.execute(text("PRAGMA foreign_keys=OFF"))
    db.session.execute(text(f"DROP TABLE IF EXISTS {table_name}_new"))
    ts_col = "created_at" if table_name == "bookmarks" else "updated_at"
    db.session.execute(
        text(
            f"""
            CREATE TABLE {table_name}_new (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER REFERENCES student_profile(id) ON DELETE CASCADE,
                pyq_id INTEGER NOT NULL REFERENCES pyqs(id) ON DELETE CASCADE,
                {extra_col} {extra_ddl},
                {ts_col} DATETIME NOT NULL,
                CONSTRAINT uq_{table_name}_user_pyq UNIQUE (user_id, pyq_id)
            )
            """
        )
    )
    db.session.execute(
        text(
            f"""
            INSERT INTO {table_name}_new (id, user_id, pyq_id, {extra_col}, {ts_col})
            SELECT id, {user_expr}, pyq_id, {extra_col}, {ts_col} FROM {table_name}
            """
        )
    )
    db.session.execute(text(f"DROP TABLE {table_name}"))
    db.session.execute(text(f"ALTER TABLE {table_name}_new RENAME TO {table_name}"))
    db.session.execute(text(f"CREATE INDEX IF NOT EXISTS ix_{table_name}_pyq_id ON {table_name} (pyq_id)"))
    db.session.execute(text(f"CREATE INDEX IF NOT EXISTS ix_{table_name}_user_id ON {table_name} (user_id)"))
    db.session.execute(text("PRAGMA foreign_keys=ON"))
    db.session.commit()


def _remove_legacy_seed_semesters() -> None:
    """Remove the old empty Semester 1..8 starter batch once, without touching user data."""
    setting_key = "migration_removed_legacy_semester_seed_v1"
    if AppSettings.get_value(setting_key):
        return

    expected_numbers = set(range(1, 9))
    legacy_semesters = Semester.query.filter_by(
        course="B.Tech CSE",
        academic_year="2025-26",
        status="active",
    ).all()
    is_legacy_batch = (
        {sem.semester_number for sem in legacy_semesters} == expected_numbers
        and len(legacy_semesters) == len(expected_numbers)
        and all(
            sem.name == f"Semester {sem.semester_number}"
            and bool(sem.is_default) == (sem.semester_number == 3)
            for sem in legacy_semesters
        )
    )

    if is_legacy_batch:
        referenced = False
        tables_with_semester_refs = []
        for table_name in inspect(db.engine).get_table_names():
            columns = {column["name"] for column in inspect(db.engine).get_columns(table_name)}
            tables_with_semester_refs.extend(
                (table_name, column_name)
                for column_name in ("semester_id", "active_semester_id")
                if column_name in columns
            )
        for sem in legacy_semesters:
            if StudentProfile.query.filter_by(
                course=sem.course, semester=sem.semester_number
            ).first():
                referenced = True
                break
            for table_name, column_name in tables_with_semester_refs:
                quoted_table = table_name.replace('"', '""')
                quoted_column = column_name.replace('"', '""')
                row = db.session.execute(
                    text(
                        f'SELECT 1 FROM "{quoted_table}" '
                        f'WHERE "{quoted_column}" = :semester_id LIMIT 1'
                    ),
                    {"semester_id": sem.id},
                ).first()
                if row:
                    referenced = True
                    break
            if referenced:
                break
        if not referenced:
            for sem in legacy_semesters:
                db.session.delete(sem)

    AppSettings.set_value(setting_key, "done")


def get_or_resolve_semester(
    semester_number: int, course: str = "B.Tech CSE", semester_id: Optional[int] = None
) -> Optional[Semester]:
    """Find a Semester record by explicit ID or by (course, semester_number)."""
    if semester_id:
        sem = db.session.get(Semester, int(semester_id))
        if sem is not None:
            return sem
    clean_course = (course or "B.Tech CSE").strip() or "B.Tech CSE"
    return Semester.query.filter_by(
        course=clean_course, semester_number=int(semester_number)
    ).first()


def _backfill_semester_and_subject_links() -> None:
    """Safely backfill semester_id, subject_id, content_hash, and uncertain flags on existing records."""
    _remove_legacy_seed_semesters()

    # 1. Backfill StudentProfile.active_semester_id
    for user in StudentProfile.query.filter(StudentProfile.active_semester_id.is_(None)).all():
        sem = get_or_resolve_semester(user.semester or 3, user.course or "B.Tech CSE")
        if sem is not None:
            user.active_semester_id = sem.id

    # 2. Backfill Subject.semester_id
    for subj in Subject.query.filter(Subject.semester_id.is_(None)).all():
        sem = get_or_resolve_semester(subj.semester or 3, getattr(subj, "course", "B.Tech CSE") or "B.Tech CSE")
        if sem is not None:
            subj.semester_id = sem.id
            if not subj.course:
                subj.course = sem.course
    db.session.flush()

    # 3. Backfill SourcePaper.semester_id, subject_id, content_hash, and flag uncertain semesters
    for sp in SourcePaper.query.all():
        if not sp.content_hash and sp.raw_text:
            sp.content_hash = hashlib.sha256(sp.raw_text.encode("utf-8", errors="ignore")).hexdigest()

        if sp.semester_id is None:
            meta = extract_paper_metadata(sp.raw_text or "") if sp.raw_text else {}
            detected_sem = meta.get("semester")
            existing_sem = sp.semester if (sp.semester and 1 <= int(sp.semester) <= 12) else None

            resolved_sem_num = None
            if detected_sem and existing_sem and int(detected_sem) != int(existing_sem):
                # Metadata conflicts with stored semester -> keep stored but flag uncertain for Admin review
                resolved_sem_num = int(existing_sem)
                sp.semester_uncertain = True
            elif detected_sem:
                resolved_sem_num = int(detected_sem)
                sp.semester = resolved_sem_num
            elif existing_sem:
                # No semester in metadata -> check if raw_text was blank or lacked cues
                resolved_sem_num = int(existing_sem)
                if sp.raw_text and not meta.get("subject_code"):
                    sp.semester_uncertain = True
            else:
                sp.semester_uncertain = True

            if resolved_sem_num is not None:
                sem_obj = get_or_resolve_semester(resolved_sem_num, sp.course or "B.Tech CSE")
                if sem_obj is None:
                    sem_obj = Semester(
                        semester_number=resolved_sem_num,
                        name=f"Semester {resolved_sem_num}",
                        course=sp.course or "B.Tech CSE",
                        academic_year="2025-26",
                        status="active",
                        is_default=False,
                    )
                    db.session.add(sem_obj)
                    db.session.flush()
                sp.semester_id = sem_obj.id

        if sp.subject_id is None and sp.subject_code:
            subj = Subject.query.filter_by(
                semester_id=sp.semester_id,
                code=sp.subject_code,
                user_id=sp.user_id,
            ).first()
            if subj is None:
                subj = Subject.query.filter_by(
                    semester_id=sp.semester_id,
                    code=sp.subject_code,
                ).first()
            if subj is None and sp.semester_id is not None:
                subj = Subject(
                    user_id=sp.user_id,
                    semester_id=sp.semester_id,
                    course=sp.course or "B.Tech CSE",
                    code=sp.subject_code[:32],
                    name=(sp.subject_name or sp.subject_code)[:160],
                    semester=sp.semester or 3,
                )
                db.session.add(subj)
                db.session.flush()
            if subj is not None:
                sp.subject_id = subj.id

    db.session.flush()

    # 4. Backfill PYQs from their SourcePaper
    paper_cache = {sp.id: sp for sp in SourcePaper.query.all()}
    for q in PYQ.query.filter((PYQ.semester_id.is_(None)) | (PYQ.subject_id.is_(None))).all():
        sp = paper_cache.get(q.paper_id)
        if sp is not None:
            if q.semester_id is None:
                q.semester_id = sp.semester_id
                q.semester = sp.semester
            if q.subject_id is None:
                q.subject_id = sp.subject_id
            if q.user_id is None:
                q.user_id = sp.user_id

    # 5. Backfill SyllabusUnit & GeneratedPaper
    for su in SyllabusUnit.query.filter((SyllabusUnit.semester_id.is_(None)) | (SyllabusUnit.subject_id.is_(None))).all():
        if su.semester_id is None:
            sem_obj = get_or_resolve_semester(su.semester or 3, su.course or "B.Tech CSE")
            if sem_obj is not None:
                su.semester_id = sem_obj.id
        if su.subject_id is None:
            subj = Subject.query.filter_by(semester_id=su.semester_id, code=su.subject_code).first()
            if subj is not None:
                su.subject_id = subj.id

    for gp in GeneratedPaper.query.filter((GeneratedPaper.semester_id.is_(None)) | (GeneratedPaper.subject_id.is_(None))).all():
        if gp.semester_id is None:
            sem_obj = get_or_resolve_semester(gp.semester or 3, "B.Tech CSE")
            if sem_obj is not None:
                gp.semester_id = sem_obj.id
        if gp.subject_id is None:
            subj = Subject.query.filter_by(semester_id=gp.semester_id, code=gp.subject_code).first()
            if subj is not None:
                gp.subject_id = subj.id

    db.session.commit()


def run_startup_migrations() -> None:
    """Create new tables and safely upgrade existing SQLite schema preserving all records."""
    db.create_all()

    # StudentProfile columns
    _add_column_if_missing("student_profile", "college_name", "VARCHAR(160) NOT NULL DEFAULT ''")
    _add_column_if_missing("student_profile", "gemini_api_key", "TEXT NOT NULL DEFAULT ''")
    _add_column_if_missing("student_profile", "gemini_model", "VARCHAR(100) NOT NULL DEFAULT ''")
    _add_column_if_missing("student_profile", "completed_semesters_json", "TEXT NOT NULL DEFAULT '[]'")
    _add_column_if_missing("student_profile", "active_semester_id", "INTEGER")
    _add_column_if_missing("student_profile", "is_active", "BOOLEAN NOT NULL DEFAULT 1")

    # Subject columns + constraint rebuild
    _add_column_if_missing("subjects", "user_id", "INTEGER")
    _add_column_if_missing("subjects", "semester_id", "INTEGER")
    _add_column_if_missing("subjects", "course", "VARCHAR(120) NOT NULL DEFAULT 'B.Tech CSE'")
    _rebuild_subjects_if_legacy()

    # SourcePaper columns
    _add_column_if_missing("source_papers", "user_id", "INTEGER")
    _add_column_if_missing("source_papers", "semester_id", "INTEGER")
    _add_column_if_missing("source_papers", "subject_id", "INTEGER")
    _add_column_if_missing("source_papers", "content_hash", "VARCHAR(64) NOT NULL DEFAULT ''")
    _add_column_if_missing("source_papers", "semester_uncertain", "BOOLEAN NOT NULL DEFAULT 0")

    # PYQ columns + nullable unit/marks rebuild
    _add_column_if_missing("pyqs", "user_id", "INTEGER")
    _add_column_if_missing("pyqs", "semester_id", "INTEGER")
    _add_column_if_missing("pyqs", "subject_id", "INTEGER")
    _rebuild_pyqs_if_not_null_metadata()

    # Bookmarks & PYQProgress user scoping
    _add_column_if_missing("bookmarks", "user_id", "INTEGER")
    _rebuild_user_pyq_link_table_if_legacy("bookmarks", "notes", "TEXT NOT NULL DEFAULT ''")
    _add_column_if_missing("pyq_progress", "user_id", "INTEGER")
    _rebuild_user_pyq_link_table_if_legacy("pyq_progress", "status", "VARCHAR(32) NOT NULL DEFAULT 'Practiced'")

    # GeneratedPaper columns
    _add_column_if_missing("generated_papers", "user_id", "INTEGER")
    _add_column_if_missing("generated_papers", "semester_id", "INTEGER")
    _add_column_if_missing("generated_papers", "subject_id", "INTEGER")
    _add_column_if_missing("generated_papers", "semester", "INTEGER NOT NULL DEFAULT 3")

    # Task, TimetableSession, AIConversation, AIMessage
    _add_column_if_missing("tasks", "user_id", "INTEGER")
    _add_column_if_missing("tasks", "semester_id", "INTEGER")
    _add_column_if_missing("tasks", "subject_id", "INTEGER")

    _add_column_if_missing("timetable_sessions", "user_id", "INTEGER")
    _add_column_if_missing("timetable_sessions", "semester_id", "INTEGER")
    _add_column_if_missing("timetable_sessions", "subject_id", "INTEGER")

    _add_column_if_missing("ai_conversations", "user_id", "INTEGER")
    _add_column_if_missing("ai_conversations", "semester_id", "INTEGER")
    _add_column_if_missing("ai_messages", "model_used", "VARCHAR(120) NOT NULL DEFAULT ''")

    # SyllabusUnit columns + constraint rebuild
    _add_column_if_missing("syllabus_units", "user_id", "INTEGER")
    _add_column_if_missing("syllabus_units", "semester_id", "INTEGER")
    _add_column_if_missing("syllabus_units", "subject_id", "INTEGER")
    _add_column_if_missing("syllabus_units", "chapters_json", "TEXT NOT NULL DEFAULT '[]'")
    _rebuild_syllabus_units_if_legacy()

    _backfill_semester_and_subject_links()
