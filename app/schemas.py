from typing import List, Optional

from pydantic import BaseModel, EmailStr, Field


# --- Auth ---
class UserCreate(BaseModel):
    email: EmailStr
    password: str = Field(min_length=6)
    full_name: str = ""


class UserLogin(BaseModel):
    email: EmailStr
    password: str


class UserOut(BaseModel):
    id: int
    email: str
    full_name: str

    model_config = {"from_attributes": True}


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"


# --- Jobs ---
class JobCreate(BaseModel):
    title: str
    company: str
    location: str = "Remote"
    salary: str = ""
    skills: List[str] = []
    experience_years: int = 0
    description: str = ""
    remote: bool = False


class JobUpdate(BaseModel):
    title: Optional[str] = None
    company: Optional[str] = None
    location: Optional[str] = None
    salary: Optional[str] = None
    skills: Optional[List[str]] = None
    experience_years: Optional[int] = None
    description: Optional[str] = None
    remote: Optional[bool] = None


class JobOut(BaseModel):
    id: int
    title: str
    company: str
    location: str
    salary: str
    skills: List[str]
    experience_years: int
    description: str
    remote: bool

    model_config = {"from_attributes": True}


# --- Resumes ---
class ResumeOut(BaseModel):
    id: int
    filename: str
    skills: List[str]
    experience_years: int
    text_preview: str = ""

    model_config = {"from_attributes": True}


# --- Matching ---
class MatchRequest(BaseModel):
    resume_id: Optional[int] = None
    skills: Optional[List[str]] = None
    experience_years: Optional[int] = Field(default=None, ge=0, le=60)
    top_n: int = Field(default=5, ge=1, le=20)


class MatchResult(BaseModel):
    job: JobOut
    score: int
    matched_skills: List[str]
    missing_skills: List[str]
    explanation: str
