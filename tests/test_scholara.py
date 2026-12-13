"""Comprehensive test suite for Vidyanta academic assistant platform."""

import io
import time
from types import SimpleNamespace
import pytest
from app import create_app
from config import TestConfig
from models import (
    AIConversation,
    AppSettings,
    PYQ,
    Semester,
    SourcePaper,
    StudentProfile,
    Subject,
    SyllabusUnit,
    Task,
    db,
)
from services.migrations import _remove_legacy_seed_semesters


SAMPLE_AKTU_BCS301_TEXT = """Printed Page: 1 of 3
Subject Code: BCS301
0Roll No: 0 0 0 0 0 0 0 0 0 0 0 0 0
BTECH
(SEM III) THEORY EXAMINATION 2025-26
DATA STRUCTURE
TIME: 3 HRS M.MARKS: 70
Note: Attempt all Sections. In case of any missing data; choose suitably.
SECTION A
1. Attempt all questions in brief. 2 x 07 = 14
Q no. Question CO Level
a. What is data structure? Give the classification of data structure in brief.
1 K4
b. What is the difference between array implementation and linked list implementation?
1 K3
c. What do you understand by polish notion?
2 K4
d. Write the difference between stack and Queue in Data Structure.
3 K3
e. Explain the term Complete Binary Tree.
4 K4
f. What do you mean by recursion? Discuss advantages and disadvantages of recursion.
4 K5
g. Define the Minimum spanning tree.
5 K4
SECTION B
2. Attempt any three of the following: 07 x 3 = 07
a. What do you mean by complexity? Describe the asymptotic notation with a suitable diagram.
1 K4
b. Write an algorithm for converting infix expression into postfix expression. Trace Q: A + ( B * C - ( D / E ^ F) * G ) * H.
2 K4
c. Write the algorithm of Insertion sort & sort 70, 17, 30, 80, 55, 1, 29, 67, 15.
3 K3
d. What do you mean by Binary Search Tree? Construct a Binary Search Tree for 10, 12, 5, 4, 20, 8, 7, 15 and 13.
4 K4
e. Explain linear probing and quadratic probing in hashing with examples.
5 K5
SECTION C
3. Attempt any one part of the following: 07 x 1 = 07
a. Discuss doubly linked list. Write an algorithm to insert a node after a given node in a singly linked list.
1 K4
b. Suppose a three-dimensional array A is declared using A[1:10, -5:5, -10:5). Explain Row major and Column Major Order.
1 K4
4. Attempt any one part of the following: 07 x 1 = 07
a. Write an algorithm for finding a solution to the Tower of Hanoi problem with 4 disks.
2 K3
b. Write a C program to implement a stack using a single linked list.
2 K4
5. Attempt any one part of the following: 07 x 1 = 07
a. What is Hashing? Explain division method and collision resolution strategies.
3 K4
b. Write an algorithm for Heap Sort and sort: 18, 25, 45, 34, 36, 51, 43, and 24.
3 K4
6. Attempt any one part of the following: 07 x 1 = 07
a. Write Short notes of following (a) Binary Search Trees (b) Complete Binary Tree (c) Extended Binary Tree
4 K3
b. Insert the following sequence into an AVL tree: 71, 41, 91, 56, 60, 30, 40, 80, 50, 55
4 K4
7. Attempt any one part of the following: 07 x 1 = 07
a. Use Prim's Algorithm to compute MST for the given weighted graph.
5 K4
b. Write and explain the Floyd Warshall algorithm to find the all-pair shortest path.
5 K5
"""


def _register_and_login(client, email="vivek@aktu.ac.in", name="Vivek Yadav", college="GCET"):
    return client.post(
        "/api/auth/register",
        json={
            "display_name": name,
            "email": email,
            "password": "password123",
            "college_name": college,
            "course": "B.Tech CSE",
            "semester": 3,
        },
    )


def _enter_guest(client, course="B.Tech CSE", semester_number=3):
    catalog = client.get("/api/courses").get_json()["courses"]
    configured_course = next(item for item in catalog if item["course"] == course)
    semester = next(
        item for item in configured_course["semesters"]
        if item["semester_number"] == semester_number
    )
    return client.post(
        "/api/auth/guest",
        json={"course": course, "semester_id": semester["id"]},
    )


