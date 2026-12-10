"""Gemini client wrapper, structured prompting, and strict factual grounding validators."""

from __future__ import annotations

import json
import re
from typing import TypeVar

from google import genai
from google.genai import types
from pydantic import BaseModel, Field

from app.config import (
    GEMINI_FALLBACK_MODELS,
    get_gemini_api_key,
    get_gemini_model,
    get_gemini_vertexai,
)
from app.models import (
    DEFAULT_SECTION_ORDER,
    ChangeSummary,
    ContactInfo,
    DensityLevel,
    EducationEntry,
    ExperienceEntry,
    MasterProfile,
    ProjectEntry,
    RoleTrackPreset,
    SectionKey,
    SkillCategory,
    TailoredExperience,
    TailoredProject,
    TailoredResume,
    default_track_presets,
    new_id,
    utc_now_iso,
)

TModel = TypeVar("TModel", bound=BaseModel)


class GeminiConfigError(RuntimeError):
    """Raised when the Gemini API key is missing or misconfigured."""


class GeminiGenerationError(RuntimeError):
    """Raised when Gemini fails to return valid structured output."""


# --- Structured LLM Output Schemas ---


class _LLMSkillGroup(BaseModel):
    category: str
    items: list[str]


class _LLMExperiencePick(BaseModel):
    source_id: str
    selected_title: str
    bullets: list[str]


class _LLMProjectPick(BaseModel):
    source_id: str
    bullets: list[str]


class _LLMChangeSummary(BaseModel):
    included_rationale: list[str] = Field(default_factory=list)
    omitted_items: list[str] = Field(default_factory=list)
    matched_keywords: list[str] = Field(default_factory=list)
    jd_gaps: list[str] = Field(default_factory=list)


class _JDSignalMapping(BaseModel):
    jd_requirement: str
    best_evidence_source_ids: list[str] = Field(default_factory=list)
    framing_note: str = ""


class _LLMTailoredOutput(BaseModel):
    jd_signal_map: list[_JDSignalMapping] = Field(default_factory=list)
    include_summary: bool = True
    summary: str = ""
    skills_heading: str = "Technical Skills"
    skills: list[_LLMSkillGroup] = Field(default_factory=list)
    experiences: list[_LLMExperiencePick] = Field(default_factory=list)
    projects: list[_LLMProjectPick] = Field(default_factory=list)
    change_summary: _LLMChangeSummary = Field(default_factory=_LLMChangeSummary)


class _LLMAutofitOutput(BaseModel):
    summary: str = ""
    skills: list[_LLMSkillGroup] = Field(default_factory=list)
    experiences: list[_LLMExperiencePick] = Field(default_factory=list)
    projects: list[_LLMProjectPick] = Field(default_factory=list)


class _LLMBulletOutput(BaseModel):
    bullet: str


class _LLMContactExtract(BaseModel):
    full_name: str = ""
    location: str = ""
    phone: str = ""
    email: str = ""
    linkedin_url: str = ""
    portfolio_url: str = ""
    github_url: str = ""


class _LLMExperienceExtract(BaseModel):
    company: str
    location: str = ""
    date_range: str = ""
    primary_title: str
    bullets: list[str] = Field(default_factory=list)


class _LLMProjectExtract(BaseModel):
    name: str
    url: str = ""
    date_range: str = ""
    bullets: list[str] = Field(default_factory=list)


class _LLMEducationExtract(BaseModel):
    school: str
    degree: str
    date_range: str = ""
    details: str = ""


class _LLMProfileExtract(BaseModel):
    contact: _LLMContactExtract = Field(default_factory=_LLMContactExtract)
    summary_baseline: str = ""
    skills: list[_LLMSkillGroup] = Field(default_factory=list)
    experiences: list[_LLMExperienceExtract] = Field(default_factory=list)
    projects: list[_LLMProjectExtract] = Field(default_factory=list)
    education: list[_LLMEducationExtract] = Field(default_factory=list)


