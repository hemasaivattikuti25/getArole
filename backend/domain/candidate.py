"""Domain entities for Candidates, Resumes, Profiles, and Application Records."""
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class CandidateProfile(BaseModel):
    name: str = "Candidate"
    email: Optional[str] = None
    phone: Optional[str] = None
    education: List[str] = Field(default_factory=list)
    skills: List[str] = Field(default_factory=list)
    experience: List[str] = Field(default_factory=list)
    projects: List[str] = Field(default_factory=list)
    raw_text: str = ""


class ResumeDocument(BaseModel):
    name: str = "Candidate"
    email: str = ""
    phone: str = ""
    skills: List[str] = Field(default_factory=list)
    experience: List[Dict[str, Any]] = Field(default_factory=list)
    education: List[Dict[str, Any]] = Field(default_factory=list)
    projects: List[Dict[str, Any]] = Field(default_factory=list)
    links: Dict[str, str] = Field(default_factory=dict)
    summary: str = ""
    sha256: str = ""


class ApplicationRecord(BaseModel):
    job_id: str
    firebase_uid: str
    status: str = "saved"
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class UserProfileModel(BaseModel):
    name: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    headline: Optional[str] = None
    skills: List[str] = Field(default_factory=list)
    experience: List[Dict[str, Any]] = Field(default_factory=list)
    education: List[Dict[str, Any]] = Field(default_factory=list)
    projects: List[Dict[str, Any]] = Field(default_factory=list)
    links: Dict[str, str] = Field(default_factory=dict)


class UserPreferencesModel(BaseModel):
    roles: List[str] = Field(default_factory=list)
    cities: List[str] = Field(default_factory=list)
    workplace_types: List[str] = Field(default_factory=list)
    min_salary: Optional[int] = None
    exp_levels: List[str] = Field(default_factory=list)
    auto_apply: bool = False


ParsedResumeModel = ResumeDocument