def _import_sample_bcs301(client, year=2025, paper_code="QP26DP1_290"):
    preview = client.post(
        "/api/pyqs/parse-preview",
        json={"raw_text": SAMPLE_AKTU_BCS301_TEXT, "filename": "BCS301_2025.txt"},
    ).get_json()
    return client.post(
        "/api/pyqs/import",
        json={
            "university": "AKTU",
            "course": "B.Tech CSE",
            "semester": preview["detected_meta"]["semester"] or 3,
            "year": year,
            "subject_code": preview["detected_meta"]["subject_code"] or "BCS301",
            "subject_name": preview["detected_meta"]["subject_name"] or "Data Structure",
            "paper_code": paper_code,
            "source_filename": "BCS301_2025.txt",
            "raw_text": preview["raw_text"],
            "questions": preview["parsed_questions"],
        },
    )


@pytest.fixture()
def app():
    test_app = create_app(TestConfig)
    with test_app.app_context():
        db.session.add(
            Semester(
                semester_number=3,
                name="Semester 3",
                course="B.Tech CSE",
                academic_year="2025-26",
                status="active",
                is_default=True,
            )
        )
        db.session.commit()
    yield test_app


@pytest.fixture()
def client(app):
    return app.test_client()


def test_fresh_database_has_no_preloaded_semesters():
    test_app = create_app(TestConfig)
    with test_app.app_context():
        assert Semester.query.count() == 0
    response = test_app.test_client().get("/api/courses")
    assert response.status_code == 200
    assert response.get_json()["courses"] == []

    client = test_app.test_client()
    assert client.post("/api/admin/login", json={"password": test_app.config["ADMIN_PASSWORD"]}).status_code == 200
    missing_course = client.post(
        "/api/admin/semesters",
        json={"semester_number": 1, "academic_year": "2026-27"},
    )
    assert missing_course.status_code == 400
    missing_year = client.post(
        "/api/admin/semesters",
        json={"semester_number": 1, "course": "B.Tech Computer Science"},
    )
    assert missing_year.status_code == 400
    created = client.post(
        "/api/admin/semesters",
        json={
            "semester_number": 1,
            "name": "Semester 1",
            "course": "B.Tech Computer Science",
            "academic_year": "2026-27",
        },
    )
    assert created.status_code == 201
    assert client.get("/api/courses").get_json()["courses"][0]["course"] == "B.Tech Computer Science"


def test_empty_legacy_seed_batch_is_removed_on_upgrade():
    test_app = create_app(TestConfig)
    with test_app.app_context():
        AppSettings.query.filter_by(
            key="migration_removed_legacy_semester_seed_v1"
        ).delete()
        db.session.add_all(
            [
                Semester(
                    semester_number=number,
                    name=f"Semester {number}",
                    course="B.Tech CSE",
                    academic_year="2025-26",
                    status="active",
                    is_default=(number == 3),
                )
                for number in range(1, 9)
            ]
        )
        db.session.commit()

        _remove_legacy_seed_semesters()

        assert Semester.query.count() == 0


def test_index_clean_ui_and_auth_gate_required(client):
    """Platform blocks unauthenticated API access and serves clean Vidyanta UI with auth gate."""
    resp = client.get("/")
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert "VIDYANTA" not in html
    assert "विद्यान्ता" in html
    assert "auth-gate" in html
    assert "btn-enter-guest" in html
    assert 'id="gate-guest-course"' in html
    assert 'id="gate-guest-sem"' in html
    assert "not saved in the database" not in html.lower()
    assert "Guest Mode (Temporary)" not in html
    assert "Syllabus &amp; Units" in html
    assert "Smart Calendar" in html
    assert "Weekly Calendar" in html
    assert "Add Task on Date" in html
    assert "Smart Timetable Generator" not in html
    assert "Enrolled Subjects" not in html
    assert "Frequently Tested Topics" not in html
    assert "Today&#39;s Study Plan" not in html
    assert "Today's Study Plan" not in html
    assert 'id="up-raw-text"' not in html
    assert 'id="up-university"' not in html
    assert '<option value="gemini-2.5-pro">' not in html

    # Unauthenticated API routes must return 401
    assert client.get("/api/pyqs").status_code == 401
    assert client.get("/api/tasks").status_code == 401
    assert client.post("/api/papers/generate", json={"subject_code": "BCS301"}).status_code == 401
    assert client.post("/api/ai/ask", json={"prompt": "Hello"}).status_code == 401