# --- Client & Retry Helpers ---


def create_genai_client(
    api_key: str | None = None,
    vertexai: bool | None = None,
) -> genai.Client:
    """Create a configured google-genai client."""
    key = (get_gemini_api_key() if api_key is None else api_key).strip()
    if not key:
        raise GeminiConfigError(
            "GEMINI_API_KEY is not set. Add your API key to .env and restart."
        )
    use_vertex = get_gemini_vertexai() if vertexai is None else vertexai
    if use_vertex:
        return genai.Client(vertexai=True, api_key=key)
    return genai.Client(api_key=key)


def _is_transient_error(exc: Exception) -> bool:
    code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    if code in {429, 503}:
        return True
    msg = str(exc).upper()
    return any(
        token in msg
        for token in ("503", "429", "UNAVAILABLE", "RESOURCE_EXHAUSTED", "HIGH DEMAND")
    )


def _candidate_models(primary_model: str | None = None) -> list[str]:
    primary = (primary_model or get_gemini_model()).strip()
    ordered = [primary, *GEMINI_FALLBACK_MODELS]
    deduped: list[str] = []
    for item in ordered:
        if item and item not in deduped:
            deduped.append(item)
    return deduped


def _generate_structured(
    client: genai.Client,
    contents: str,
    response_schema: type[TModel],
    model: str | None = None,
    temperature: float = 0.25,
) -> TModel:
    """Call Gemini with structured JSON output and automatic fallback on 503/429."""
    last_error: Exception | None = None
    for candidate in _candidate_models(model):
        try:
            response = client.models.generate_content(
                model=candidate,
                contents=contents,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=response_schema,
                    temperature=temperature,
                ),
            )
            parsed = getattr(response, "parsed", None)
            if isinstance(parsed, response_schema):
                return parsed
            if isinstance(parsed, dict):
                return response_schema.model_validate(parsed)
            raw_text = getattr(response, "text", None) or ""
            if raw_text.strip():
                return response_schema.model_validate_json(raw_text)
            raise GeminiGenerationError(f"Empty response from model {candidate}")
        except Exception as exc:
            last_error = exc
            if _is_transient_error(exc):
                continue
            raise GeminiGenerationError(f"Gemini request failed ({candidate}): {exc}") from exc
    raise GeminiGenerationError(
        f"All candidate Gemini models were unavailable or failed: {last_error}"
    ) from last_error


# --- Validation & Merge Logic ---


def _normalize_section_order(order: list[SectionKey] | None) -> list[SectionKey]:
    valid: list[SectionKey] = []
    for key in order or []:
        if key in DEFAULT_SECTION_ORDER and key not in valid:
            valid.append(key)
    for key in DEFAULT_SECTION_ORDER:
        if key not in valid:
            valid.append(key)
    return valid


_MONTH_MAP = {
    "jan": 1,
    "january": 1,
    "feb": 2,
    "february": 2,
    "mar": 3,
    "march": 3,
    "spring": 3,
    "apr": 4,
    "april": 4,
    "may": 5,
    "jun": 6,
    "june": 6,
    "summer": 6,
    "jul": 7,
    "july": 7,
    "aug": 8,
    "august": 8,
    "sep": 9,
    "sept": 9,
    "september": 9,
    "fall": 9,
    "autumn": 9,
    "oct": 10,
    "october": 10,
    "nov": 11,
    "november": 11,
    "dec": 12,
    "december": 12,
    "winter": 1,
}


def _parse_date_token(token: str, default_month: int) -> tuple[int, int] | None:
    year_match = re.search(r"\b(19\d{2}|20\d{2})\b", token)
    if not year_match:
        return None
    year = int(year_match.group(1))
    month = default_month
    for word in re.findall(r"[a-z]+", token.lower()):
        if word in _MONTH_MAP:
            month = _MONTH_MAP[word]
            break
    return year, month


