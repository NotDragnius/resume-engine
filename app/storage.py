"""Local JSON storage with atomic writes and path-safe resume snapshot IDs."""

from __future__ import annotations

import json
import os
import re
import tempfile
from pathlib import Path

from app.config import get_data_dir
from app.models import (
    MasterProfile,
    SavedResumeSummary,
    TailoredExperience,
    TailoredProject,
    TailoredResume,
    default_track_presets,
    new_id,
    utc_now_iso,
)

SAFE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,80}$")


def sanitize_id(value: str) -> str:
    """Validate an identifier used in filenames to prevent path traversal."""
    cleaned = value.strip()
    if not SAFE_ID_RE.match(cleaned):
        raise ValueError(f"Invalid identifier: {value!r}")
    return cleaned


def slugify_label(label: str) -> str:
    """Create a filename-safe snapshot ID from a label."""
    slug = re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-")[:48]
    prefix = slug or "resume"
    return new_id(prefix)


def _resolve_dirs(data_dir: Path | None = None) -> tuple[Path, Path, Path, Path]:
    base = data_dir or get_data_dir()
    resumes_dir = base / "resumes"
    base.mkdir(parents=True, exist_ok=True)
    resumes_dir.mkdir(parents=True, exist_ok=True)
    return base, resumes_dir, base / "profile.json", base / "draft.json"


def _atomic_write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.stem}-", suffix=".tmp", dir=path.parent)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=2, ensure_ascii=False)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, path)
    finally:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


def _read_json(path: Path) -> dict | None:
    if not path.exists():
        return None
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def load_profile(data_dir: Path | None = None) -> MasterProfile:
    """Load the Master Profile or return a blank profile with default track presets."""
    _, _, profile_path, _ = _resolve_dirs(data_dir)
    data = _read_json(profile_path)
    if data is None:
        return MasterProfile(track_presets=default_track_presets())
    profile = MasterProfile.model_validate(data)
    if not profile.track_presets:
        profile.track_presets = default_track_presets()
    return profile


def save_profile(profile: MasterProfile, data_dir: Path | None = None) -> MasterProfile:
    """Persist the Master Profile atomically."""
    _, _, profile_path, _ = _resolve_dirs(data_dir)
    if not profile.track_presets:
        profile.track_presets = default_track_presets()
    _atomic_write_json(profile_path, profile.model_dump(mode="json"))
    return profile


def profile_to_initial_resume(profile: MasterProfile) -> TailoredResume:
    """Build a baseline TailoredResume directly from the Master Profile when no draft exists."""
    first_track = profile.track_presets[0].name if profile.track_presets else "SWE"
    return TailoredResume(
        id="draft",
        label="Current Draft",
        target_track=first_track,
        density="standard",
        section_order=["summary", "skills", "experience", "projects", "education"],
        include_summary=bool(profile.summary_baseline.strip()),
        summary=profile.summary_baseline,
        skills_heading="Technical & Soft Skills",
        skills=[s.model_copy(deep=True) for s in profile.skills],
        experiences=[
            TailoredExperience(
                source_id=exp.id,
                included=True,
                selected_title=exp.primary_title,
                allowed_titles=exp.allowed_titles(),
                company=exp.company,
                location=exp.location,
                date_range=exp.date_range,
                bullets=list(exp.bullets),
            )
            for exp in profile.experiences
        ],
        projects=[
            TailoredProject(
                source_id=proj.id,
                included=True,
                name=proj.name,
                url=proj.url,
                date_range=proj.date_range,
                bullets=list(proj.bullets),
            )
            for proj in profile.projects
        ],
        education=[edu.model_copy(deep=True) for edu in profile.education],
        contact=profile.contact.model_copy(deep=True),
    )


def load_draft(data_dir: Path | None = None) -> TailoredResume | None:
    """Load the active working draft, or None if none has been saved yet."""
    _, _, _, draft_path = _resolve_dirs(data_dir)
    data = _read_json(draft_path)
    if data is None:
        return None
    return TailoredResume.model_validate(data)


def save_draft(resume: TailoredResume, data_dir: Path | None = None) -> TailoredResume:
    """Persist the active working draft atomically."""
    _, _, _, draft_path = _resolve_dirs(data_dir)
    updated = resume.model_copy(update={"updated_at": utc_now_iso()})
    _atomic_write_json(draft_path, updated.model_dump(mode="json"))
    return updated


def list_saved_resumes(data_dir: Path | None = None) -> list[SavedResumeSummary]:
    """List saved resume snapshots sorted newest-first."""
    _, resumes_dir, _, _ = _resolve_dirs(data_dir)
    summaries: list[SavedResumeSummary] = []
    for path in resumes_dir.glob("*.json"):
        data = _read_json(path)
        if not data:
            continue
        resume = TailoredResume.model_validate(data)
        summaries.append(
            SavedResumeSummary(
                id=resume.id,
                label=resume.label or f"{resume.company or 'General'} — {resume.target_track}",
                target_track=resume.target_track,
                company=resume.company,
                has_jd=bool(resume.job_description.strip()),
                density=resume.density,
                updated_at=resume.updated_at,
            )
        )
    summaries.sort(key=lambda item: item.updated_at, reverse=True)
    return summaries


def load_saved_resume(resume_id: str, data_dir: Path | None = None) -> TailoredResume | None:
    """Load a saved resume snapshot by ID."""
    safe_id = sanitize_id(resume_id)
    _, resumes_dir, _, _ = _resolve_dirs(data_dir)
    data = _read_json(resumes_dir / f"{safe_id}.json")
    if data is None:
        return None
    return TailoredResume.model_validate(data)


def save_resume_snapshot(
    resume: TailoredResume,
    label: str = "",
    data_dir: Path | None = None,
) -> TailoredResume:
    """Save a named resume snapshot under data/resumes/, updating in-place on label match."""
    _, resumes_dir, _, _ = _resolve_dirs(data_dir)
    final_label = label.strip() or resume.label.strip() or (
        f"{resume.company} — {resume.target_track}" if resume.company.strip() else resume.target_track
    )
    existing_match = next(
        (
            item.id
            for item in list_saved_resumes(data_dir)
            if item.label.strip().lower() == final_label.lower()
        ),
        None,
    )
    candidate_id = sanitize_id(resume.id) if resume.id and resume.id != "draft" else ""
    if existing_match and (not candidate_id or not (resumes_dir / f"{candidate_id}.json").exists()):
        final_id = existing_match
    elif candidate_id:
        final_id = candidate_id
    else:
        final_id = slugify_label(final_label)

    snapshot = resume.model_copy(
        update={
            "id": final_id,
            "label": final_label,
            "updated_at": utc_now_iso(),
        }
    )
    _atomic_write_json(resumes_dir / f"{final_id}.json", snapshot.model_dump(mode="json"))
    return snapshot


def delete_saved_resume(resume_id: str, data_dir: Path | None = None) -> bool:
    """Delete a saved resume snapshot by ID."""
    safe_id = sanitize_id(resume_id)
    _, resumes_dir, _, _ = _resolve_dirs(data_dir)
    target = resumes_dir / f"{safe_id}.json"
    if not target.exists():
        return False
    target.unlink()
    return True