def test_guest_mode_temporary_does_not_save_to_database(client, app):
    """Guest Mode works end-to-end without writing any records to SQLite."""
    assert client.post("/api/auth/guest", json={}).status_code == 400
    cse_catalog = client.get("/api/courses").get_json()["courses"]
    cse_semester_id = next(
        semester["id"]
        for course in cse_catalog
        if course["course"] == "B.Tech CSE"
        for semester in course["semesters"]
        if semester["semester_number"] == 3
    )
    assert client.post(
        "/api/auth/guest",
        json={"course": "B.Tech ECE", "semester_id": cse_semester_id},
    ).status_code == 400
    g = _enter_guest(client)
    assert g.status_code == 200
    assert g.get_json()["guest_mode"] is True
    assert "B.Tech CSE" in g.get_json()["message"]

    # Guest imports paper, creates task, generates timetable & 70-mark mock paper
    imp = _import_sample_bcs301(client)
    assert imp.status_code == 201
    assert client.get("/api/pyqs").get_json()["total"] == 22

    t_resp = client.post("/api/tasks", json={"title": "Temp Guest Task", "priority": "high"})
    assert t_resp.status_code == 201

    gen = client.post("/api/papers/generate", json={"subject_code": "BCS301", "pattern": "aktu_70"})
    assert gen.status_code == 200
    assert gen.get_json()["total_marks"] == 70

    # Verify ZERO rows were saved in SQLite!
    with app.app_context():
        assert PYQ.query.count() == 0
        assert SourcePaper.query.count() == 0
        assert Subject.query.count() == 0
        assert Task.query.count() == 0
        assert StudentProfile.query.count() == 0


def test_admin_shared_pyq_and_syllabus_are_visible_to_guests_and_users(client, app):
    with app.app_context():
        semester = Semester.query.filter_by(
            course="B.Tech CSE", semester_number=3, status="active"
        ).first()
        assert semester is not None
        semester_id = semester.id

    _enter_guest(client)
    assert client.post("/api/admin/shared-pyqs", json={}).status_code == 401
    assert client.post("/api/admin/login", json={"password": app.config["ADMIN_PASSWORD"]}).status_code == 200
    pyq_upload = client.post(
        "/api/admin/shared-pyqs",
        json={
            "semester_id": semester_id,
            "year": 2025,
            "subject_code": "BCS301",
            "subject_name": "Data Structure",
            "filename": "BCS301_shared.txt",
            "raw_text": SAMPLE_AKTU_BCS301_TEXT,
        },
    )
    assert pyq_upload.status_code == 201
    assert pyq_upload.get_json()["imported_count"] > 0

    syllabus_upload = client.post(
        "/api/admin/shared-syllabus",
        json={
            "semester_id": semester_id,
            "subject_code": "BCS301",
            "subject_name": "Data Structure",
            "raw_text": "Subject Code: BCS301\nUnit 1: Introduction - Arrays, Complexity\nUnit 2: Trees - Binary Search Tree, AVL Tree",
        },
    )
    assert syllabus_upload.status_code == 201

    guest_pyqs = client.get("/api/pyqs").get_json()
    assert guest_pyqs["total"] > 0
    assert guest_pyqs["pyqs"][0]["id"] < 0
    shared_papers = client.get("/api/pyqs/papers").get_json()["papers"]
    shared_paper = next(paper for paper in shared_papers if paper["id"] < 0)
    assert client.get(f"/api/pyqs/papers/{shared_paper['id']}/questions").status_code == 200
    assert client.post(f"/api/pyqs/{guest_pyqs['pyqs'][0]['id']}/bookmark", json={"action": "save"}).status_code == 200
    generated = client.post(
        "/api/papers/generate",
        json={"subject_code": "BCS301", "pattern": "aktu_70"},
    )
    assert generated.status_code == 200
    assert generated.get_json()["total_marks"] == 70
    guest_syllabus = client.get("/api/syllabus").get_json()
    assert guest_syllabus["total_units"] == 2
    unit_id = guest_syllabus["subjects"][0]["units"][0]["id"]
    assert client.post(f"/api/syllabus/units/{unit_id}/toggle-all", json={"completed": True}).status_code == 403

    client.post("/api/admin/logout")
    client.post("/api/auth/logout")
    assert _register_and_login(client).status_code == 201
    user_pyqs = client.get("/api/pyqs").get_json()
    assert user_pyqs["total"] > 0
    assert any(q["user_id"] is None for q in user_pyqs["pyqs"])
    user_syllabus = client.get("/api/syllabus").get_json()
    assert user_syllabus["total_units"] == 2
    shared_unit_id = user_syllabus["subjects"][0]["units"][0]["id"]
    assert client.post(
        f"/api/syllabus/units/{shared_unit_id}/toggle-all",
        json={"completed": True},
    ).status_code == 403

    with app.app_context():
        assert PYQ.query.filter_by(user_id=None).count() > 0
        assert SyllabusUnit.query.filter_by(user_id=None).count() == 2