def _experience_sort_key(date_range: str) -> tuple[int, int, int, int, int, int]:
    """Sort experiences reverse-chronologically, placing Present roles first."""
    text = date_range.strip()
    if not text:
        return (0, 0, 0, 0, 0, 0)
    parts = re.split(r"\s*(?:–|—|-|\bto\b)\s*", text, maxsplit=1, flags=re.IGNORECASE)
    start_raw = parts[0]
    end_raw = parts[1] if len(parts) > 1 else parts[0]

    is_present = 1 if re.search(r"\b(present|current|now)\b", end_raw.lower()) else 0
    start_parsed = _parse_date_token(start_raw, default_month=1)
    if is_present:
        end_parsed = (9999, 12)
    else:
        end_parsed = _parse_date_token(end_raw, default_month=12)

    if not start_parsed and not is_present and not end_parsed:
        return (0, 0, 0, 0, 0, 0)

    end_y, end_m = end_parsed or start_parsed or (0, 0)
    start_y, start_m = start_parsed or end_parsed or (0, 0)
    return (1, is_present, end_y, end_m, start_y, start_m)


def _clean_bullets(bullets: list[str], fallback: list[str]) -> list[str]:
    cleaned = [b.strip().lstrip("•-* ") for b in bullets if b and b.strip()]
    return cleaned if cleaned else list(fallback)


def validate_and_merge_tailored_output(
    llm_output: _LLMTailoredOutput,
    profile: MasterProfile,
    preset: RoleTrackPreset | None,
    target_track: str,
    company: str = "",
    job_description: str = "",
    user_note: str = "",
    density: DensityLevel = "standard",
) -> TailoredResume:
    """Enforce strict job-title allowlist, immutable facts, and preserve omitted items."""
    exp_by_id = {exp.id: exp for exp in profile.experiences}
    proj_by_id = {proj.id: proj for proj in profile.projects}

    included_experiences: list[TailoredExperience] = []
    seen_exp_ids: set[str] = set()
    for pick in llm_output.experiences:
        src = exp_by_id.get(pick.source_id)
        if not src or src.id in seen_exp_ids:
            continue
        seen_exp_ids.add(src.id)
        allowed = src.allowed_titles()
        allowed_map = {t.lower(): t for t in allowed}
        chosen = allowed_map.get(pick.selected_title.strip().lower(), src.primary_title)
        included_experiences.append(
            TailoredExperience(
                source_id=src.id,
                included=True,
                selected_title=chosen,
                allowed_titles=allowed,
                company=src.company,
                location=src.location,
                date_range=src.date_range,
                bullets=_clean_bullets(pick.bullets, src.bullets),
            )
        )

    included_experiences.sort(key=lambda e: _experience_sort_key(e.date_range), reverse=True)

    omitted_experiences = [
        TailoredExperience(
            source_id=exp.id,
            included=False,
            selected_title=exp.primary_title,
            allowed_titles=exp.allowed_titles(),
            company=exp.company,
            location=exp.location,
            date_range=exp.date_range,
            bullets=list(exp.bullets),
        )
        for exp in profile.experiences
        if exp.id not in seen_exp_ids
    ]

    included_projects: list[TailoredProject] = []
    seen_proj_ids: set[str] = set()
    for pick in llm_output.projects:
        src = proj_by_id.get(pick.source_id)
        if not src or src.id in seen_proj_ids:
            continue
        seen_proj_ids.add(src.id)
        included_projects.append(
            TailoredProject(
                source_id=src.id,
                included=True,
                name=src.name,
                url=src.url,
                date_range=src.date_range,
                bullets=_clean_bullets(pick.bullets, src.bullets),
            )
        )

    omitted_projects = [
        TailoredProject(
            source_id=proj.id,
            included=False,
            name=proj.name,
            url=proj.url,
            date_range=proj.date_range,
            bullets=list(proj.bullets),
        )
        for proj in profile.projects
        if proj.id not in seen_proj_ids
    ]

    skills = [
        SkillCategory(
            id=new_id("skill"),
            category=grp.category.strip(),
            items=[item.strip() for item in grp.items if item and item.strip()],
        )
        for grp in llm_output.skills
        if grp.category.strip() and any(i.strip() for i in grp.items)
    ]
    if not skills:
        skills = [s.model_copy(deep=True) for s in profile.skills]

    section_order = _normalize_section_order(preset.section_order if preset else None)
    default_skills_heading = preset.skills_heading if preset else "Technical & Soft Skills"
    skills_heading = llm_output.skills_heading.strip() or default_skills_heading

    label = f"{company.strip()} — {target_track}".strip(" —") if company.strip() else f"General — {target_track}"

    return TailoredResume(
        id="draft",
        label=label,
        target_track=target_track,
        company=company.strip(),
        job_description=job_description.strip(),
        user_note=user_note.strip(),
        density=density,
        section_order=section_order,
        include_summary=llm_output.include_summary,
        summary=llm_output.summary.strip(),
        skills_heading=skills_heading,
        skills=skills,
        experiences=[*included_experiences, *omitted_experiences],
        projects=[*included_projects, *omitted_projects],
        education=[edu.model_copy(deep=True) for edu in profile.education],
        contact=profile.contact.model_copy(deep=True),
        change_summary=ChangeSummary(
            included_rationale=llm_output.change_summary.included_rationale,
            omitted_items=llm_output.change_summary.omitted_items,
            matched_keywords=llm_output.change_summary.matched_keywords,
            jd_gaps=llm_output.change_summary.jd_gaps,
        ),
        updated_at=utc_now_iso(),
    )


