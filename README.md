# PalletLedger — API

Django REST Framework API for **PalletLedger**, a warehouse management system (take-home assessment). The primary documentation (design, AI usage, test results) lives in the UI repository's README.

> **Status:** starter scaffold. Setup steps below are final; features are in progress.

## Requirements

- Python **3.12** (tested). Django 5.2 itself supports Python 3.10-3.13; other versions are untested
- SQLite (bundled with Python) for local runs; PostgreSQL when hosted

## Setup

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate    macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # optional: loaded automatically; real env vars take priority
python manage.py migrate --noinput
python manage.py seed_demo  # demo accounts, shuttle, sample history (safe to repeat)
python manage.py runserver 127.0.0.1:8000 --noreload
```

Readiness check: `GET /health/` returns `{"status": "ok"}` without authentication.

## Demo data (`seed_demo`)

`python manage.py seed_demo` is listed in `evaluation.json` and prepares a fresh database:

| What | Behaviour |
|---|---|
| Locations | The 25 cells A1–E5 come from migration `0002`. The seed only recreates missing ones |
| Shuttle | `SHUTTLE-01` (idle, 87%) created once. Existing values are left alone |
| Demo users | Read from `EVAL_{ADMIN,AUDITOR,TECHNICIAN}_{USERNAME,PASSWORD}`. **Created or updated on every run** (role, active, password). Not Django staff. If a pair is missing, that account is skipped with a warning. There is no default password, and passwords are never printed |
| Sample history | Only into an **empty** warehouse (no pallets, no movements). Deterministic (fixed random seed), covering the 9 days **before** today (India time), so it's identical whatever time it runs. It's made of real pallets and movements: the 7-day chart is computed from them, and the pallets still in stock are what the map shows. Today's chart value is always the live map count |

Repeating the seed never duplicates accounts and never deletes anything.

**Destructive reset (local/evaluation only):** `python manage.py reset_demo --confirm` deletes pallets, movements and the shuttle (users kept), then re-seeds. It refuses without `--confirm`, refuses when `DATABASE_URL` is set, and refuses unless `SQLITE_PATH` is explicitly set.

## Environment variables

| Variable | Purpose | Default |
|---|---|---|
| `SQLITE_PATH` | SQLite database file (local/evaluation) | `./db.sqlite3` |
| `DATABASE_URL` | PostgreSQL URL; when set, the app runs in production mode | unset |
| `DJANGO_SECRET_KEY` | Required in production | dev-only fallback locally |
| `DJANGO_DEBUG` | `1` enables debug + browsable API | `0` |
| `DJANGO_ALLOWED_HOSTS` | Comma-separated hosts | `127.0.0.1,localhost` |
| `CORS_ALLOWED_ORIGINS` | Comma-separated UI origins. Normalised: trailing `/` or path removed, and `localhost` ⇄ `127.0.0.1` twins allowed | `http://127.0.0.1:5173` (+ `localhost` twin) |
| `EVAL_*_USERNAME` / `EVAL_*_PASSWORD` | Demo accounts for ADMIN, AUDITOR, TECHNICIAN | unset |
| `LOGIN_THROTTLE_RATE` | Login attempts allowed per client IP | `30/min` |

## Scaffolding attribution

Created with `django-admin startproject` / `startapp` (Django 5.2). Everything else is written for this assessment.