def test_admin_configured_courses_and_shared_papers_are_course_scoped(client, app):
    catalog = client.get("/api/courses").get_json()["courses"]
    cse_course = next(course for course in catalog if course["course"] == "B.Tech CSE")
    cse_semester = next(sem for sem in cse_course["semesters"] if sem["semester_number"] == 3)

    invalid_registration = client.post(
        "/api/auth/register",
        json={
            "display_name": "Student Example",
            "email": "student@example.com",
            "password": "password123",
            "college_name": "Example College",
            "course": "Unconfigured Program",
            "semester": 3,
        },
    )
    assert invalid_registration.status_code == 400

    client.post("/api/admin/login", json={"password": app.config["ADMIN_PASSWORD"]})
    created_semester = client.post(
        "/api/admin/semesters",
        json={
            "semester_number": 3,
            "name": "Semester 3",
            "course": "B.Tech ECE",
            "academic_year": "2025-26",
            "status": "active",
        },
    )
    assert created_semester.status_code == 201
    ece_semester_id = created_semester.get_json()["semester"]["id"]

    for semester_id in (cse_semester["id"], ece_semester_id):
        uploaded = client.post(
            "/api/admin/shared-pyqs",
            json={
                "semester_id": semester_id,
                "year": 2025,
                "subject_code": "BCS301",
                "subject_name": "Data Structure",
                "filename": "BCS301_2025.txt",
                "raw_text": SAMPLE_AKTU_BCS301_TEXT,
            },
        )
        assert uploaded.status_code == 201

    assert any(course["course"] == "B.Tech ECE" for course in client.get("/api/courses").get_json()["courses"])

    cse_registration = client.post(
        "/api/auth/register",
        json={
            "display_name": "CSE Student",
            "email": "cse@example.com",
            "password": "password123",
            "college_name": "Example College",
            "course": "B.Tech CSE",
            "semester_id": cse_semester["id"],
            "semester": 3,
        },
    )
    assert cse_registration.status_code == 201
    cse_pyqs = client.get("/api/pyqs").get_json()
    assert cse_pyqs["total"] == 22
    cse_paper = client.get("/api/pyqs/papers").get_json()["papers"][0]

    client.post("/api/auth/logout")
    ece_registration = client.post(
        "/api/auth/register",
        json={
            "display_name": "ECE Student",
            "email": "ece@example.com",
            "password": "password123",
            "college_name": "Example College",
            "course": "B.Tech ECE",
            "semester_id": ece_semester_id,
            "semester": 3,
        },
    )
    assert ece_registration.status_code == 201
    ece_pyqs = client.get("/api/pyqs").get_json()
    assert ece_pyqs["total"] == 22
    assert client.get(f"/api/pyqs/papers/{cse_paper['id']}/questions").status_code == 404

    client.post("/api/auth/logout")
    guest_login = _enter_guest(client, "B.Tech ECE", 3)
    assert guest_login.status_code == 200
    assert client.get("/api/profile").get_json()["profile"]["course"] == "B.Tech ECE"
    guest_pyqs = client.get("/api/pyqs").get_json()
    assert guest_pyqs["total"] == 22

    # Exiting Guest Mode discards temporary data
    client.post("/api/auth/logout")
    assert client.get("/api/pyqs").status_code == 401