# --- Public AI Operations ---


def _find_preset(profile: MasterProfile, target_track: str) -> RoleTrackPreset | None:
    target_lower = target_track.strip().lower()
    for preset in profile.track_presets:
        if preset.id.lower() == target_lower or preset.name.lower() == target_lower:
            return preset
    return None


def tailor_resume(
    profile: MasterProfile,
    target_track: str,
    custom_title: str = "",
    company: str = "",
    job_description: str = "",
    user_note: str = "",
    density: DensityLevel = "standard",
    client: genai.Client | None = None,
) -> TailoredResume:
    """Tailor the Master Profile to a target track and optional job description."""
    effective_track = custom_title.strip() if target_track.lower() == "custom" and custom_title.strip() else target_track.strip()
    preset = _find_preset(profile, effective_track)
    active_client = client or create_genai_client()

    profile_payload = {
        "summary_baseline": profile.summary_baseline,
        "summary_notes": profile.summary_notes,
        "skills": [s.model_dump() for s in profile.skills],
        "experiences": [
            {
                "source_id": exp.id,
                "company": exp.company,
                "location": exp.location,
                "date_range": exp.date_range,
                "allowed_titles": exp.allowed_titles(),
                "tags": exp.tags,
                "bullets": exp.bullets,
                "raw_notes": exp.raw_notes,
            }
            for exp in profile.experiences
        ],
        "projects": [
            {
                "source_id": proj.id,
                "name": proj.name,
                "url": proj.url,
                "tech_stack": proj.tech_stack,
                "date_range": proj.date_range,
                "tags": proj.tags,
                "bullets": proj.bullets,
                "raw_notes": proj.raw_notes,
            }
            for proj in profile.projects
        ],
        "education": [edu.model_dump() for edu in profile.education],
    }

    preset_guidance = (
        f"Track Preset Guidance: {preset.guidance}\n"
        f"Default include_summary: {preset.include_summary}\n"
        f"Default skills_heading: {preset.skills_heading}\n"
        f"Section order will be: {preset.section_order}"
        if preset
        else f"Custom target role: {effective_track}. Tailor skills, experience, and projects tightly to this role."
    )

    prompt = f"""You are an expert technical career coach and resume editor tailoring a recruiter-grade, strictly truthful 1-PAGE US Letter resume.

TARGET ROLE / TRACK: {effective_track}
TARGET COMPANY: {company or "Not specified"}
{preset_guidance}

OPTIONAL JOB DESCRIPTION:
{job_description.strip() or "(None provided — tailor cleanly for the target role track.)"}

USER EXTRA NOTE:
{user_note.strip() or "(None)"}

EDITORIAL & GROUNDING RULES (MUST FOLLOW):
1. PLAN FIRST (`jd_signal_map`): Before selecting sections, extract the 4–6 highest-weight responsibilities, technical requirements, and explicit prerequisites from the Job Description (e.g., backend APIs, client communication, data analysis, cloud deployment, team leadership). Map each requirement to the exact Master Profile `source_id`s across BOTH `experiences` and `projects` that prove it.
2. JD OVERRIDES GENERIC TRACK DEFAULTS: When a Job Description is provided, let the JD's actual priorities decide which roles, projects, `selected_title`, `include_summary`, and skill groups appear — treat the Track Preset as structural guidance, not a rigid filter.
3. ACTIVELY PICK THE BEST APPROVED JOB TITLE: For every selected experience, inspect `allowed_titles` and choose the exact approved string that best aligns with the target role/JD (do NOT lazily keep `primary_title` if an approved alternate fits better). Never invent titles outside `allowed_titles`.
4. MINE `raw_notes` AND ALL PROJECTS DELIBERATELY: Inspect every project's `tech_stack`, `bullets`, and `raw_notes`, and every role's `raw_notes` (e.g., course names, tools and libraries used, team or audience size). Choose the 1–2 projects that provide the strongest direct proof for the JD or target track (never default to a generic portfolio website when an AI, automation, or backend project matches better).
5. LEAD WITH STRONGEST BULLET & SMART 1-PAGE BUDGET: Order bullets within each role so the #1 highest-signal achievement for this JD appears first. Target 3–4 roles + 1–2 projects (only include 5 roles if using 1–2 bullets on supporting roles), keeping total bullets across ALL roles and projects strictly to 10–13 bullets (or 10–12 max when Summary is included) with each bullet <= 160 characters (1–2 lines max) and 2–3 compact skill lines so it fits cleanly on 1 US Letter page at standard 10pt density without overflowing.
6. SUMMARY & ANTI-CLICHÉ DISCIPLINE: If `include_summary` is true, write 2–3 crisp factual lines naming concrete credentials, stack/tools, and verified scope. Never parrot JD buzzwords or clichés ("utility player", "passionate", "rockstar", "go-getter", "hit the ground running").
7. STRICT TRUTHFULNESS & HONEST JD GAPS: Never fabricate companies, dates, degrees, courses/certifications, unverified metrics, or tools absent from the Master Profile JSON below. List missing prerequisites or unbacked JD requirements honestly in `change_summary.jd_gaps` and put unselected roles/projects in `change_summary.omitted_items`.

MASTER PROFILE JSON:
{json.dumps(profile_payload, indent=2)}
"""

    raw_output = _generate_structured(active_client, prompt, _LLMTailoredOutput, temperature=0.25)
    return validate_and_merge_tailored_output(
        llm_output=raw_output,
        profile=profile,
        preset=preset,
        target_track=effective_track,
        company=company,
        job_description=job_description,
        user_note=user_note,
        density=density,
    )


