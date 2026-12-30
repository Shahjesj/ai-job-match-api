import os
import time
from pathlib import Path

from fastapi import Depends, FastAPI, File, HTTPException, Query, Request, UploadFile, status
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import Session

from app import auth, matching, metrics
from app.auth import (
    create_access_token,
    get_current_user,
    get_optional_user,
    hash_password,
    verify_password,
)
from app.database import get_db, init_db
from app.models import Job, Resume, User
from app.schemas import (
    JobCreate,
    JobOut,
    JobUpdate,
    MatchRequest,
    MatchResult,
    ResumeOut,
    Token,
    UserCreate,
    UserLogin,
    UserOut,
)
from app.seed_data import seed_jobs
from app.skills import estimate_experience, extract_skills, extract_text_from_pdf

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"

app = FastAPI(
    title="AI Job-Match API",
    description=(
        "Upload a resume, get it parsed, and get ranked Python backend / AI job "
        "matches with a score and a plain-English explanation. "
        "Built with FastAPI, SQLAlchemy, JWT and pytest."
    ),
    version="1.0.0",
)

if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.middleware("http")
async def metrics_middleware(request: Request, call_next):
    """Time every request and record it in the metrics registry.

    Uses the matched route template (e.g. /jobs/{job_id}) as the label so
    cardinality stays bounded; unmatched paths collapse to "unmatched".
    """
    started = time.perf_counter()
    response = await call_next(request)
    duration = time.perf_counter() - started
    route = request.scope.get("route")
    route_label = getattr(route, "path", None) or "unmatched"
    metrics.record(request.method, route_label, response.status_code, duration)
    response.headers["X-Response-Time-Ms"] = f"{duration * 1000:.1f}"
    return response


def _ensure_db():
    """Create tables and seed jobs. Idempotent.

    Runs at import time as well as on startup: serverless hosts (Vercel)
    may not fire ASGI startup events the way uvicorn does, and the API
    must work on the very first cold-start request.
    """
    init_db()
    from app.database import SessionLocal

    db = SessionLocal()
    try:
        seed_jobs(db)
    finally:
        db.close()


try:
    _ensure_db()
except Exception:  # DB not writable at import (e.g. tooling) — startup retries
    pass


@app.on_event("startup")
def startup():
    _ensure_db()


@app.get("/health")
def health():
    return {
        "status": "ok",
        "service": metrics.SERVICE,
        "version": metrics.VERSION,
        "uptime_seconds": round(metrics.uptime_seconds(), 1),
    }


@app.get("/metrics", include_in_schema=False)
def prometheus_metrics():
    """Prometheus text metrics: request counts, latency, uptime, version."""
    return PlainTextResponse(
        metrics.render_prometheus(),
        media_type="text/plain; version=0.0.4; charset=utf-8",
    )


@app.get("/", include_in_schema=False)
def index():
    index_file = STATIC_DIR / "index.html"
    if index_file.exists():
        return FileResponse(index_file)
    return {"message": "AI Job-Match API — see /docs for the API"}