def test_registered_user_uses_own_key_only_and_guest_uses_admin_key_with_limit(client, app, monkeypatch):
    """Registered users use ONLY their own API key; Guest Mode uses Admin key (up to limit) or guest temp key."""
    import google.genai as genai_mod

    seen_keys = []

    class FakeModels:
        def generate_content(self, model, contents, config=None):
            return SimpleNamespace(text="Test AI answer")

    class FakeClient:
        def __init__(self, api_key):
            seen_keys.append(api_key)
            self.models = FakeModels()

    monkeypatch.setattr(genai_mod, "Client", FakeClient)

    # Admin sets shared API key and guest limit = 1
    client.post("/api/admin/login", json={"password": app.config["ADMIN_PASSWORD"]})
    client.put("/api/admin/ai-config", json={"api_key": "AIzaAdminSharedKey", "model": "gemini-2.5-flash"})
    client.put("/api/admin/limits", json={"admin_session_timeout_minutes": 1, "guest_ai_limit": 1})
    client.post("/api/admin/logout")

    # 1) Registered user WITHOUT personal key must NOT use Admin key and must NOT dump DB PYQs
    _register_and_login(client)
    _import_sample_bcs301(client)
    no_key_res = client.post("/api/ai/ask", json={"prompt": "hi", "subject_code": "BCS301"}).get_json()
    assert no_key_res["available"] is False
    assert "personal Gemini API key" in no_key_res["assistant_message"]["content"]
    assert no_key_res["assistant_message"]["cited_pyqs"] == []
    assert "Related Exam Questions" not in no_key_res["assistant_message"]["content"]
    assert "Referenced Exam Questions" not in no_key_res["assistant_message"]["content"]
    assert seen_keys == []

    # Registered user WITH personal key uses their own key
    client.put("/api/profile/ai-config", json={"api_key": "AIzaUserOwnKey123", "model": "gemini-2.5-flash"})
    ok_res = client.post("/api/ai/ask", json={"prompt": "Explain Stack"}).get_json()
    assert ok_res["available"] is True
    assert seen_keys[-1] == "AIzaUserOwnKey123"
    client.post("/api/auth/logout")

    # 2) Guest Mode uses Admin's shared key up to limit=1
    _enter_guest(client)
    g1 = client.post("/api/ai/ask", json={"prompt": "Explain Queue"})
    assert g1.status_code == 200
    assert g1.get_json()["available"] is True
    assert seen_keys[-1] == "AIzaAdminSharedKey"

    # Second question hits guest_ai_limit=1
    g2 = client.post("/api/ai/ask", json={"prompt": "Explain Tree"})
    assert g2.status_code == 429

    # Guest sets their own temporary key -> works with their key
    client.put("/api/profile/ai-config", json={"api_key": "AIzaGuestOwnTempKey", "model": "gemini-2.5-flash"})
    g3 = client.post("/api/ai/ask", json={"prompt": "Explain Graph"})
    assert g3.status_code == 200
    assert g3.get_json()["available"] is True
    assert seen_keys[-1] == "AIzaGuestOwnTempKey"

    # Zero guest conversations persisted in SQLite (only registered user's 2 chats)
    with app.app_context():
        convs = AIConversation.query.all()
        assert len(convs) == 2
        assert {c.title for c in convs} == {"hi", "Explain Stack"}


def test_admin_session_expires_after_1_minute_and_is_configurable(client, app, monkeypatch):
    """Admin session defaults to 1-minute expiry and rejects expired sessions."""
    fake_now = [1000.0]
    import routes.admin_routes as adm_mod

    monkeypatch.setattr(adm_mod.time, "time", lambda: fake_now[0])

    client.post("/api/admin/login", json={"password": app.config["ADMIN_PASSWORD"]})
    st1 = client.get("/api/admin/status").get_json()
    assert st1["is_admin"] is True
    assert st1["limits"]["admin_session_timeout_minutes"] == 1

    # Advance 65 seconds (> 1 minute) -> session expires
    fake_now[0] += 65.0
    st2 = client.get("/api/admin/status").get_json()
    assert st2["is_admin"] is False
    assert st2["expired"] is True
    assert client.post("/api/admin/reset", json={"scope": "all"}).status_code == 401

    # Unlock again and change timeout to 10 minutes
    client.post("/api/admin/login", json={"password": app.config["ADMIN_PASSWORD"]})
    client.put("/api/admin/limits", json={"admin_session_timeout_minutes": 10})
    fake_now[0] += 120.0  # 2 minutes later -> still valid!
    assert client.get("/api/admin/status").get_json()["is_admin"] is True