def rewrite_bullet(
    bullet: str,
    source_bullets: list[str],
    raw_notes: str,
    target_track: str,
    job_description: str = "",
    mode: str = "tighten",
    client: genai.Client | None = None,
) -> str:
    """Tighten or reframe a single bullet strictly from its source context."""
    active_client = client or create_genai_client()
    action_instruction = (
        "Shorten this bullet by ~25-35% so it reads crisply on 1-2 lines while keeping its core technical substance and verified metrics."
        if mode == "tighten"
        else "Reframe this bullet to emphasize terminology and impact relevant to the target track and optional job description."
    )
    prompt = f"""Rewrite ONE resume bullet point.

MODE: {mode} — {action_instruction}
TARGET TRACK: {target_track}
OPTIONAL JD:
{job_description.strip() or "(None)"}

CURRENT BULLET:
{bullet}

GROUNDING CONTEXT (ONLY use facts, tools, and metrics supported here):
Original bullets: {json.dumps(source_bullets)}
Raw notes: {raw_notes or "(None)"}

Return a single concise bullet string with no leading bullet symbol.
"""
    result = _generate_structured(active_client, prompt, _LLMBulletOutput, temperature=0.2)
    cleaned = result.bullet.strip().lstrip("•-* ")
    return cleaned or bullet


