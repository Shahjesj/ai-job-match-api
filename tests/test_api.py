"""Tests for the AI Job-Match API. Run: pytest -v"""
import io
import os
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

# Use an isolated test database BEFORE importing the app.
TEST_DB = Path(__file__).resolve().parent.parent / "test.db"
if TEST_DB.exists():
    TEST_DB.unlink()
os.environ["DATABASE_URL"] = f"sqlite:///{TEST_DB}"

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import init_db  # noqa: E402
from app.seed_data import SEED_JOBS  # noqa: E402

init_db()
from app.main import app  # noqa: E402

client = TestClient(app)

EMAIL = "test@example.com"
PASSWORD = "test1234"


@pytest.fixture(scope="module")
def auth_headers():
    r = client.post("/auth/register", json={"email": EMAIL, "password": PASSWORD, "full_name": "Test User"})
    assert r.status_code in (201, 400)  # 400 if a previous run left the user behind
    r = client.post("/auth/login", json={"email": EMAIL, "password": PASSWORD})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_health():
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_frontend_loads():
    r = client.get("/")
    assert r.status_code == 200
    assert "AI Job-Match" in r.text


def test_auth_register_login_me(auth_headers):
    r = client.get("/auth/me", headers=auth_headers)
    assert r.status_code == 200
    assert r.json()["email"] == EMAIL


def test_auth_wrong_password_rejected():
    r = client.post("/auth/login", json={"email": EMAIL, "password": "wrongpass"})
    assert r.status_code == 401


def test_seed_is_idempotent_and_has_18():
    r1 = client.post("/jobs/seed")
    r2 = client.post("/jobs/seed")
    assert r1.status_code == 200 and r2.status_code == 200
    assert r1.json()["seeded"] == 18
    assert r2.json()["seeded"] == 18  # no duplicates on second seed


def test_jobs_list_and_filter():
    r = client.get("/jobs")
    assert r.status_code == 200
    assert len(r.json()) >= 18
    r = client.get("/jobs", params={"skill": "Django"})
    assert r.status_code == 200
    assert r.json(), "expected at least one Django job"
    assert all(any("django" in s.lower() for s in j["skills"]) for j in r.json())
    r = client.get("/jobs", params={"remote": "true"})
    assert all(j["remote"] for j in r.json())


def test_jobs_crud(auth_headers):
    payload = {
        "title": "Test Backend Dev",
        "company": "TestCo",
        "location": "Remote (India)",
        "salary": "₹5 LPA",
        "skills": ["Python", "FastAPI"],
        "experience_years": 0,
        "description": "Test job",
        "remote": True,
    }
    r = client.post("/jobs", json=payload, headers=auth_headers)
    assert r.status_code == 201, r.text
    job_id = r.json()["id"]

    r = client.get(f"/jobs/{job_id}")
    assert r.status_code == 200
    assert r.json()["title"] == "Test Backend Dev"

    r = client.put(f"/jobs/{job_id}", json={"title": "Test Backend Dev II"}, headers=auth_headers)
    assert r.status_code == 200
    assert r.json()["title"] == "Test Backend Dev II"

    r = client.delete(f"/jobs/{job_id}", headers=auth_headers)
    assert r.status_code == 204
    assert client.get(f"/jobs/{job_id}").status_code == 404


def test_jobs_create_requires_auth():
    r = client.post("/jobs", json={"title": "X", "company": "Y"})
    assert r.status_code == 401


def _sample_resume_bytes() -> bytes:
    # Prefer the repo's sample resume; fall back to a plain-text PDF-free
    # upload is not allowed, so generate a minimal PDF with reportlab if needed.
    sample = Path(__file__).resolve().parent.parent / "sample-resume.pdf"
    if sample.exists():
        return sample.read_bytes()
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    c.drawString(72, 750, "Shakhar Deb — Python Backend Developer")
    c.drawString(72, 730, "Skills: Python, FastAPI, Django, PostgreSQL, Docker, Git")
    c.drawString(72, 710, "Experience: 1 years of experience building APIs")
    c.save()
    return buf.getvalue()


def test_resume_upload_and_match(auth_headers):
    pdf = _sample_resume_bytes()
    r = client.post(
        "/resumes/upload",
        files={"file": ("sample-resume.pdf", pdf, "application/pdf")},
        headers=auth_headers,
    )
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["id"]
    assert "Python" in data["skills"]
    assert "FastAPI" in data["skills"]

    r = client.post(f"/match/{data['id']}", headers=auth_headers)
    assert r.status_code == 200, r.text
    matches = r.json()
    assert len(matches) >= 1
    scores = [m["score"] for m in matches]
    assert scores == sorted(scores, reverse=True), "matches must be ranked"
    assert all(0 <= s <= 100 for s in scores)
    assert matches[0]["explanation"]
    assert "matched_skills" in matches[0] and "missing_skills" in matches[0]


def test_match_direct_with_skills():
    r = client.post(
        "/match",
        json={"skills": ["Python", "FastAPI", "PostgreSQL", "Docker"], "experience_years": 1, "top_n": 3},
    )
    assert r.status_code == 200, r.text
    matches = r.json()
    assert len(matches) == 3
    assert matches[0]["score"] >= matches[-1]["score"]
    # A FastAPI + Postgres profile should score well on the FastAPI job.
    assert matches[0]["score"] >= 70


def test_match_rejects_empty_request():
    r = client.post("/match", json={})
    assert r.status_code == 400


def test_upload_rejects_non_pdf(auth_headers):
    r = client.post(
        "/resumes/upload",
        files={"file": ("notes.exe", b"not a pdf", "application/octet-stream")},
        headers=auth_headers,
    )
    assert r.status_code == 400


# ---------------- Resume ownership (IDOR guard) ----------------
def _register_and_login(email):
    client.post(
        "/auth/register",
        json={"email": email, "password": PASSWORD, "full_name": "Other User"},
    )
    r = client.post("/auth/login", json={"email": email, "password": PASSWORD})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _upload_resume(headers):
    r = client.post(
        "/resumes/upload",
        files={"file": ("resume.txt", b"Python FastAPI Docker. 2 years of experience.", "text/plain")},
        headers=headers,
    )
    assert r.status_code == 200, r.text
    return r.json()["id"]


def test_match_by_resume_rejects_other_users_resume(auth_headers):
    resume_id = _upload_resume(auth_headers)
    other = _register_and_login("other@example.com")
    # Same 404 as a nonexistent resume — existence is never confirmed.
    assert client.post(f"/match/{resume_id}", headers=other).status_code == 404
    assert client.post("/match", json={"resume_id": resume_id}, headers=other).status_code == 404


def test_match_by_resume_id_requires_login(auth_headers):
    resume_id = _upload_resume(auth_headers)
    assert client.post("/match", json={"resume_id": resume_id}).status_code == 401
    # The owner can still match by resume_id, and skills mode stays public.
    r = client.post("/match", json={"resume_id": resume_id, "top_n": 2}, headers=auth_headers)
    assert r.status_code == 200 and len(r.json()) == 2
    assert client.post("/match", json={"skills": ["Python"]}).status_code == 200


def test_match_request_bounds_validated():
    assert client.post("/match", json={"skills": ["Python"], "top_n": 0}).status_code == 422
    assert client.post("/match", json={"skills": ["Python"], "top_n": 999}).status_code == 422
    assert client.post(
        "/match", json={"skills": ["Python"], "experience_years": -1}
    ).status_code == 422