# ---------------- Auth ----------------
@app.post("/auth/register", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def register(payload: UserCreate, db: Session = Depends(get_db)):
    if db.query(User).filter(User.email == payload.email).first():
        raise HTTPException(status_code=400, detail="Email already registered")
    user = User(
        email=payload.email,
        full_name=payload.full_name,
        hashed_password=hash_password(payload.password),
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


@app.post("/auth/login", response_model=Token)
def login(payload: UserLogin, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == payload.email).first()
    if not user or not verify_password(payload.password, user.hashed_password):
        raise HTTPException(status_code=401, detail="Incorrect email or password")
    return Token(access_token=create_access_token({"sub": user.email}))


@app.get("/auth/me", response_model=UserOut)
def me(current_user: User = Depends(get_current_user)):
    return current_user


# ---------------- Jobs ----------------
@app.get("/jobs", response_model=list[JobOut])
def list_jobs(
    skill: str | None = Query(None, description="Filter by a required skill, e.g. Django"),
    location: str | None = Query(None, description="Substring match on location"),
    remote: bool | None = Query(None),
    search: str | None = Query(None, description="Search title / company / description"),
    db: Session = Depends(get_db),
):
    q = db.query(Job)
    if search:
        like = f"%{search}%"
        q = q.filter(
            (Job.title.ilike(like)) | (Job.company.ilike(like)) | (Job.description.ilike(like))
        )
    if location:
        q = q.filter(Job.location.ilike(f"%{location}%"))
    if remote is not None:
        q = q.filter(Job.remote == remote)
    jobs = q.order_by(Job.id).all()
    if skill:
        needle = skill.strip().lower()
        jobs = [j for j in jobs if any(needle in s.lower() for s in (j.skills or []))]
    return jobs


@app.post("/jobs/seed")
def seed(db: Session = Depends(get_db)):
    total = seed_jobs(db)
    return {"seeded": total, "message": f"{total} jobs available (idempotent — no duplicates)"}


@app.get("/jobs/{job_id}", response_model=JobOut)
def get_job(job_id: int, db: Session = Depends(get_db)):
    job = db.query(Job).filter(Job.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    return job


@app.post("/jobs", response_model=JobOut, status_code=status.HTTP_201_CREATED)
def create_job(
    payload: JobCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    job = Job(**payload.model_dump())
    db.add(job)
    db.commit()
    db.refresh(job)
    return job


@app.put("/jobs/{job_id}", response_model=JobOut)
def update_job(
    job_id: int,
    payload: JobUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    job = db.query(Job).filter(Job.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(job, field, value)
    db.commit()
    db.refresh(job)
    return job


@app.delete("/jobs/{job_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_job(
    job_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    job = db.query(Job).filter(Job.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    db.delete(job)
    db.commit()
    return None


# ---------------- Resumes ----------------
@app.post("/resumes/upload", response_model=ResumeOut)
def upload_resume(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    name = (file.filename or "").lower()
    data = file.file.read()
    if not data:
        raise HTTPException(status_code=400, detail="Empty file")
    if name.endswith(".pdf"):
        text = extract_text_from_pdf(data)
    elif name.endswith((".txt", ".md")):
        text = data.decode("utf-8", errors="ignore")
    else:
        raise HTTPException(status_code=400, detail="Upload a PDF resume (.pdf)")
    if not text.strip():
        raise HTTPException(status_code=400, detail="Could not extract any text from this PDF")
    skills = extract_skills(text)
    exp = estimate_experience(text)
    resume = Resume(
        user_id=current_user.id,
        filename=file.filename or "resume.pdf",
        raw_text=text,
        skills=skills,
        experience_years=exp,
    )
    db.add(resume)
    db.commit()
    db.refresh(resume)
    return ResumeOut(
        id=resume.id,
        filename=resume.filename,
        skills=skills,
        experience_years=exp,
        text_preview=text[:300],
    )


@app.get("/resumes", response_model=list[ResumeOut])
def list_resumes(
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user)
):
    rows = db.query(Resume).filter(Resume.user_id == current_user.id).order_by(Resume.id.desc()).all()
    return [
        ResumeOut(
            id=r.id,
            filename=r.filename,
            skills=r.skills or [],
            experience_years=r.experience_years,
            text_preview=(r.raw_text or "")[:300],
        )
        for r in rows
    ]


# ---------------- Matching ----------------
def _match_response(db: Session, skills, experience: int, top_n: int):
    jobs = db.query(Job).order_by(Job.id).all()
    ranked = matching.rank_jobs(jobs, skills, experience, top_n=top_n)
    return [
        MatchResult(
            job=JobOut.model_validate(r["job"]),
            score=r["score"],
            matched_skills=r["matched_skills"],
            missing_skills=r["missing_skills"],
            explanation=r["explanation"],
        )
        for r in ranked
    ]


def _owned_resume_or_404(db: Session, resume_id: int, owner: User) -> Resume:
    """Fetch a resume only if it belongs to `owner`.

    Another user's resume returns the same 404 as a nonexistent one, so the
    endpoint never confirms that a guessed resume id exists (IDOR guard).
    """
    resume = (
        db.query(Resume)
        .filter(Resume.id == resume_id, Resume.user_id == owner.id)
        .first()
    )
    if not resume:
        raise HTTPException(status_code=404, detail="Resume not found")
    return resume


@app.post("/match/{resume_id}", response_model=list[MatchResult])
def match_by_resume(
    resume_id: int,
    top_n: int = Query(5, ge=1, le=20),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    resume = _owned_resume_or_404(db, resume_id, current_user)
    return _match_response(db, resume.skills or [], resume.experience_years or 0, top_n)


@app.post("/match", response_model=list[MatchResult])
def match_direct(
    payload: MatchRequest,
    db: Session = Depends(get_db),
    current_user: User | None = Depends(get_optional_user),
):
    if payload.resume_id is not None:
        # Matching by resume_id reads a stored resume, so it needs the
        # owner's token. The skills-list mode below stays public.
        if current_user is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Log in to match by resume_id, or send a skills list",
                headers={"WWW-Authenticate": "Bearer"},
            )
        resume = _owned_resume_or_404(db, payload.resume_id, current_user)
        skills, exp = resume.skills or [], resume.experience_years or 0
    else:
        skills = payload.skills or []
        exp = payload.experience_years or 0
        if not skills:
            raise HTTPException(
                status_code=400,
                detail="Provide resume_id or a skills list",
            )
    return _match_response(db, skills, exp, payload.top_n)