def autofit_condense(
    resume: TailoredResume,
    profile: MasterProfile,
    overflow_lines: int = 2,
    client: genai.Client | None = None,
) -> TailoredResume:
    """Condense an overflowing tailored resume to fit cleanly on 1 page."""
    active_client = client or create_genai_client()
    exp_by_id = {exp.id: exp for exp in profile.experiences}
    proj_by_id = {proj.id: proj for proj in profile.projects}

    included_exps = [e for e in resume.experiences if e.included]
    omitted_exps = [e for e in resume.experiences if not e.included]
    included_projs = [p for p in resume.projects if p.included]
    omitted_projs = [p for p in resume.projects if not p.included]

    current_payload = {
        "include_summary": resume.include_summary,
        "summary": resume.summary if resume.include_summary else "",
        "skills": [{"category": s.category, "items": s.items} for s in resume.skills],
        "experiences": [
            {
                "source_id": e.source_id,
                "selected_title": e.selected_title,
                "allowed_titles": e.allowed_titles,
                "company": e.company,
                "bullets": e.bullets,
                "raw_notes": exp_by_id[e.source_id].raw_notes if e.source_id in exp_by_id else "",
            }
            for e in included_exps
        ],
        "projects": [
            {
                "source_id": p.source_id,
                "name": p.name,
                "bullets": p.bullets,
                "raw_notes": proj_by_id[p.source_id].raw_notes if p.source_id in proj_by_id else "",
            }
            for p in included_projs
        ],
    }

    prompt = f"""This tailored resume currently OVERFLOWS 1 US Letter page by approximately {overflow_lines} lines.
Condense the wording so it fits comfortably on 1 page while preserving technical signal and strict truthfulness.

TARGET TRACK: {resume.target_track}
RULES:
1. Reduce length by at least {max(overflow_lines + 1, 2)} wrapped lines total across summary, skills, and bullets.
2. Prefer tightening multi-line bullets to crisp 1-line or compact 2-line statements before dropping bullets; if overflow >= 4 lines, you may also drop the weakest bullet on a lower-priority role (keeping >= 2 bullets per included role).
3. Keep the exact `selected_title` from `allowed_titles` (never invent new titles).
4. Never fabricate any facts, tools, or metrics not already in the bullets or raw_notes.
5. Keep all included `source_id`s present unless overflow >= 6 lines and an extra item must be trimmed.

CURRENT RESUME CONTENT:
{json.dumps(current_payload, indent=2)}
"""
    condensed = _generate_structured(active_client, prompt, _LLMAutofitOutput, temperature=0.2)

    inc_exp_map = {e.source_id: e for e in included_exps}
    updated_included_exps: list[TailoredExperience] = []
    seen_exp: set[str] = set()
    for pick in condensed.experiences:
        existing = inc_exp_map.get(pick.source_id)
        if not existing or pick.source_id in seen_exp:
            continue
        seen_exp.add(pick.source_id)
        allowed_map = {t.lower(): t for t in existing.allowed_titles}
        chosen = allowed_map.get(pick.selected_title.strip().lower(), existing.selected_title)
        updated_included_exps.append(
            existing.model_copy(
                update={
                    "selected_title": chosen,
                    "bullets": _clean_bullets(pick.bullets, existing.bullets),
                }
            )
        )
    # Keep the same reverse-chronological order as tailoring, regardless of model output order
    updated_included_exps.sort(key=lambda e: _experience_sort_key(e.date_range), reverse=True)
    # Any included exp the LLM dropped during extreme overflow moves to omitted
    for exp in included_exps:
        if exp.source_id not in seen_exp:
            updated_included_exps.append(exp.model_copy(update={"included": False}))

    inc_proj_map = {p.source_id: p for p in included_projs}
    updated_included_projs: list[TailoredProject] = []
    seen_proj: set[str] = set()
    for pick in condensed.projects:
        existing = inc_proj_map.get(pick.source_id)
        if not existing or pick.source_id in seen_proj:
            continue
        seen_proj.add(pick.source_id)
        updated_included_projs.append(
            existing.model_copy(update={"bullets": _clean_bullets(pick.bullets, existing.bullets)})
        )
    for proj in included_projs:
        if proj.source_id not in seen_proj:
            updated_included_projs.append(proj.model_copy(update={"included": False}))

    new_skills = [
        SkillCategory(
            id=new_id("skill"),
            category=grp.category.strip(),
            items=[i.strip() for i in grp.items if i and i.strip()],
        )
        for grp in condensed.skills
        if grp.category.strip() and any(i.strip() for i in grp.items)
    ]

    return resume.model_copy(
        update={
            "summary": condensed.summary.strip() if resume.include_summary and condensed.summary.strip() else resume.summary,
            "skills": new_skills or resume.skills,
            "experiences": [*updated_included_exps, *omitted_exps],
            "projects": [*updated_included_projs, *omitted_projs],
            "updated_at": utc_now_iso(),
        }
    )