def test_api_security_headers_and_cross_origin_mutations(client, app):
    """Private APIs are not cached and cross-origin state changes are rejected."""
    page = client.get("/")
    assert page.headers["X-Content-Type-Options"] == "nosniff"
    assert page.headers["X-Frame-Options"] == "DENY"
    assert "frame-ancestors 'none'" in page.headers["Content-Security-Policy"]

    health = client.get("/api/health")
    assert "no-store" in health.headers["Cache-Control"]
    assert health.headers["Pragma"] == "no-cache"

    blocked = client.post(
        "/api/auth/login",
        json={"email": "test@example.com", "password": "secret"},
        headers={"Origin": "https://evil.example"},
    )
    assert blocked.status_code == 403


def test_user_and_admin_update_name_password_and_delete_user(client, app):
    """Users can update profile & password; Admin can edit user name/password, reset, and delete specific user."""
    reg = _register_and_login(client, email="target@aktu.ac.in", name="Old Name")
    uid = reg.get_json()["user"]["id"]

    # User updates own password
    pw_res = client.put("/api/profile/password", json={"current_password": "password123", "new_password": "userpass456"})
    assert pw_res.status_code == 200
    client.post("/api/auth/logout")

    # Old password fails, new password succeeds
    assert client.post("/api/auth/login", json={"email": "target@aktu.ac.in", "password": "password123"}).status_code == 401
    assert client.post("/api/auth/login", json={"email": "target@aktu.ac.in", "password": "userpass456"}).status_code == 200
    client.post("/api/auth/logout")

    # Admin updates user's name & resets password
    client.post("/api/admin/login", json={"password": app.config["ADMIN_PASSWORD"]})
    adm_upd = client.put(
        f"/api/admin/users/{uid}",
        json={"display_name": "Updated Name", "semester": 6, "new_password": "adminset789"},
    )
    assert adm_upd.status_code == 200
    assert adm_upd.get_json()["user"]["display_name"] == "Updated Name"
    assert adm_upd.get_json()["user"]["semester"] == 6

    # Login with admin-set password succeeds
    assert client.post("/api/auth/login", json={"email": "target@aktu.ac.in", "password": "adminset789"}).status_code == 200

    # Admin deletes that specific user
    del_res = client.delete(f"/api/admin/users/{uid}")
    assert del_res.status_code == 200
    assert client.post("/api/auth/login", json={"email": "target@aktu.ac.in", "password": "adminset789"}).status_code == 401


def test_html_error_page_for_unknown_routes_and_json_for_api(client):
    """Unknown browser URLs like /hh return an HTML 404 page; unknown /api/* URLs return JSON."""
    page_resp = client.get("/hh")
    assert page_resp.status_code == 404
    assert "text/html" in page_resp.content_type
    assert "Page Not Found" in page_resp.get_data(as_text=True)

    api_resp = client.get("/api/does-not-exist")
    assert api_resp.status_code == 404
    assert api_resp.get_json()["error"] == "Requested resource not found."


def test_bilingual_parser_cleanup_and_tfidf_repeated_analysis(client):
    """Bilingual Hindi fragments, repeated page titles, and CO tags are stripped; TF-IDF clusters reworded PYQs."""
    _register_and_login(client)

    paper_2025 = """Subject Code: BCS301
BTECH
(SEM III) THEORY EXAMINATION 2025-26
DATA STRUCTURE
TIME: 3 HRS M.MARKS: 70
SECTION A
1. Attempt all questions in brief. 2 x 07 = 14
a. What do you mean by recursion? Discuss advantages and disadvantages of recursion.
ररकशान (Recursion) से आप क्या समझते हैं?
4 K5
b. Explain the concept of NonLinear data structures with the help of example. CO4
(SEM III) THEORY EXAMINATION 2025-26
DATA STRUCTURE
TIME: 3 HRS M.MARKS: 70
SECTION B
2. Attempt any three of the following: 07 x 3 = 21
a. Write an algorithm for converting infix expression into postfix expression. Trace Q: A + B * C
2 K4
b. Insert the following sequence of elements into an AVL tree, starting with empty tree 71, 41, 91, 56, 60
4 K4
"""
    paper_2024 = """Subject Code: BCS301
BTECH
(SEM III) THEORY EXAMINATION 2024-25
DATA STRUCTURE
TIME: 3 HRS M.MARKS: 70
SECTION B
2. Attempt any three of the following: 07 x 3 = 21
a. Convert infix expression to postfix form using stack: (A + B) * C - D
2 K4
b. Construct an AVL tree by inserting keys: 14, 17, 11, 7, 53, 4, 13, 12 and explain rotations.
4 K4
"""

    for yr, raw in ((2025, paper_2025), (2024, paper_2024)):
        prev = client.post("/api/pyqs/parse-preview", json={"raw_text": raw}).get_json()
        texts = [q["question_text"] for q in prev["parsed_questions"]]
        assert all("DATA STRUCTURE" not in t for t in texts)
        assert all("CO4" not in t for t in texts)
        assert all("(Recursion)" not in t for t in texts)
        client.post(
            "/api/pyqs/import",
            json={
                "subject_code": "BCS301",
                "subject_name": "Data Structure",
                "semester": 3,
                "year": yr,
                "questions": prev["parsed_questions"],
            },
        )

    rep = client.get("/api/pyqs/repeated?subject_code=BCS301&repeated_only=true").get_json()["repeated_topics"]
    assert len(rep) == 2
    assert all(item["frequency"] == 2 for item in rep)
    assert all(item["similarity_percent"] >= 50 for item in rep)
    assert all(len(item["variants"]) == 2 for item in rep)

    # Paper Generator custom type & year filter
    gen = client.post(
        "/api/papers/generate",
        json={
            "subject_code": "BCS301",
            "pattern": "custom",
            "section_counts": {"A": 0, "B": 2, "C": 0},
            "section_marks": {"A": 2, "B": 7, "C": 7},
            "question_types": ["Algorithm", "Numerical"],
            "year": 2024,
        },
    )
    assert gen.status_code == 200
    assert gen.get_json()["total_marks"] == 14


