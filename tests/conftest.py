"""Shared pytest fixtures for Resume Engine."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.models import (
    ContactInfo,
    EducationEntry,
    ExperienceEntry,
    MasterProfile,
    ProjectEntry,
    SkillCategory,
    default_track_presets,
)


@pytest.fixture
def isolated_data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("RESUME_ENGINE_DATA_DIR", str(data_dir))
    return data_dir


@pytest.fixture
def sample_profile() -> MasterProfile:
    return MasterProfile(
        contact=ContactInfo(
            full_name="John Smith",
            location="New York, NY",
            phone="(555) 123-4567",
            email="john@example.com",
            linkedin_url="https://linkedin.com/in/johnsmith",
            portfolio_url="https://johnsmith.dev",
        ),
        summary_baseline="Software developer with full-stack web and client consulting experience.",
        summary_notes="Strong Python, JavaScript, and SQL.",
        skills=[
            SkillCategory(
                id="sk-1",
                category="Languages",
                items=["English", "Spanish"],
            ),
            SkillCategory(
                id="sk-2",
                category="Software & Tools",
                items=["Python", "JavaScript", "SQL", "Git/GitHub", "Microsoft Excel"],
            ),
        ],
        experiences=[
            ExperienceEntry(
                id="exp-1",
                company="Acme Digital",
                date_range="Jan 2024 – Present",
                primary_title="Implementation Specialist",
                alternate_titles=["Solutions Engineer", "Forward Deployed Engineer"],
                tags=["Consulting", "FDE", "SWE"],
                bullets=[
                    "Configured customer accounts and API integrations during onboarding.",
                    "Wrote setup guides that reduced repeat support tickets.",
                ],
                raw_notes="Worked with REST APIs, SQL, and webhooks.",
            ),
            ExperienceEntry(
                id="exp-2",
                company="Mentor Network",
                date_range="Jun 2023 – Present",
                primary_title="Teaching Assistant",
                alternate_titles=["Software Engineering Mentor"],
                tags=["SWE", "FDE"],
                bullets=[
                    "Held weekly office hours for an introductory programming course.",
                    "Graded assignments and gave written feedback on code style.",
                ],
                raw_notes="Python and JavaScript algorithmic problem solving.",
            ),
            ExperienceEntry(
                id="exp-3",
                company="Private Tutoring",
                date_range="Jan 2018 – Dec 2022",
                primary_title="Math Tutor",
                alternate_titles=[],
                tags=["Education"],
                bullets=[
                    "Tutored middle and high school students in algebra and geometry.",
                ],
                raw_notes="",
            ),
        ],
        projects=[
            ProjectEntry(
                id="proj-1",
                name="Pixel Quest",
                url="https://github.com/example/pixel-quest",
                tech_stack=["JavaScript", "HTML/CSS"],
                date_range="",
                tags=["SWE"],
                bullets=[
                    "Built a browser puzzle game in JavaScript with saved progress.",
                    "Added a level editor and keyboard controls.",
                ],
                raw_notes="",
            ),
            ProjectEntry(
                id="proj-2",
                name="Audit CLI",
                url="https://github.com/example/audit-cli",
                tech_stack=["Python", "SQL"],
                date_range="2025",
                tags=["SWE", "FDE"],
                bullets=[
                    "Created a Python CLI that exports SQLite sales metrics to CSV.",
                ],
                raw_notes="",
            ),
        ],
        education=[
            EducationEntry(
                id="edu-1",
                school="City University",
                degree="Bachelor of Science in Information Systems",
                date_range="Sep 2018 - May 2022",
                details="",
            )
        ],
        track_presets=default_track_presets(),
    )
