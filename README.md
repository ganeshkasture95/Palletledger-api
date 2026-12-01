# PalletLedger — API

Django REST Framework API for **PalletLedger**, a warehouse management system (take-home assessment).

**Primary documentation** (overview, hosted URLs, test results, design, AI usage) is in the UI repository: [README](https://github.com/ganeshkasture95/Palletledger-ui#readme) · [DESIGN.md](https://github.com/ganeshkasture95/Palletledger-ui/blob/main/DESIGN.md) · [AI_USAGE.md](https://github.com/ganeshkasture95/Palletledger-ui/blob/main/AI_USAGE.md)

**Hosted API:** https://palletledger-api.onrender.com (free plan: the first request after ~15 min idle can take about a minute).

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

## Endpoints

| Method & path | Who |
|---|---|
| `GET /health/` | anyone (readiness, no auth) |
| `POST /api/auth/login/` · `POST /api/auth/logout/` · `GET /api/auth/me/` | anyone / logged in |
| `GET /api/warehouse/` · `GET /api/locations/{code}/` · `GET /api/shuttle/` · `GET /api/movements/` | all roles |
| `POST /api/operations/load/` · `POST /api/operations/unload/` | admin, technician |
| `GET /api/dashboard/` | admin, auditor |
| `GET/POST /api/users/` · `PATCH /api/users/{id}/` · `POST /api/users/{id}/set-password/` | admin |

Authenticated calls send `Authorization: Token <key>`. Every error has the shape `{"code", "detail", "fields"}`. 400 = invalid request, 409 = the warehouse's state conflicts (occupied, empty, changed, duplicate in stock), 401/403 = not logged in / wrong role.

## Tests

```bash
python manage.py test        # 132 tests
```
Covers every database constraint (attacked directly, bypassing Python validation), the permission matrix, validation, simulated races (409, never 500), stale-screen unload, history day boundaries (India time), seed idempotence and determinism, the reset locks, CORS normalisation and production settings.

| Date | Database | Result |
|---|---|---|
| 1 Dec 2026 | SQLite (Python 3.12.10, Windows 11) | **132 passed** |
| 28 Nov 2026 | PostgreSQL 18 (Neon) | Full suite: 127/131. The 4 failures were test assumptions (Postgres enforces `varchar` length; `reset_demo` correctly refuses in production mode). After fixing the tests, those tests plus the race/compare-and-set/username-rule tests were re-run on Postgres: **16/16 passed** |

## Local vs deployed differences

| | Local / evaluation | Hosted (Render + Neon) |
|---|---|---|
| Database | SQLite file at `SQLITE_PATH` | PostgreSQL 18 (Neon, Singapore) via `DATABASE_URL` |
| Mode | `DATABASE_URL` unset → no secret key needed, no HTTPS redirect | `DATABASE_URL` set → production: `DJANGO_SECRET_KEY` required, HTTPS redirect (except `/health/`), HSTS, secure cookies |
| Server | `runserver` | `gunicorn` (2 workers). Start runs `migrate` + `seed_demo` (both idempotent). See `render.yaml` |
| Static files (Django admin) | served by `runserver` | `collectstatic` at build + WhiteNoise |
| Hosts / CORS | `127.0.0.1,localhost` / the evaluator's `{ui_url}` | Render hostname trusted automatically / `https://palletledger-web.vercel.app` |
| Demo passwords | from the evaluator's `EVAL_*` | set as secret env vars on Render (never in Git) |
| Availability | always on | free plan sleeps after ~15 min idle (cold start up to ~1 min) |
| Login rate limit | 30/min per IP | 30/min per IP per worker |

## Scaffolding attribution

Created with `django-admin startproject` / `startapp` (Django 5.2). Everything else is written for this assessment.
