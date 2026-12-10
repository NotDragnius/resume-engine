"""Pydantic data models for Master Profile, Tailored Resumes, and API payloads."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, Field

SectionKey = Literal["summary", "skills", "experience", "projects", "education"]
DensityLevel = Literal["compact", "standard", "relaxed"]

DEFAULT_SECTION_ORDER: list[SectionKey] = [
    "summary",
    "skills",
    "experience",
    "projects",
    "education",
]


def utc_now_iso() -> str:
    """Return an ISO-8601 UTC timestamp string."""
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def new_id(prefix: str = "item") -> str:
    """Generate a short unique identifier safe for filenames and DOM keys."""
    return f"{prefix}-{uuid4().hex[:8]}"


class ContactInfo(BaseModel):
    full_name: str = ""
    location: str = ""
    phone: str = ""
    email: str = ""
    linkedin_url: str = ""
    portfolio_url: str = ""
    github_url: str = ""


class SkillCategory(BaseModel):
    id: str = Field(default_factory=lambda: new_id("skill"))
    category: str
    items: list[str] = Field(default_factory=list)


class ExperienceEntry(BaseModel):
    id: str = Field(default_factory=lambda: new_id("exp"))
    company: str
    location: str = ""
    date_range: str
    primary_title: str
    alternate_titles: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    bullets: list[str] = Field(default_factory=list)
    raw_notes: str = ""

    def allowed_titles(self) -> list[str]:
        """Return deduplicated allowlist starting with primary_title."""
        seen: set[str] = set()
        titles: list[str] = []
        for title in [self.primary_title, *self.alternate_titles]:
            cleaned = title.strip()
            if cleaned and cleaned.lower() not in seen:
                seen.add(cleaned.lower())
                titles.append(cleaned)
        return titles


class ProjectEntry(BaseModel):
    id: str = Field(default_factory=lambda: new_id("proj"))
    name: str
    url: str = ""
    tech_stack: list[str] = Field(default_factory=list)
    date_range: str = ""
    tags: list[str] = Field(default_factory=list)
    bullets: list[str] = Field(default_factory=list)
    raw_notes: str = ""


class EducationEntry(BaseModel):
    id: str = Field(default_factory=lambda: new_id("edu"))
    school: str
    degree: str
    date_range: str
    details: str = ""


class RoleTrackPreset(BaseModel):
    id: str = Field(default_factory=lambda: new_id("track"))
    name: str
    guidance: str = ""
    skills_heading: str = "Technical & Soft Skills"
    include_summary: bool = True
    section_order: list[SectionKey] = Field(default_factory=lambda: list(DEFAULT_SECTION_ORDER))


def default_track_presets() -> list[RoleTrackPreset]:
    """Return default role track presets for SWE, FDE, and Consulting."""
    return [
        RoleTrackPreset(
            id="swe",
            name="SWE",
            guidance=(
                "Emphasize software engineering: shipped projects, programming languages and "
                "frameworks, algorithms and CS fundamentals, testing, debugging, and deployment. "
                "Lead with engineering skills and technical projects; keep only strong technical signal."
            ),
            skills_heading="Technical Skills",
            include_summary=False,
            section_order=["summary", "skills", "experience", "projects", "education"],
        ),
        RoleTrackPreset(
            id="fde",
            name="FDE",
            guidance=(
                "Emphasize Forward Deployed Engineering: rapid full-stack prototyping, AI/LLM "
                "workflow integration, client discovery, production web deployments, and measurable "
                "end-to-end delivery for customers."
            ),
            skills_heading="Technical Skills",
            include_summary=True,
            section_order=["summary", "skills", "experience", "projects", "education"],
        ),
        RoleTrackPreset(
            id="consulting",
            name="Consulting",
            guidance=(
                "Emphasize client-facing problem solving, structured analysis, stakeholder "
                "communication, presentations and workshops, and measurable business impact."
            ),
            skills_heading="Technical & Soft Skills",
            include_summary=True,
            section_order=["summary", "skills", "experience", "projects", "education"],
        ),
    ]


class MasterProfile(BaseModel):
    contact: ContactInfo = Field(default_factory=ContactInfo)
    summary_baseline: str = ""
    summary_notes: str = ""
    skills: list[SkillCategory] = Field(default_factory=list)
    experiences: list[ExperienceEntry] = Field(default_factory=list)
    projects: list[ProjectEntry] = Field(default_factory=list)
    education: list[EducationEntry] = Field(default_factory=list)
    track_presets: list[RoleTrackPreset] = Field(default_factory=default_track_presets)


class TailoredExperience(BaseModel):
    source_id: str
    included: bool = True
    selected_title: str
    allowed_titles: list[str] = Field(default_factory=list)
    company: str
    location: str = ""
    date_range: str
    bullets: list[str] = Field(default_factory=list)


class TailoredProject(BaseModel):
    source_id: str
    included: bool = True
    name: str
    url: str = ""
    date_range: str = ""
    bullets: list[str] = Field(default_factory=list)


class ChangeSummary(BaseModel):
    included_rationale: list[str] = Field(default_factory=list)
    omitted_items: list[str] = Field(default_factory=list)
    matched_keywords: list[str] = Field(default_factory=list)
    jd_gaps: list[str] = Field(default_factory=list)


class TailoredResume(BaseModel):
    id: str = Field(default_factory=lambda: new_id("res"))
    label: str = ""
    target_track: str = "SWE"
    company: str = ""
    job_description: str = ""
    user_note: str = ""
    density: DensityLevel = "standard"
    section_order: list[SectionKey] = Field(default_factory=lambda: list(DEFAULT_SECTION_ORDER))
    include_summary: bool = True
    summary: str = ""
    skills_heading: str = "Technical & Soft Skills"
    skills: list[SkillCategory] = Field(default_factory=list)
    experiences: list[TailoredExperience] = Field(default_factory=list)
    projects: list[TailoredProject] = Field(default_factory=list)
    education: list[EducationEntry] = Field(default_factory=list)
    contact: ContactInfo = Field(default_factory=ContactInfo)
    change_summary: ChangeSummary = Field(default_factory=ChangeSummary)
    updated_at: str = Field(default_factory=utc_now_iso)


class TailorRequest(BaseModel):
    target_track: str = "SWE"
    custom_title: str = ""
    company: str = ""
    job_description: str = ""
    user_note: str = ""
    density: DensityLevel = "standard"


class RewriteBulletRequest(BaseModel):
    source_type: Literal["experience", "project"]
    source_id: str
    bullet: str
    target_track: str = "SWE"
    job_description: str = ""
    mode: Literal["tighten", "reframe"] = "tighten"


class AutoFitRequest(BaseModel):
    resume: TailoredResume
    overflow_lines: int = Field(default=2, ge=1, le=40)


class RenderPreviewRequest(BaseModel):
    resume: TailoredResume


class ExportPdfRequest(BaseModel):
    resume: TailoredResume
    allow_overflow: bool = False
    filename: str = ""


class SaveResumeRequest(BaseModel):
    resume: TailoredResume
    label: str = ""


class SavedResumeSummary(BaseModel):
    id: str
    label: str
    target_track: str
    company: str
    has_jd: bool
    density: DensityLevel
    updated_at: str
