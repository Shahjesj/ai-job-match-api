"""Skill extraction + experience estimation from resume text.

Rule-based and deterministic: no API key needed, so matching never fails
when Gemini is unavailable.
"""
import re

SKILL_LIST = [
    # Languages
    "python", "javascript", "typescript", "java", "go", "golang", "rust", "sql", "r",
    "dart", "html", "css",
    # Python frameworks / web
    "django", "flask", "fastapi", "django rest framework", "drf", "jinja2",
    "rest api", "rest apis", "graphql", "websockets", "jwt", "oauth",
    # Data / AI
    "pandas", "numpy", "opencv", "scikit-learn", "tensorflow", "pytorch",
    "gemini api", "generative ai", "machine learning", "computer vision",
    "face recognition", "face_recognition", "nlp", "llm", "langchain",
    # Databases / infra
    "postgresql", "postgres", "mysql", "sqlite", "redis", "mongodb", "firebase",
    "sqlalchemy", "docker", "aws", "amazon s3", "s3", "ec2", "boto3", "kubernetes",
    "linux", "git", "github", "ci/cd",
    # Libraries / tools
    "requests", "beautifulsoup", "selenium", "pytest", "unittest", "pydantic",
    "celery", "asyncio", "threading", "multiprocessing", "tkinter", "pyqt",
    "flutter", "react", "node.js", "tableau", "power bi",
    # Concepts
    "authentication", "microservices", "api design", "data analysis",
    "web scraping", "automation", "testing", "debugging",
]

# Canonical display names for matched skills.
CANONICAL = {
    "drf": "Django REST Framework",
    "postgres": "PostgreSQL",
    "golang": "Go",
    "s3": "Amazon S3",
    "rest apis": "REST APIs",
    "rest api": "REST APIs",
    "fastapi": "FastAPI",
    "opencv": "OpenCV",
    "numpy": "NumPy",
    "jwt": "JWT",
    "github": "GitHub",
    "gemini api": "Gemini API",
    "face recognition": "Face Recognition",
    "face_recognition": "Face Recognition",
    "scikit-learn": "scikit-learn",
    "node.js": "Node.js",
    "power bi": "Power BI",
    "ci/cd": "CI/CD",
    "boto3": "Boto3",
    "pyqt": "PyQt",
    "tkinter": "Tkinter",
    "postgresql": "PostgreSQL",
    "mysql": "MySQL",
    "sqlite": "SQLite",
    "sqlalchemy": "SQLAlchemy",
    "aws": "AWS",
    "django rest framework": "Django REST Framework",
    "amazon s3": "Amazon S3",
    "redis": "Redis",
    "celery": "Celery",
    "pydantic": "Pydantic",
}


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text.lower())


def extract_skills(text: str) -> list[str]:
    """Return the known skills mentioned in the text, in SKILL_LIST order."""
    hay = _norm(text)
    found: list[str] = []
    for skill in SKILL_LIST:
        # Word-boundary match so "java" does not match "javascript".
        pattern = r"(?<![a-z0-9])" + re.escape(skill) + r"(?![a-z0-9])"
        if re.search(pattern, hay):
            found.append(CANONICAL.get(skill, skill.title() if skill.islower() else skill))
    # De-duplicate while keeping order (e.g. "REST API" / "REST APIs").
    seen, out = set(), []
    for s in found:
        key = s.lower()
        if key not in seen:
            seen.add(key)
            out.append(s)
    return out


def estimate_experience(text: str) -> int:
    """Best-effort years of experience from phrases like '3 years experience'."""
    hay = text.lower()
    years = []
    for m in re.finditer(r"(\d+)\+?\s*(?:years?|yrs?)\s+(?:of\s+)?(?:experience|exp)", hay):
        years.append(int(m.group(1)))
    for m in re.finditer(r"(?:experience|exp)[^0-9]{0,20}(\d+)\+?\s*(?:years?|yrs?)", hay):
        years.append(int(m.group(1)))
    if years:
        return max(years)
    # No explicit figure: a degree + shipped projects reads as ~1 year.
    if any(k in hay for k in ("bca", "mca", "b.tech", "bachelor", "master")):
        return 1
    return 0


def extract_text_from_pdf(data: bytes) -> str:
    from pypdf import PdfReader

    reader = PdfReader(__import__("io").BytesIO(data))
    parts = []
    for page in reader.pages:
        parts.append(page.extract_text() or "")
    return "\n".join(parts).strip()
