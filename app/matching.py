"""Job matching: deterministic rule-based scoring, Gemini optional.

Score (0-100) = 70 points for skills + 30 points for experience.
- Skills: matched / required * 70
- Experience: full 30 if the candidate meets the requirement,
  otherwise proportional (0 required -> full 30).
A Gemini key only ever *rewords* the explanation; it never changes
the score and a failure falls back to the rule-based text.
"""
import os

from app.models import Job


def _norm(skills) -> set[str]:
    return {s.strip().lower() for s in (skills or []) if s and s.strip()}


def score_job(job: Job, resume_skills, resume_experience: int) -> dict:
    required = job.skills or []
    required_norm = _norm(required)
    have = _norm(resume_skills)

    matched = [s for s in required if s.strip().lower() in have]
    missing = [s for s in required if s.strip().lower() not in have]

    skill_score = 70.0 * (len(matched) / len(required)) if required else 70.0
    req_exp = job.experience_years or 0
    if req_exp <= 0:
        exp_score = 30.0
    elif resume_experience >= req_exp:
        exp_score = 30.0
    else:
        exp_score = 30.0 * (resume_experience / req_exp)

    score = int(round(skill_score + exp_score))
    explanation = _explain(job, matched, missing, resume_experience, score)
    return {
        "job": job,
        "score": score,
        "matched_skills": matched,
        "missing_skills": missing,
        "explanation": explanation,
    }


def _explain(job, matched, missing, resume_experience, score) -> str:
    req_exp = job.experience_years or 0
    if req_exp:
        exp_text = (
            f"You have {resume_experience} year(s) of experience, "
            f"the role asks for {req_exp}."
            if resume_experience < req_exp
            else f"Your {resume_experience} year(s) of experience meets the {req_exp}-year requirement."
        )
    else:
        exp_text = "No minimum experience required — suitable for a fresher."

    if not matched:
        skill_text = "No listed skills matched this role yet."
    elif not missing:
        skill_text = f"You match all {len(matched)} required skills: {', '.join(matched)}."
    else:
        skill_text = (
            f"You match {len(matched)} of {len(matched) + len(missing)} required skills "
            f"({', '.join(matched)}). Missing: {', '.join(missing)} — "
            "learning these would raise your score the most."
        )

    base = f"Score {score}/100 for {job.title} at {job.company}. {skill_text} {exp_text}"

    gemini_text = _gemini_reword(base)
    return gemini_text or base


def _gemini_reword(text: str) -> str | None:
    """Optional one-line polish via Gemini. Returns None on any failure."""
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        return None
    try:
        import google.generativeai as genai

        genai.configure(api_key=api_key)
        model = genai.GenerativeModel("gemini-1.5-flash")
        resp = model.generate_content(
            "Rewrite this job-match explanation in one friendly sentence, "
            "keeping the score, matched skills and missing skills accurate. "
            "Do not add new facts:\n" + text
        )
        out = (resp.text or "").strip()
        return out or None
    except Exception:
        return None


def rank_jobs(jobs, resume_skills, resume_experience: int, top_n: int = 5) -> list[dict]:
    scored = [score_job(j, resume_skills, resume_experience) for j in jobs]
    scored.sort(key=lambda r: (-r["score"], r["job"].title))
    return scored[: max(1, top_n)]