def parse_resume_text_to_profile(
    raw_text: str,
    links: list[str] | None = None,
    client: genai.Client | None = None,
) -> MasterProfile:
    """Parse extracted PDF resume text and annotation links into a MasterProfile."""
    active_client = client or create_genai_client()
    prompt = f"""Extract structured resume data from the resume text and embedded PDF hyperlinks below.
Preserve exact companies, job titles, date ranges, degree details, and bullet points faithfully.
Match extracted hyperlinks (`mailto:`, LinkedIn, portfolio, GitHub, project URLs) to the corresponding contact or project URL fields.

EXTRACTED HYPERLINKS:
{json.dumps(links or [], indent=2)}

RESUME TEXT:
{raw_text}
"""
    extracted = _generate_structured(active_client, prompt, _LLMProfileExtract, temperature=0.1)

    return MasterProfile(
        contact=ContactInfo(**extracted.contact.model_dump()),
        summary_baseline=extracted.summary_baseline.strip(),
        skills=[
            SkillCategory(
                id=new_id("skill"),
                category=s.category.strip(),
                items=[i.strip() for i in s.items if i and i.strip()],
            )
            for s in extracted.skills
            if s.category.strip()
        ],
        experiences=[
            ExperienceEntry(
                id=new_id("exp"),
                company=e.company.strip(),
                location=e.location.strip(),
                date_range=e.date_range.strip(),
                primary_title=e.primary_title.strip(),
                bullets=[b.strip() for b in e.bullets if b and b.strip()],
            )
            for e in extracted.experiences
        ],
        projects=[
            ProjectEntry(
                id=new_id("proj"),
                name=p.name.strip(),
                url=p.url.strip(),
                date_range=p.date_range.strip(),
                bullets=[b.strip() for b in p.bullets if b and b.strip()],
            )
            for p in extracted.projects
        ],
        education=[
            EducationEntry(
                id=new_id("edu"),
                school=ed.school.strip(),
                degree=ed.degree.strip(),
                date_range=ed.date_range.strip(),
                details=ed.details.strip(),
            )
            for ed in extracted.education
        ],
        track_presets=default_track_presets(),
    )
