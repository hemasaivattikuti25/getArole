"""Domain entities and value objects for Job Discovery."""
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class JobSource(str, Enum):
    GREENHOUSE = "Greenhouse"
    LEVER = "Lever"
    ASHBY = "Ashby"
    WORKDAY = "Workday"
    INDIAN_IT = "IndianIT"
    INTERNSHALA = "Internshala"
    LINKEDIN = "LinkedIn"
    UNSTOP = "Unstop"
    DIRECT = "Direct"


class JobFilter(BaseModel):
    query: Optional[str] = None
    location: Optional[str] = None
    city: Optional[str] = None
    category: Optional[str] = None
    workplace_type: Optional[str] = None
    limit: int = 1500
    offset: int = 0


class JobPosting(BaseModel):
    id: str = Field(..., description="Unique deterministic identifier")
    title: str = Field(..., description="Job role title")
    company: str = Field(..., description="Company name")
    location: str = Field(..., description="Full location string")
    city: Optional[str] = Field(None, description="Normalized city e.g. Hyderabad, Bengaluru, Chennai, Remote")
    platform: str = Field(..., description="Job source platform")
    url: str = Field(..., description="Direct application link")
    workplace_type: Optional[str] = Field("Onsite", description="Remote, Hybrid, or Onsite")
    employment_type: Optional[str] = Field("Full-time", description="Internship, Full-time, Contract")
    stipend_or_salary: Optional[str] = Field(None, description="Stated compensation string")
    stipend_amount_min: Optional[int] = Field(None, description="Extracted numerical monthly compensation")
    description: str = Field("", description="Job description text")
    skills: List[str] = Field(default_factory=list, description="Extracted technical skills")
    requirements: List[str] = Field(default_factory=list, description="Extracted requirements")
    date_posted: Optional[str] = Field(None, description="Posting date")
    scraped_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    fit_score: Optional[float] = Field(None, description="Cosine similarity fit percentage (0-100%)")
    matched_skills: List[str] = Field(default_factory=list)
    missing_skills: List[str] = Field(default_factory=list)
    match_5d: Optional[Dict[str, Any]] = Field(None, description="5-Dimensional match scoring breakdown")
    improvement_tips: List[str] = Field(default_factory=list, description="Actionable improvement suggestions")
    embedding: Optional[List[float]] = Field(None, exclude=True, description="384-d semantic embedding vector")


Job = JobPosting
JobListing = JobPosting