def test_course_wise_interactive_syllabus_upload_and_topic_sync(client, app):
    """Course-wise syllabus upload parses units/topics and toggling topics updates Subject readiness %."""
    _register_and_login(client)

    syl_text = """Subject Code: BCS301
Unit 1: Introduction - Asymptotic Notations, Time and Space Complexity, Sparse Matrix
Unit 2: Stacks & Queues - Array Stack, Infix to Postfix, Recursion, Circular Queue
Unit 3: Trees - Binary Search Tree, AVL Tree Rotations, B-Tree
"""
    prev = client.post("/api/syllabus/parse-preview", json={"raw_text": syl_text})
    assert prev.status_code == 200
    units = prev.get_json()["units"]
    assert len(units) == 3

    imp = client.post(
        "/api/syllabus/import",
        json={
            "course": "B.Tech CSE",
            "semester": 3,
            "subject_code": "BCS301",
            "subject_name": "Data Structure",
            "units": units,
        },
    )
    assert imp.status_code == 201

    syl = client.get("/api/syllabus?course=B.Tech+CSE").get_json()
    assert syl["courses"] == ["B.Tech CSE"]
    u1 = syl["subjects"][0]["units"][0]
    first_topic = u1["topics"][0]

    tog = client.post(f"/api/syllabus/units/{u1['id']}/toggle-topic", json={"topic": first_topic})
    assert tog.status_code == 200
    assert first_topic in tog.get_json()["unit"]["completed_topics"]

    with app.app_context():
        subj = Subject.query.filter_by(code="BCS301").first()
        assert subj.preparation_percent > 0


