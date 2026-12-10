"""PDF resume import using pypdf text + /Annots link extraction and non-destructive merge."""

from __future__ import annotations

import io
from google import genai
from pypdf import PdfReader

from app.llm import parse_resume_text_to_profile
from app.models import MasterProfile


def extract_pdf_text_and_links(pdf_bytes: bytes) -> tuple[str, list[str]]:
    """Extract text and unique clickable annotation URIs from PDF bytes."""
    reader = PdfReader(io.BytesIO(pdf_bytes))
    pages_text: list[str] = []
    links: list[str] = []
    seen_links: set[str] = set()

    for page in reader.pages:
        try:
            text = page.extract_text(extraction_mode="layout") or ""
        except Exception:
            text = page.extract_text() or ""
        if not text.strip():
            text = page.extract_text() or ""
        if text.strip():
            pages_text.append(text)

        annots = page.get("/Annots") or []
        for annot_ref in annots:
            try:
                annot = annot_ref.get_object()
                action = annot.get("/A")
                if action is None:
                    continue
                action_obj = action.get_object()
                uri = action_obj.get("/URI")
                if uri:
                    uri_str = str(uri).strip()
                    if uri_str and uri_str not in seen_links:
                        seen_links.add(uri_str)
                        links.append(uri_str)
            except Exception:
                continue

    return "\n\n".join(pages_text).strip(), links


def import_resume_pdf(
    pdf_bytes: bytes,
    client: genai.Client | None = None,
) -> MasterProfile:
    """Parse an uploaded resume PDF into a MasterProfile preview."""
    raw_text, links = extract_pdf_text_and_links(pdf_bytes)
    if not raw_text:
        raise ValueError("Could not extract readable text from the uploaded PDF.")
    return parse_resume_text_to_profile(raw_text, links=links, client=client)


def merge_profiles(existing: MasterProfile, imported: MasterProfile) -> MasterProfile:
    """Non-destructively merge an imported resume profile into an existing MasterProfile."""
    merged = existing.model_copy(deep=True)

    # Fill missing contact fields without overwriting user edits
    for field in (
        "full_name",
        "location",
        "phone",
        "email",
        "linkedin_url",
        "portfolio_url",
        "github_url",
    ):
        if not getattr(merged.contact, field).strip():
            setattr(merged.contact, field, getattr(imported.contact, field).strip())

    if not merged.summary_baseline.strip() and imported.summary_baseline.strip():
        merged.summary_baseline = imported.summary_baseline.strip()

    # Merge skill categories
    skill_by_cat = {s.category.strip().lower(): s for s in merged.skills}
    for imp_skill in imported.skills:
        key = imp_skill.category.strip().lower()
        if not key:
            continue
        if key in skill_by_cat:
            target = skill_by_cat[key]
            existing_items = {i.strip().lower() for i in target.items}
            for item in imp_skill.items:
                if item.strip() and item.strip().lower() not in existing_items:
                    target.items.append(item.strip())
                    existing_items.add(item.strip().lower())
        else:
            copied = imp_skill.model_copy(deep=True)
            merged.skills.append(copied)
            skill_by_cat[key] = copied

    # Merge experiences (match by company + date_range)
    existing_exp_keys = {
        (e.company.strip().lower(), e.date_range.strip().lower())
        for e in merged.experiences
    }
    for imp_exp in imported.experiences:
        exp_key = (imp_exp.company.strip().lower(), imp_exp.date_range.strip().lower())
        if exp_key not in existing_exp_keys:
            merged.experiences.append(imp_exp.model_copy(deep=True))
            existing_exp_keys.add(exp_key)

    # Merge projects (match by name)
    existing_proj_names = {p.name.strip().lower() for p in merged.projects}
    for imp_proj in imported.projects:
        if imp_proj.name.strip().lower() not in existing_proj_names:
            merged.projects.append(imp_proj.model_copy(deep=True))
            existing_proj_names.add(imp_proj.name.strip().lower())

    # Merge education (match by school + degree)
    existing_edu_keys = {
        (ed.school.strip().lower(), ed.degree.strip().lower())
        for ed in merged.education
    }
    for imp_edu in imported.education:
        edu_key = (imp_edu.school.strip().lower(), imp_edu.degree.strip().lower())
        if edu_key not in existing_edu_keys:
            merged.education.append(imp_edu.model_copy(deep=True))
            existing_edu_keys.add(edu_key)

    return merged
