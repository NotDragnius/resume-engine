"""Tests for Gemini client configuration, fallback, strict allowlist, and PDF import."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app import llm, pdf_import, storage
from app.models import ContactInfo, ExperienceEntry, MasterProfile, ProjectEntry, SkillCategory


def test_create_genai_client_default_and_vertex(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: list[dict] = []

    class FakeClient:
        def __init__(self, **kwargs):
            captured.append(kwargs)

    monkeypatch.setattr(llm.genai, "Client", FakeClient)
    monkeypatch.setenv("GEMINI_API_KEY", "AQ.test-key")
    monkeypatch.setenv("GEMINI_VERTEXAI", "false")

    llm.create_genai_client()
    assert captured[-1] == {"api_key": "AQ.test-key"}

    llm.create_genai_client(vertexai=True)
    assert captured[-1] == {"vertexai": True, "api_key": "AQ.test-key"}


def test_create_genai_client_requires_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "")
    with pytest.raises(llm.GeminiConfigError):
        llm.create_genai_client()


def test_strict_allowlist_and_immutable_facts(sample_profile: MasterProfile) -> None:
    raw_output = llm._LLMTailoredOutput(
        include_summary=False,
        summary="",
        skills_heading="Technical Skills",
        skills=[llm._LLMSkillGroup(category="Programming", items=["Python", "JavaScript", "SQL"])],
        experiences=[
            llm._LLMExperiencePick(
                source_id="exp-1",
                selected_title="solutions engineer",  # matches allowlist case-insensitively
                bullets=["Set up customer API integrations during onboarding."],
            ),
            llm._LLMExperiencePick(
                source_id="exp-2",
                selected_title="VP of Engineering",  # NOT in allowlist! Must fall back
                bullets=["Held office hours for programming students."],
            ),
            llm._LLMExperiencePick(
                source_id="exp-invented-id",  # unknown ID! Must be ignored
                selected_title="Staff Engineer",
                bullets=["Hallucinated role"],
            ),
        ],
        projects=[
            llm._LLMProjectPick(
                source_id="proj-1",
                bullets=["Added a level editor to a browser puzzle game."],
            )
        ],
        change_summary=llm._LLMChangeSummary(
            included_rationale=["Focused on SWE signal"],
            omitted_items=["Math Tutor", "Audit CLI"],
            matched_keywords=["Python", "JavaScript"],
            jd_gaps=["Kubernetes"],
        ),
    )

    preset = sample_profile.track_presets[0]
    merged = llm.validate_and_merge_tailored_output(
        llm_output=raw_output,
        profile=sample_profile,
        preset=preset,
        target_track="SWE",
        company="Stripe",
    )

    included_exps = [e for e in merged.experiences if e.included]
    omitted_exps = [e for e in merged.experiences if not e.included]
    assert len(included_exps) == 2
    assert included_exps[0].selected_title == "Solutions Engineer"
    assert included_exps[0].company == "Acme Digital"
    assert included_exps[1].selected_title == "Teaching Assistant"  # strict fallback!

    # Omitted role (exp-3 Math Tutor) preserved so user can toggle back in
    assert [e.source_id for e in omitted_exps] == ["exp-3"]
    assert omitted_exps[0].company == "Private Tutoring"

    # Omitted project (proj-2 Audit CLI) preserved
    assert [p.source_id for p in merged.projects if p.included] == ["proj-1"]
    assert [p.source_id for p in merged.projects if not p.included] == ["proj-2"]


def test_reverse_chronological_sort_places_present_first(
    sample_profile: MasterProfile,
) -> None:
    sample_profile.experiences[0].date_range = "Jan 2024 – Present"
    sample_profile.experiences[1].date_range = "Jun 2023 – Present"
    sample_profile.experiences[2].date_range = "Mar 2022 – Dec 2022"

    raw_output = llm._LLMTailoredOutput(
        include_summary=False,
        skills=[llm._LLMSkillGroup(category="Languages", items=["Python"])],
        experiences=[
            llm._LLMExperiencePick(source_id="exp-1", selected_title="Solutions Engineer", bullets=["B1"]),
            llm._LLMExperiencePick(source_id="exp-3", selected_title="Math Tutor", bullets=["B3"]),
            llm._LLMExperiencePick(source_id="exp-2", selected_title="Teaching Assistant", bullets=["B2"]),
        ],
        projects=[],
    )

    merged = llm.validate_and_merge_tailored_output(
        llm_output=raw_output,
        profile=sample_profile,
        preset=sample_profile.track_presets[0],
        target_track="SWE",
    )
    included_ids = [e.source_id for e in merged.experiences if e.included]
    assert included_ids == ["exp-1", "exp-2", "exp-3"]


def test_generate_structured_falls_back_on_503(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_MODEL", "gemini-3.8-flash")
    calls: list[str] = []

    def fake_generate_content(model, contents, config):
        calls.append(model)
        if model == "gemini-3.8-flash":
            raise RuntimeError("503 UNAVAILABLE: high demand")
        return SimpleNamespace(parsed=llm._LLMBulletOutput(bullet="Tightened grounded bullet."))

    fake_client = SimpleNamespace(models=SimpleNamespace(generate_content=fake_generate_content))
    res = llm._generate_structured(fake_client, "prompt", llm._LLMBulletOutput)
    assert res.bullet == "Tightened grounded bullet."
    assert calls[0] == "gemini-3.8-flash"
    assert calls[1] == "gemini-3.6-flash"


def test_tailor_rewrite_and_autofit_with_mocked_client(sample_profile: MasterProfile) -> None:
    tailor_parsed = llm._LLMTailoredOutput(
        include_summary=False,
        summary="",
        skills_heading="Technical Skills",
        skills=[llm._LLMSkillGroup(category="Languages & Tools", items=["Python", "JavaScript", "SQL"])],
        experiences=[
            llm._LLMExperiencePick(
                source_id="exp-1",
                selected_title="Forward Deployed Engineer",
                bullets=["Configured customer accounts and API integrations."],
            )
        ],
        projects=[
            llm._LLMProjectPick(
                source_id="proj-1",
                bullets=["Built a browser puzzle game in JavaScript."],
            )
        ],
    )
    bullet_parsed = llm._LLMBulletOutput(bullet="Configured customer API integrations.")
    autofit_parsed = llm._LLMAutofitOutput(
        summary="",
        skills=[llm._LLMSkillGroup(category="Skills", items=["Python", "JavaScript"])],
        experiences=[
            llm._LLMExperiencePick(
                source_id="exp-1",
                selected_title="Illegal Invented Title",
                bullets=["Set up customer integrations."],
            )
        ],
        projects=[],
    )

    mock_models = MagicMock()
    mock_models.generate_content.side_effect = [
        SimpleNamespace(parsed=tailor_parsed),
        SimpleNamespace(parsed=bullet_parsed),
        SimpleNamespace(parsed=autofit_parsed),
    ]
    fake_client = SimpleNamespace(models=mock_models)

    tailored = llm.tailor_resume(sample_profile, target_track="FDE", client=fake_client)
    assert tailored.experiences[0].selected_title == "Forward Deployed Engineer"

    rewritten = llm.rewrite_bullet(
        bullet="Configured customer accounts and API integrations.",
        source_bullets=sample_profile.experiences[0].bullets,
        raw_notes=sample_profile.experiences[0].raw_notes,
        target_track="FDE",
        mode="tighten",
        client=fake_client,
    )
    assert rewritten == "Configured customer API integrations."

    fitted = llm.autofit_condense(tailored, sample_profile, overflow_lines=2, client=fake_client)
    # Invalid title during autofit falls back cleanly to prior valid selected_title
    assert fitted.experiences[0].selected_title == "Forward Deployed Engineer"
    assert fitted.experiences[0].bullets == ["Set up customer integrations."]


def test_merge_profiles_preserves_existing_extra_roles(sample_profile: MasterProfile) -> None:
    imported = MasterProfile(
        contact=ContactInfo(full_name="Different Name", github_url="https://github.com/johnsmith"),
        skills=[SkillCategory(category="Software & Tools", items=["Python", "Docker"])],
        experiences=[
            ExperienceEntry(
                company="Acme Digital",  # duplicate of exp-1
                date_range="Jan 2024 – Present",
                primary_title="Implementation Specialist",
                bullets=["Should not overwrite raw notes or alternates"],
            ),
            ExperienceEntry(
                company="New Corp",
                date_range="2024",
                primary_title="SWE Intern",
                bullets=["Built REST endpoints in FastAPI."],
            ),
        ],
        projects=[ProjectEntry(name="New Project", bullets=["Did something cool."])],
    )

    merged = pdf_import.merge_profiles(sample_profile, imported)
    assert merged.contact.full_name == "John Smith"  # unchanged
    assert merged.contact.github_url == "https://github.com/johnsmith"  # filled in
    assert len(merged.experiences) == 4  # added New Corp without overwriting Acme Digital
    assert merged.experiences[0].alternate_titles == ["Solutions Engineer", "Forward Deployed Engineer"]
    assert "Docker" in merged.skills[1].items
    assert len(merged.projects) == 3


def test_autofit_keeps_reverse_chronological_order(sample_profile: MasterProfile) -> None:
    resume = storage.profile_to_initial_resume(sample_profile)
    autofit_parsed = llm._LLMAutofitOutput(
        summary="",
        skills=[],
        experiences=[
            # Model returns roles out of date order; autofit must restore it.
            llm._LLMExperiencePick(source_id="exp-3", selected_title="Math Tutor", bullets=["B3"]),
            llm._LLMExperiencePick(source_id="exp-1", selected_title="Implementation Specialist", bullets=["B1"]),
            llm._LLMExperiencePick(source_id="exp-2", selected_title="Teaching Assistant", bullets=["B2"]),
        ],
        projects=[],
    )
    mock_models = MagicMock()
    mock_models.generate_content.return_value = SimpleNamespace(parsed=autofit_parsed)
    fake_client = SimpleNamespace(models=mock_models)

    fitted = llm.autofit_condense(resume, sample_profile, overflow_lines=2, client=fake_client)
    included_ids = [e.source_id for e in fitted.experiences if e.included]
    assert included_ids == ["exp-1", "exp-2", "exp-3"]
