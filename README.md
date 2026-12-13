# विद्यान्ता — Offline-First Academic Assistant Platform

**विद्यान्ता** is a local-first academic assistant web application tailored for B.Tech CSE / AKTU students. Built strictly with **Python (Flask), SQLite, HTML5, CSS3, Vanilla JavaScript, and the official Google GenAI Python SDK (`google-genai`)**, it runs **100% offline** on your machine with zero external CSS/JS/font/chart CDNs.

---

## Features

- **Dashboard**: Live KPIs (Verified PYQs, Enrolled Subjects, Pending Tasks, Today's Study Sessions), Today's Study Plan with quick timetable generation, one-click AI Exam Prep prompts, and Priority Tasks checklist.
- **PYQ Explorer & `.txt` Old Paper Upload**:
  - Upload `.txt` university question papers (or paste plain text), preview/edit parsed Section, Unit, Marks, Type, and Question Text, then save into local SQLite (`source_papers` & `pyqs`).
  - Admins can publish `.pdf` / `.txt` question papers and syllabi to one configured course and semester; registered students and guests choose from admin-created course options, and uploads stay within that course/semester.
  - Includes downloadable sample `.txt` template and `sample_papers/KCS401_2023.txt`.
  - Filter by Subject, Year, Unit (1–5), Marks (2/7/10), Question Type, Keyword, Repeated Only, Bookmarked Only, and Year-wise grouping.
  - Automatic cross-year repetition clustering (`Asked 3×: 2023, 2022, 2020`), private revision notes, and practice status (`Practiced`, `Revised`, `Confident`).
- **Random / Mock Question Paper Generator**:
  - Assemble realistic AKTU 70-Mark (`7×2M`, `3×7M`, `5×7M`), Mid-Term 30-Mark, or Custom mock papers strictly from SQLite PYQs with zero duplicate concepts.
  - Toggle source PYQ citations for exam simulation, save to history, export as `.txt`, print/save as PDF (`@media print`), or generate an online AI Answer Key per question.
- **AI Doubt Solver (Google GenAI SDK + SQLite History)**:
  - Persistent local chat history with 5 Answer Modes (`Simple Explanation`, `2-Mark Answer`, `7-Mark Answer`, `C & Python Code`, `Exam Prep Coach`).
  - Automatically retrieves and cites relevant verified PYQs from SQLite.
  - Works gracefully offline when `GEMINI_API_KEY` is unset or internet is unavailable.
- **Smart Study Timetable**:
  - Deterministic priority-weighted scheduling (`45%` exam countdown urgency + `35%` syllabus gap + `20%` difficulty), enrolled subjects CRUD, manual session CRUD, Daily & Weekly views.
- **To-Do List & Progress Analytics**:
  - Task CRUD with priority/status filters and self-hosted HTML5 Canvas & SVG charts (subject readiness, weekly study hours, PYQ mastery, and task completion).

---

## Project Structure

```text
scholara/
├── app.py
├── config.py
├── models.py
├── seed_data.py
├── requirements.txt
├── .env.example
├── README.md
├── routes/
│   ├── auth_routes.py
│   ├── pyq_routes.py
│   ├── paper_generator_routes.py
│   ├── ai_routes.py
│   ├── timetable_routes.py
│   ├── task_routes.py
│   └── analytics_routes.py
├── services/
│   ├── txt_parser_service.py
│   ├── pyq_analysis_service.py
│   ├── paper_generator_service.py
│   ├── timetable_service.py
│   └── ai_service.py
├── templates/
│   └── index.html
├── static/
│   ├── style.css
│   ├── app.js
│   └── charts.js
├── sample_papers/
│   └── KCS401_2023.txt
├── tests/
│   └── test_scholara.py
└── instance/
    └── scholara.db   (auto-created on first startup)
```

---

## Quick Start (100% Local)

### Windows (PowerShell)

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
python app.py
```

### macOS / Linux

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python app.py
```

Open **http://127.0.0.1:5000** in your browser.

> **Optional AI Setup**: To enable live Gemini answers in **AI Doubt Solver**, set `GEMINI_API_KEY=...` inside `.env`. Leave it blank to run the app completely offline.

### Initial Admin Setup

A fresh database starts with no courses or semesters. Open `/admin`, unlock the admin console, then add each course and semester in **Semester Management**. Only courses and semesters created there are offered during student registration.

## Production with Gunicorn (Linux)

Gunicorn is configured for one worker with four request threads. The single worker is intentional: guest workspaces are in-memory and the application uses SQLite.

1. Install dependencies and create production secrets:

   ```bash
   source .venv/bin/activate
   pip install -r requirements.txt
   cp .env.example .env
   python -c 'import secrets; print(secrets.token_hex(32))'
   ```

2. Edit `.env` and set `APP_ENV=production`, `SECRET_KEY` to the generated value, a unique strong `ADMIN_PASSWORD`, and `SESSION_COOKIE_SECURE=true` when serving through HTTPS. Keep `.env` private and outside version control.

3. Run Gunicorn from the project directory:

   ```bash
   gunicorn -c gunicorn.conf.py app:app
   ```

   Gunicorn listens on `0.0.0.0:5000` by default so cloud platforms can reach it. Set `PORT` to change the bind port and `GUNICORN_THREADS` to change the thread count.

For development only, `python app.py` continues to run Flask's built-in server.

## Deploying to Render

The repository includes a `render.yaml` Blueprint for deploying this app as a Render web service. In Render, create a new Blueprint and connect this repository. During setup, provide a unique, strong `ADMIN_PASSWORD`; `SECRET_KEY` is generated by the Blueprint. You can also provide `GEMINI_API_KEY` to enable Gemini answers, or leave AI unconfigured. The start command imports `app:app` directly from `app.py`.

The Blueprint uses a paid Starter web service with a 1 GB persistent disk mounted at `instance/`. This is required because Render's default filesystem is ephemeral and this app stores its SQLite database and uploaded favicon there. Keep the service to one instance and one Gunicorn worker; this app's SQLite migrations and in-memory guest workspaces are not configured for multiple instances or PostgreSQL.

After deployment, open `/admin` and configure courses and semesters. Back up the persistent disk regularly; it contains the app's user data.

---

## Running Automated Tests

```bash
pytest -v
```
