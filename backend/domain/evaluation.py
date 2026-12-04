"""Domain entities for AI Screening Rubrics, Verdicts, and Tailored Applications."""
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class ScreeningVerdict(str, Enum):
    SHORTLISTED = "Shortlisted ✅"
    REVIEW = "Review / Follow-up ⚠️"
    UNMATCHED = "Unmatched ❌"


class FitRubricScore(BaseModel):
    technical_skills: float = Field(..., ge=0, le=10)
    experience_depth: float = Field(..., ge=0, le=10)
    prerequisite_coverage: float = Field(..., ge=0, le=10)
    skills_match: Optional[float] = Field(None, ge=0, le=10)
    experience_alignment: Optional[float] = Field(None, ge=0, le=10)
    culture_workplace_fit: Optional[float] = Field(None, ge=0, le=10)
    location_synergy: Optional[float] = Field(None, ge=0, le=10)
    career_growth: Optional[float] = Field(None, ge=0, le=10)


RubricScore = FitRubricScore


class CandidateScreeningReport(BaseModel):
    candidate_name: str
    file_name: str
    score_10: float = Field(..., ge=0, le=10, description="Calibrated fit score on 1-10 scale")
    verdict: str = Field(..., description="Shortlisted, Review, or Reject")
    rubric_breakdown: FitRubricScore
    match_5d: Optional[Dict[str, float]] = None
    strengths: List[str] = Field(default_factory=list)
    missing_skills: List[str] = Field(default_factory=list)
    improvement_roadmap: List[str] = Field(default_factory=list)
    justification: str = Field(..., description="Clear hiring justification")
    extracted_skills: List[str] = Field(default_factory=list)
    raw_summary: str = ""


class TailoredApplication(BaseModel):
    tailored_bullets: List[str] = Field(default_factory=list)
    cover_letter: str = ""
    critique_notes: List[str] = Field(default_factory=list)
    ats_keywords_matched: List[str] = Field(default_factory=list)


class ApiResponse(BaseModel):
    success: bool = True
    message: str = "Operation completed successfully"
    data: Any = None
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