def test_syllabus_restricted_for_guest_and_parses_roman_chapters(client):
    """Guest can view shared syllabi; syllabus editing is restricted and parser handles Roman-numeral chapters."""
    _enter_guest(client)
    assert client.get("/api/syllabus").status_code == 200
    assert client.post("/api/syllabus/parse-preview", json={"raw_text": "Unit 1: Arrays"}).status_code == 403
    client.post("/api/auth/logout")

    aktu_syllabus = """
SYLLABUS
BCS301                                                                DATA STRUCTURE
CO 1 Describe arrays. K1
DETAILED SYLLABUS
Unit Topic Proposed Lecture
I
Introduction: Basic Terminology, Built in Data Types in C. Algorithm, Time and Space Complexity
Arrays: Row Major Order, and Column Major Order
08
II
Stacks: Push & Pop, Infix to Postfix
Queues: Circular queues, Priority Queue
08
III
Searching: Binary Search, Hashing. Sorting: Quick Sort, Merge Sort
08
IV
Trees: Binary Search Tree, AVL Tree
08
V
Graphs: Depth First Search, Minimum Cost Spanning Trees: Prims and Kruskal
08
Text books:
1. Tenenbaum
"""
    _register_and_login(client, email="syl@aktu.ac.in")
    res = client.post("/api/syllabus/parse-preview", json={"raw_text": aktu_syllabus})
    assert res.status_code == 200
    body = res.get_json()
    assert body["analyzed_by"] == "Structured Chapter Parser"
    assert body["detected_meta"]["subject_code"] == "BCS301"
    assert body["detected_meta"]["subject_name"] == "Data Structure"
    assert body["detected_meta"]["semester"] == 3
    assert len(body["units"]) == 5
    u1_chapters = [c["chapter"] for c in body["units"][0]["chapters"]]
    assert u1_chapters == ["Introduction", "Arrays"]
    assert "Built in Data Types in C" in body["units"][0]["topics"]
    assert "Algorithm" in body["units"][0]["topics"]
    assert "Column Major Order" in body["units"][0]["topics"]

    # Import & test Tick All endpoint
    imp = client.post(
        "/api/syllabus/import",
        json={
            "course": "B.Tech CSE",
            "semester": 3,
            "subject_code": "BCS301",
            "subject_name": "Data Structure",
            "units": body["units"],
        },
    )
    assert imp.status_code == 201
    syl = client.get("/api/syllabus").get_json()
    u1_id = syl["subjects"][0]["units"][0]["id"]
    tick_res = client.post(f"/api/syllabus/units/{u1_id}/toggle-all", json={"completed": True})
    assert tick_res.status_code == 200
    assert len(tick_res.get_json()["unit"]["completed_topics"]) == len(body["units"][0]["topics"])


def test_co_based_aktu_70_paper_generation_and_marks_co_parsing(client):
    """CO-based AKTU 70-mark generation maps Sec A across all 5 COs, Sec B 2a..2e -> CO1..5, and Sec C Q3..7 -> CO1..5."""
    _register_and_login(client, email="co70@aktu.ac.in")
    imp = _import_sample_bcs301(client)
    assert imp.status_code == 201

    gen = client.post("/api/papers/generate", json={"subject_code": "BCS301", "pattern": "aktu_70"})
    assert gen.status_code == 200
    paper = gen.get_json()
    assert paper["total_marks"] == 70

    sec_a, sec_b, sec_c = paper["sections"]
    assert len(sec_a["questions"]) == 7
    assert {q["unit"] for q in sec_a["questions"]} == {1, 2, 3, 4, 5}
    assert all(q["marks"] == 2 for q in sec_a["questions"])

    assert len(sec_b["questions"]) == 5
    assert [q["unit"] for q in sec_b["questions"]] == [1, 2, 3, 4, 5]
    assert all(q["marks"] == 7 for q in sec_b["questions"])

    assert len(sec_c["groups"]) == 5
    for idx, grp in enumerate(sec_c["groups"], start=1):
        assert len(grp["parts"]) == 2
        assert all(p["unit"] == idx for p in grp["parts"])
        assert all(p["marks"] == 7 for p in grp["parts"])

    # Also verify 2023 Marks|CO style parsing never leaks trailing digits into question text
    raw_2023 = """Subject Code: BAS301
BTECH
(SEM III) THEORY EXAMINATION 2023-24
TECHNICAL COMMUNICATION
TIME: 3HRS M.MARKS: 70
SECTION A
1. Attempt all questions in brief. 2 x 7 = 14
a. State four essential purpose of communication in life. 2 1
g. Differentiate between webinar, webcast and podcast. 2 5
SECTION B
2. Attempt any three of the following: 7 x 3 = 21
a. Analyze communication flows in an organization.
7 1
e. Explain Swami Vivekanand 5-self theory of personality development.
7 5
"""
    prev = client.post("/api/pyqs/parse-preview", json={"raw_text": raw_2023}).get_json()
    qs = prev["parsed_questions"]
    assert len(qs) == 4
    assert qs[0]["marks"] == 2 and qs[0]["unit"] == 1 and qs[0]["question_text"].endswith("life.")
    assert qs[1]["marks"] == 2 and qs[1]["unit"] == 5 and qs[1]["question_text"].endswith("podcast.")
    assert qs[2]["marks"] == 7 and qs[2]["unit"] == 1 and qs[2]["question_text"].endswith("organization.")
    assert qs[3]["marks"] == 7 and qs[3]["unit"] == 5 and qs[3]["question_text"].endswith("development.")
