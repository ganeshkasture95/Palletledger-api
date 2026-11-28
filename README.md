# PalletLedger — API

Django REST Framework API for **PalletLedger**, a warehouse management system (take-home assessment). The primary documentation (design, AI usage, test results) lives in the UI repository's README.

> **Status:** starter scaffold. Setup steps below are final; features are in progress.

## Requirements

- Python **3.12** (3.11 also supported)
- SQLite (bundled with Python) for local runs; PostgreSQL when hosted

## Setup

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate    macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # optional: loaded automatically; real env vars take priority
python manage.py migrate --noinput
python manage.py runserver 127.0.0.1:8000 --noreload
```

Readiness check: `GET /health/` returns `{"status": "ok"}` without authentication.

## Environment variables

| Variable | Purpose | Default |
|---|---|---|
| `SQLITE_PATH` | SQLite database file (local/evaluation) | `./db.sqlite3` |
| `DATABASE_URL` | PostgreSQL URL; when set, the app runs in production mode | unset |
| `DJANGO_SECRET_KEY` | Required in production | dev-only fallback locally |
| `DJANGO_DEBUG` | `1` enables debug + browsable API | `0` |
| `DJANGO_ALLOWED_HOSTS` | Comma-separated hosts | `127.0.0.1,localhost` |
| `CORS_ALLOWED_ORIGINS` | Comma-separated UI origins | `http://127.0.0.1:5173,http://localhost:5173` |
| `EVAL_*_USERNAME` / `EVAL_*_PASSWORD` | Demo accounts for ADMIN, AUDITOR, TECHNICIAN | unset |
| `LOGIN_THROTTLE_RATE` | Login attempts allowed per client IP | `30/min` |

## Scaffolding attribution

Created with `django-admin startproject` / `startapp` (Django 5.2). Everything else is written for this assessment.
