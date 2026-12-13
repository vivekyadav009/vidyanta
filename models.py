"""SQLite SQLAlchemy database models for VIDYANTA."""

from datetime import datetime, timezone
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import event
from sqlalchemy.engine import Engine

db = SQLAlchemy()


@event.listens_for(Engine, "connect")
def _enable_sqlite_foreign_keys(dbapi_connection, _connection_record):
    """Ensure SQLite enforces foreign key constraints on every connection."""
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


def utcnow() -> datetime:
    """Return current UTC timestamp."""
    return datetime.now(timezone.utc)


class Semester(db.Model):
    """Configurable academic semester managed from Admin Panel."""

    __tablename__ = "semesters"
    __table_args__ = (
        db.UniqueConstraint("course", "semester_number", name="uq_semester_course_number"),
    )

    id = db.Column(db.Integer, primary_key=True)
    semester_number = db.Column(db.Integer, nullable=False, index=True)
    name = db.Column(db.String(80), nullable=False)
    course = db.Column(db.String(120), nullable=False, default="B.Tech CSE", index=True)
    academic_year = db.Column(db.String(32), nullable=False, default="2025-26")
    status = db.Column(
        db.String(24), nullable=False, default="active", index=True
    )  # active, disabled, archived
    is_default = db.Column(db.Boolean, nullable=False, default=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    subjects = db.relationship(
        "Subject",
        backref="semester_ref",
        cascade="all, delete-orphan",
        lazy="dynamic",
    )
    source_papers = db.relationship(
        "SourcePaper",
        backref="semester_ref",
        cascade="all, delete-orphan",
        lazy="dynamic",
    )

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "semester_number": self.semester_number,
            "name": self.name,
            "course": self.course,
            "academic_year": self.academic_year,
            "status": self.status,
            "is_default": bool(self.is_default),
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class StudentProfile(db.Model):
    """Registered student account and academic profile."""

    __tablename__ = "student_profile"

    id = db.Column(db.Integer, primary_key=True)
    display_name = db.Column(db.String(120), nullable=False, default="Student")
    email = db.Column(db.String(160), nullable=True, unique=True, index=True)
    password_hash = db.Column(db.String(256), nullable=True)
    college_name = db.Column(db.String(160), nullable=False, default="")
    university = db.Column(db.String(120), nullable=False, default="AKTU")
    course = db.Column(db.String(120), nullable=False, default="B.Tech CSE")
    semester = db.Column(db.Integer, nullable=False, default=3)
    active_semester_id = db.Column(
        db.Integer,
        db.ForeignKey("semesters.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    daily_study_hours = db.Column(db.Float, nullable=False, default=4.0)
    gemini_api_key = db.Column(db.Text, nullable=False, default="")
    gemini_model = db.Column(db.String(100), nullable=False, default="")
    completed_semesters_json = db.Column(db.Text, nullable=False, default="[]")
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    def get_completed_semesters(self) -> list:
        import json

        try:
            raw = json.loads(self.completed_semesters_json or "[]")
        except json.JSONDecodeError:
            raw = []
        return sorted({int(x) for x in raw if str(x).isdigit() and 1 <= int(x) <= 12})

    def to_dict(self) -> dict:
        key = (self.gemini_api_key or "").strip()
        masked = (
            f"••••••{key[-4:]}" if len(key) > 6 else ("••••••" if key else "")
        )
        return {
            "id": self.id,
            "display_name": self.display_name,
            "email": self.email,
            "college_name": self.college_name,
            "university": self.university or "AKTU",
            "course": self.course,
            "semester": self.semester,
            "active_semester_id": self.active_semester_id,
            "is_active": bool(self.is_active),
            "completed_semesters": self.get_completed_semesters(),
            "daily_study_hours": self.daily_study_hours,
            "ai_key_configured": bool(key),
            "ai_key_masked": masked or "Not set",
            "ai_model": (self.gemini_model or "").strip(),
            "is_registered": bool(self.email and self.password_hash),
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class Subject(db.Model):
    """Semester-scoped enrolled university subject with exam and syllabus tracking."""

    __tablename__ = "subjects"
    __table_args__ = (
        db.UniqueConstraint("user_id", "semester_id", "code", name="uq_subject_user_sem_code"),
        db.Index("ix_subjects_sem_id_code", "semester_id", "code"),
    )

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("student_profile.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    semester_id = db.Column(
        db.Integer,
        db.ForeignKey("semesters.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    course = db.Column(db.String(120), nullable=False, default="B.Tech CSE")
    code = db.Column(db.String(32), nullable=False, index=True)
    name = db.Column(db.String(160), nullable=False)
    semester = db.Column(db.Integer, nullable=False, default=3, index=True)
    exam_date = db.Column(db.String(10), nullable=True, index=True)  # YYYY-MM-DD
    difficulty = db.Column(db.Integer, nullable=False, default=3)  # 1 to 5
    preparation_percent = db.Column(db.Integer, nullable=False, default=0)  # 0 to 100
    completed_units = db.Column(db.Integer, nullable=False, default=0)
    total_units = db.Column(db.Integer, nullable=False, default=5)

    source_papers = db.relationship(
        "SourcePaper",
        backref="subject_ref",
        cascade="all, delete-orphan",
        lazy="dynamic",
    )

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "user_id": self.user_id,
            "semester_id": self.semester_id,
            "course": self.course,
            "code": self.code,
            "name": self.name,
            "semester": self.semester,
            "exam_date": self.exam_date,
            "difficulty": self.difficulty,
            "preparation_percent": self.preparation_percent,
            "completed_units": self.completed_units,
            "total_units": self.total_units,
        }


class SourcePaper(db.Model):
    """Uploaded question paper source record strictly linked to semester & subject."""

    __tablename__ = "source_papers"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("student_profile.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    semester_id = db.Column(
        db.Integer,
        db.ForeignKey("semesters.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    subject_id = db.Column(
        db.Integer,
        db.ForeignKey("subjects.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    paper_code = db.Column(db.String(64), nullable=False, default="", index=True)
    university = db.Column(db.String(80), nullable=False, default="AKTU")
    course = db.Column(db.String(120), nullable=False, default="B.Tech CSE")
    semester = db.Column(db.Integer, nullable=False, default=3, index=True)
    subject_code = db.Column(db.String(32), nullable=False, index=True)
    subject_name = db.Column(db.String(160), nullable=False)
    year = db.Column(db.Integer, nullable=False, index=True)
    source_filename = db.Column(db.String(255), nullable=True)
    content_hash = db.Column(db.String(64), nullable=False, default="", index=True)
    semester_uncertain = db.Column(db.Boolean, nullable=False, default=False)
    raw_text = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    pyqs = db.relationship(
        "PYQ",
        backref="source_paper",
        cascade="all, delete-orphan",
        lazy="dynamic",
    )

    def to_dict(self, include_raw: bool = False) -> dict:
        data = {
            "id": self.id,
            "user_id": self.user_id,
            "semester_id": self.semester_id,
            "subject_id": self.subject_id,
            "university": self.university,
            "course": self.course,
            "semester": self.semester,
            "subject_code": self.subject_code,
            "subject_name": self.subject_name,
            "year": self.year,
            "source_filename": self.source_filename,
            "semester_uncertain": bool(self.semester_uncertain),
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }
        if include_raw:
            data["raw_text"] = self.raw_text
        return data


class PYQ(db.Model):
    """Verified Previous Year Question extracted from a source paper."""

    __tablename__ = "pyqs"
    __table_args__ = (
        db.Index("ix_pyqs_subject_year", "subject_code", "year"),
        db.Index("ix_pyqs_subject_unit_marks", "subject_code", "unit", "marks"),
        db.Index("ix_pyqs_sem_subj", "semester_id", "subject_id"),
    )

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("student_profile.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    paper_id = db.Column(
        db.Integer,
        db.ForeignKey("source_papers.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    semester_id = db.Column(
        db.Integer,
        db.ForeignKey("semesters.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    subject_id = db.Column(
        db.Integer,
        db.ForeignKey("subjects.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    subject_code = db.Column(db.String(32), nullable=False, index=True)
    subject_name = db.Column(db.String(160), nullable=False)
    semester = db.Column(db.Integer, nullable=False, default=3, index=True)
    year = db.Column(db.Integer, nullable=False, index=True)
    unit = db.Column(db.Integer, nullable=True, index=True)
    marks = db.Column(db.Integer, nullable=True, index=True)
    section = db.Column(db.String(16), nullable=True)
    question_type = db.Column(db.String(40), nullable=False, default="Theory", index=True)
    topic = db.Column(db.String(120), nullable=False, default="General")
    concept_key = db.Column(db.String(120), nullable=False, index=True)
    question_text = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    bookmark = db.relationship(
        "Bookmark",
        backref="pyq",
        uselist=False,
        cascade="all, delete-orphan",
    )
    progress = db.relationship(
        "PYQProgress",
        backref="pyq",
        uselist=False,
        cascade="all, delete-orphan",
    )

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "user_id": self.user_id,
            "paper_id": self.paper_id,
            "semester_id": self.semester_id,
            "subject_id": self.subject_id,
            "subject_code": self.subject_code,
            "subject_name": self.subject_name,
            "semester": self.semester,
            "year": self.year,
            "unit": self.unit,
            "marks": self.marks,
            "section": self.section,
            "question_type": self.question_type,
            "topic": self.topic,
            "concept_key": self.concept_key,
            "question_text": self.question_text,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class PYQClusterOverride(db.Model):
    """Manual link/unlink override for repeated question similarity clusters."""

    __tablename__ = "pyq_cluster_overrides"
    __table_args__ = (
        db.UniqueConstraint("user_id", "pyq_id_a", "pyq_id_b", name="uq_cluster_override_pair"),
    )

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("student_profile.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    semester_id = db.Column(
        db.Integer,
        db.ForeignKey("semesters.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    subject_id = db.Column(
        db.Integer,
        db.ForeignKey("subjects.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    pyq_id_a = db.Column(
        db.Integer,
        db.ForeignKey("pyqs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    pyq_id_b = db.Column(
        db.Integer,
        db.ForeignKey("pyqs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    action = db.Column(db.String(16), nullable=False, default="unlink")  # link | unlink
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "pyq_id_a": self.pyq_id_a,
            "pyq_id_b": self.pyq_id_b,
            "action": self.action,
        }


class Bookmark(db.Model):
    """Bookmarked PYQ with student's private revision note."""

    __tablename__ = "bookmarks"
    __table_args__ = (
        db.UniqueConstraint("user_id", "pyq_id", name="uq_bookmark_user_pyq"),
    )

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("student_profile.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    pyq_id = db.Column(
        db.Integer,
        db.ForeignKey("pyqs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    notes = db.Column(db.Text, nullable=False, default="")
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "pyq_id": self.pyq_id,
            "notes": self.notes,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class PYQProgress(db.Model):
    """Practice status tracking for a PYQ."""

    __tablename__ = "pyq_progress"
    __table_args__ = (
        db.UniqueConstraint("user_id", "pyq_id", name="uq_pyq_progress_user_pyq"),
    )

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("student_profile.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    pyq_id = db.Column(
        db.Integer,
        db.ForeignKey("pyqs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    status = db.Column(
        db.String(32), nullable=False, default="Practiced", index=True
    )  # Practiced, Revised, Confident
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "pyq_id": self.pyq_id,
            "status": self.status,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


class GeneratedPaper(db.Model):
    """Saved mock exam paper assembled strictly from SQLite PYQs."""

    __tablename__ = "generated_papers"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("student_profile.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    semester_id = db.Column(
        db.Integer,
        db.ForeignKey("semesters.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    subject_id = db.Column(
        db.Integer,
        db.ForeignKey("subjects.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    title = db.Column(db.String(200), nullable=False)
    subject_code = db.Column(db.String(32), nullable=False, index=True)
    semester = db.Column(db.Integer, nullable=False, default=3, index=True)
    total_marks = db.Column(db.Integer, nullable=False, default=70)
    question_ids_json = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "user_id": self.user_id,
            "semester_id": self.semester_id,
            "subject_id": self.subject_id,
            "title": self.title,
            "subject_code": self.subject_code,
            "semester": self.semester,
            "total_marks": self.total_marks,
            "question_ids_json": self.question_ids_json,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class Task(db.Model):
    """Academic To-Do task."""

    __tablename__ = "tasks"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("student_profile.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    semester_id = db.Column(
        db.Integer,
        db.ForeignKey("semesters.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    subject_id = db.Column(
        db.Integer,
        db.ForeignKey("subjects.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    title = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text, nullable=False, default="")
    subject_code = db.Column(db.String(32), nullable=True, index=True)
    priority = db.Column(db.String(16), nullable=False, default="medium", index=True)
    status = db.Column(db.String(16), nullable=False, default="pending", index=True)
    due_date = db.Column(db.String(10), nullable=True, index=True)  # YYYY-MM-DD
    estimated_minutes = db.Column(db.Integer, nullable=False, default=45)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "user_id": self.user_id,
            "semester_id": self.semester_id,
            "subject_id": self.subject_id,
            "title": self.title,
            "description": self.description,
            "subject_code": self.subject_code,
            "priority": self.priority,
            "status": self.status,
            "due_date": self.due_date,
            "estimated_minutes": self.estimated_minutes,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class TimetableSession(db.Model):
    """Scheduled study session added manually or via planner."""

    __tablename__ = "timetable_sessions"
    __table_args__ = (
        db.Index("ix_timetable_date_start", "date", "start_time"),
    )

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("student_profile.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    semester_id = db.Column(
        db.Integer,
        db.ForeignKey("semesters.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    subject_id = db.Column(
        db.Integer,
        db.ForeignKey("subjects.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    subject_code = db.Column(db.String(32), nullable=False, index=True)
    subject_name = db.Column(db.String(160), nullable=False)
    topic = db.Column(db.String(200), nullable=False)
    date = db.Column(db.String(10), nullable=False, index=True)  # YYYY-MM-DD
    start_time = db.Column(db.String(5), nullable=False)  # HH:MM
    end_time = db.Column(db.String(5), nullable=False)  # HH:MM
    duration_minutes = db.Column(db.Integer, nullable=False, default=60)
    session_type = db.Column(db.String(40), nullable=False, default="Concept & PYQ")
    difficulty = db.Column(db.Integer, nullable=False, default=3)
    completed = db.Column(db.Boolean, nullable=False, default=False, index=True)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "user_id": self.user_id,
            "semester_id": self.semester_id,
            "subject_id": self.subject_id,
            "subject_code": self.subject_code,
            "subject_name": self.subject_name,
            "topic": self.topic,
            "date": self.date,
            "start_time": self.start_time,
            "end_time": self.end_time,
            "duration_minutes": self.duration_minutes,
            "session_type": self.session_type,
            "difficulty": self.difficulty,
            "completed": bool(self.completed),
        }


class AIConversation(db.Model):
    """AI Doubt Solver conversation thread."""

    __tablename__ = "ai_conversations"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("student_profile.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    semester_id = db.Column(
        db.Integer,
        db.ForeignKey("semesters.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    title = db.Column(db.String(200), nullable=False, default="New Study Doubt")
    subject_code = db.Column(db.String(32), nullable=True, index=True)
    mode = db.Column(db.String(40), nullable=False, default="Simple Explanation")
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow, index=True)

    messages = db.relationship(
        "AIMessage",
        backref="conversation",
        cascade="all, delete-orphan",
        order_by="AIMessage.id.asc()",
    )

    def to_dict(self, include_messages: bool = False) -> dict:
        data = {
            "id": self.id,
            "user_id": self.user_id,
            "semester_id": self.semester_id,
            "title": self.title,
            "subject_code": self.subject_code,
            "mode": self.mode,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }
        if include_messages:
            data["messages"] = [m.to_dict() for m in self.messages]
        return data


class AIMessage(db.Model):
    """Individual message within an AI Doubt Solver conversation."""

    __tablename__ = "ai_messages"

    id = db.Column(db.Integer, primary_key=True)
    conversation_id = db.Column(
        db.Integer,
        db.ForeignKey("ai_conversations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    role = db.Column(db.String(16), nullable=False)  # user, assistant
    content = db.Column(db.Text, nullable=False)
    answer_mode = db.Column(db.String(40), nullable=False, default="Simple Explanation")
    model_used = db.Column(db.String(120), nullable=False, default="")
    cited_pyq_ids_json = db.Column(db.Text, nullable=False, default="[]")
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "conversation_id": self.conversation_id,
            "role": self.role,
            "content": self.content,
            "answer_mode": self.answer_mode,
            "model_used": self.model_used,
            "cited_pyq_ids_json": self.cited_pyq_ids_json,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class AppSettings(db.Model):
    """Key-value configuration persisted in SQLite and editable from Admin."""

    __tablename__ = "app_settings"

    key = db.Column(db.String(80), primary_key=True)
    value = db.Column(db.Text, nullable=False, default="")
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    @classmethod
    def get_value(cls, key: str, default: str = "") -> str:
        row = db.session.get(cls, key)
        return row.value if row is not None else default

    @classmethod
    def set_value(cls, key: str, value: str) -> None:
        row = db.session.get(cls, key)
        if row is None:
            row = cls(key=key, value=value)
            db.session.add(row)
        else:
            row.value = value
        db.session.commit()


class SyllabusUnit(db.Model):
    """Course-wise & semester-wise syllabus unit with interactive topic checklist."""

    __tablename__ = "syllabus_units"
    __table_args__ = (
        db.UniqueConstraint("user_id", "semester_id", "subject_code", "unit_number", name="uq_syllabus_user_sem_subj_unit"),
    )

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("student_profile.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    semester_id = db.Column(
        db.Integer,
        db.ForeignKey("semesters.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    subject_id = db.Column(
        db.Integer,
        db.ForeignKey("subjects.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    subject_code = db.Column(db.String(32), nullable=False, index=True)
    subject_name = db.Column(db.String(160), nullable=False)
    course = db.Column(db.String(120), nullable=False, default="B.Tech CSE")
    semester = db.Column(db.Integer, nullable=False, default=3)
    unit_number = db.Column(db.Integer, nullable=False)
    unit_title = db.Column(db.String(200), nullable=False)
    chapters_json = db.Column(db.Text, nullable=False, default="[]")
    topics_json = db.Column(db.Text, nullable=False, default="[]")
    completed_topics_json = db.Column(db.Text, nullable=False, default="[]")
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    def to_dict(self) -> dict:
        import json

        try:
            topics = json.loads(self.topics_json or "[]")
        except json.JSONDecodeError:
            topics = []
        try:
            completed = json.loads(self.completed_topics_json or "[]")
        except json.JSONDecodeError:
            completed = []
        try:
            chapters = json.loads(self.chapters_json or "[]")
        except json.JSONDecodeError:
            chapters = []
        if not chapters and topics:
            chapters = [{"chapter": self.unit_title, "topics": topics}]
        return {
            "id": self.id,
            "user_id": self.user_id,
            "semester_id": self.semester_id,
            "subject_id": self.subject_id,
            "subject_code": self.subject_code,
            "subject_name": self.subject_name,
            "course": self.course,
            "semester": self.semester,
            "unit_number": self.unit_number,
            "unit_title": self.unit_title,
            "chapters": chapters,
            "topics": topics,
            "completed_topics": completed,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }
