# AI Job-Match API

> **Public portfolio project** — built by [Shakhar Deb](https://github.com/Shahjesj), Python backend developer (MCA, IGNOU).
> This repository is intentionally **public**. It contains no secrets, no real credentials and no private data — see [Security](#security). It is meant to be read, run and reviewed by recruiters and hiring managers.

Upload a resume (PDF), get it parsed into skills + experience, and get **ranked Python backend / AI job matches** with a 0–100 score, matched/missing skills and a plain-English explanation for each match.

## Live demo

## Live demo

Permanent deploy target: Vercel (it auto-detects the FastAPI `app` in `app/main.py`). Settings: framework `fastapi`, env `DATABASE_URL=sqlite:////tmp/app.db` and a random `SECRET_KEY` — note SQLite on serverless is ephemeral and resets on cold start/redeploy, so use Postgres via `DATABASE_URL` for durable data. The app was verified live on 2026-12-14 through a temporary tunnel (register/login, job listing, matching, `/health` and `/metrics` all exercised); the permanent URL will be added here once the Vercel deploy is authorised.

## What it demonstrates

| Area | How it shows up here |
|---|---|
| **FastAPI** | REST API, Pydantic schemas, dependency injection, OpenAPI docs at `/docs` |
| **SQLAlchemy + PostgreSQL-ready** | Models for users, jobs, resumes; SQLite by default, Postgres via `DATABASE_URL` |
| **JWT auth** | Register / login / `GET /auth/me`, password hashing with bcrypt |
| **Resume parsing** | PDF text extraction (`pypdf`), skill extraction from a curated skill list, experience estimation |
| **Matching engine** | Deterministic scoring: 70 pts skills + 30 pts experience, ranked, explainable |
| **Gemini (optional)** | `GEMINI_API_KEY` rewords explanations — without a key the rule-based explanation is used and nothing fails |
| **Testing** | `pytest`, 19 tests covering auth, jobs CRUD, upload, matching, resume-ownership (IDOR) guards, health + metrics |
| **Observability** | `/health` (status, version, uptime) and Prometheus-style `/metrics` (request counts by route/status, latency histogram) — no extra dependencies |
| **Docker** | `Dockerfile` + `docker-compose.yml` |
| **Frontend** | One static page at `/` — register, browse jobs, upload a resume, see matches. No build step. |

## Run it in 2 minutes

```bash
git clone https://github.com/Shahjesj/ai-job-match-api.git
cd ai-job-match-api
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Open http://127.0.0.1:8000 — the demo page loads, and **18 Python backend / AI jobs are seeded automatically** on startup. Interactive API docs: http://127.0.0.1:8000/docs

Or with Docker:

```bash
docker compose up --build
# open http://127.0.0.1:8000
```

## API examples (curl)

```bash
# Health
curl http://127.0.0.1:8000/health

# Register + login
curl -X POST http://127.0.0.1:8000/auth/register \
  -H 'Content-Type: application/json' \
  -d '{"email":"demo@example.com","password":"demo1234","full_name":"Demo User"}'
curl -X POST http://127.0.0.1:8000/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"email":"demo@example.com","password":"demo1234"}'
# -> {"access_token": "...", "token_type": "bearer"}

# List jobs (public) — filter by skill / location / remote / search
curl 'http://127.0.0.1:8000/jobs?skill=Django'
curl 'http://127.0.0.1:8000/jobs?remote=true'
curl 'http://127.0.0.1:8000/jobs?search=AI'

# Re-seed (idempotent — never duplicates)
curl -X POST http://127.0.0.1:8000/jobs/seed

# Upload a resume (needs the token from login)
TOKEN="<paste access_token here>"
curl -X POST http://127.0.0.1:8000/resumes/upload \
  -H "Authorization: Bearer $TOKEN" \
  -F "file=@sample-resume.pdf"
# -> {"id": 1, "filename": "sample-resume.pdf",
#     "skills": ["Python", "FastAPI", "Django", ...], "experience_years": 1, ...}

# Ranked matches for that resume
curl -X POST http://127.0.0.1:8000/match/1 -H "Authorization: Bearer $TOKEN"
# -> [{"job": {...}, "score": 92, "matched_skills": [...],
#      "missing_skills": [...], "explanation": "Score 92/100 ..."}, ...]

# Match without uploading — just send skills
curl -X POST http://127.0.0.1:8000/match \
  -H 'Content-Type: application/json' \
  -d '{"skills":["Python","FastAPI","PostgreSQL","Docker"],"experience_years":1,"top_n":3}'
```

## How matching works

```
score = 70 * (matched required skills / all required skills)
      + 30 * experience fit
```

- Experience fit is full marks when the candidate meets the job's requirement, proportional below it, and full marks when a job asks for 0 years.
- The explanation names the matched skills, the missing skills (the fastest way to raise the score), and the experience verdict.
- If `GEMINI_API_KEY` is set, the explanation is reworded by Gemini 1.5 Flash; any Gemini failure falls back to the rule-based text and the score never changes.

## Endpoints

| Method | Path | Auth | What it does |
|---|---|---|---|
| GET | `/health` | — | Health check (status, version, uptime) |
| GET | `/metrics` | — | Prometheus text metrics (counts, latency, uptime) |
| GET | `/` | — | Demo frontend |
| POST | `/auth/register` | — | Create account |
| POST | `/auth/login` | — | JWT token |
| GET | `/auth/me` | ✅ | Current user |
| GET | `/jobs` | — | List + filter (`skill`, `location`, `remote`, `search`) |
| GET | `/jobs/{id}` | — | One job |
| POST | `/jobs` | ✅ | Create a job |
| PUT | `/jobs/{id}` | ✅ | Update a job |
| DELETE | `/jobs/{id}` | ✅ | Delete a job |
| POST | `/jobs/seed` | — | Seed 18 jobs (idempotent) |
| POST | `/resumes/upload` | ✅ | Upload PDF resume → parsed skills + experience |
| GET | `/resumes` | ✅ | Your uploaded resumes |
| POST | `/match/{resume_id}` | ✅ | Ranked matches for a resume |
| POST | `/match` | ✅ for `resume_id` | Ranked matches from your `resume_id` (owner token required) or a public `skills` list |

## Project structure

```
ai-job-match-api/
├── app/
│   ├── main.py        # FastAPI app + all routes
│   ├── models.py      # SQLAlchemy models (User, Job, Resume)
│   ├── schemas.py     # Pydantic request/response schemas
│   ├── auth.py        # bcrypt hashing + JWT
│   ├── database.py    # Engine/session (SQLite default, Postgres via DATABASE_URL)
│   ├── skills.py      # Resume skill extraction + experience estimation
│   ├── matching.py    # Scoring + explanations (Gemini optional)
│   ├── metrics.py     # Prometheus-style metrics registry (no extra deps)
│   └── seed_data.py   # 18 realistic Python backend / AI jobs
├── static/index.html  # Demo frontend (no build step)
├── tests/             # 19 pytest tests (API + metrics)
├── sample-resume.pdf  # Sample Shakhar-style resume for a quick demo
├── Dockerfile
├── docker-compose.yml
├── requirements.txt
└── .env.example       # Copy to .env — never commit a real .env
```

## Tests

```bash
pip install -r requirements-dev.txt
pytest -v
# 19 passed
```

## Metrics

`GET /metrics` returns Prometheus text exposition format, recorded by request-timing middleware (route-template labels, so cardinality stays bounded):

- `http_requests_total{method,route,status}` — request counter
- `http_request_duration_seconds` — latency histogram with `_sum`/`_count`
- `app_uptime_seconds`, `app_info{service,version}` — process identity

Every response also carries an `X-Response-Time-Ms` header. Counts are per-process: they reset when the process restarts (and on every serverless cold start) — fine for a demo, use a real metrics backend for production alerting.

## Configuration

| Variable | Default | Purpose |
|---|---|---|
| `SECRET_KEY` | `dev-secret-change-me-in-production` | JWT signing key — **set a long random value in production** |
| `DATABASE_URL` | `sqlite:///./app.db` | e.g. `postgresql://user:pass@host:5432/jobmatch` for Postgres |
| `GEMINI_API_KEY` | *(unset)* | Optional — Gemini rewords match explanations only |

## Security

- No secrets are committed to this repo. `.env`, `*.db`, virtualenvs and `__pycache__` are in `.gitignore`.
- Copy `.env.example` to `.env` for local settings; the example contains only placeholders.
- Passwords are hashed with bcrypt; JWTs expire after 24 hours.
- Resumes are owner-only: matching by `resume_id` requires the owner's token, and another user's resume returns the same 404 as a nonexistent one (no IDOR / existence leak).
- `sample-resume.pdf` is a sample made for this demo — it contains only public portfolio information.

## Author

**Shakhar Deb** — Python backend developer, MCA (IGNOU, 2025–2027), BCA 1st Division.
GitHub: https://github.com/Shahjesj · Live product: https://clingohub.com (30+ free client-side AI tools, built by the author — also public).
Skills: Python, FastAPI, Django/DRF, Flask, PostgreSQL, Docker, AWS, OpenCV, Pandas, Gemini API.
