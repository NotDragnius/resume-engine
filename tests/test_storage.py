"""Tests for atomic local JSON storage and ID sanitization."""

from __future__ import annotations

from pathlib import Path

import pytest

from app import storage


def test_profile_save_and_load(isolated_data_dir: Path, sample_profile) -> None:
    empty = storage.load_profile()
    assert empty.experiences == []
    assert [p.name for p in empty.track_presets] == ["SWE", "FDE", "Consulting"]

    storage.save_profile(sample_profile)
    loaded = storage.load_profile()
    assert loaded.contact.full_name == "John Smith"
    assert len(loaded.experiences) == 3
    assert loaded.experiences[0].alternate_titles == [
        "Solutions Engineer",
        "Forward Deployed Engineer",
    ]


def test_draft_save_and_load(isolated_data_dir: Path, sample_profile) -> None:
    assert storage.load_draft() is None
    initial = storage.profile_to_initial_resume(sample_profile)
    saved = storage.save_draft(initial)
    assert saved.id == "draft"
    loaded = storage.load_draft()
    assert loaded is not None
    assert loaded.contact.email == "john@example.com"


def test_saved_resumes_crud(isolated_data_dir: Path, sample_profile) -> None:
    resume = storage.profile_to_initial_resume(sample_profile)
    resume.target_track = "FDE"
    resume.company = "Stripe"
    resume.job_description = "Build customer integrations."

    snap = storage.save_resume_snapshot(resume, label="Stripe — FDE")
    assert snap.id.startswith("stripe-fde-")

    items = storage.list_saved_resumes()
    assert len(items) == 1
    assert items[0].label == "Stripe — FDE"
    assert items[0].has_jd is True

    fetched = storage.load_saved_resume(snap.id)
    assert fetched is not None
    assert fetched.company == "Stripe"

    assert storage.delete_saved_resume(snap.id) is True
    assert storage.delete_saved_resume(snap.id) is False
    assert storage.list_saved_resumes() == []


def test_save_resume_snapshot_updates_matching_label_in_place(
    isolated_data_dir: Path, sample_profile
) -> None:
    first = storage.profile_to_initial_resume(sample_profile)
    first.id = "res-1111"
    first.summary = "Original summary"
    saved1 = storage.save_resume_snapshot(first, label="General - Consulting")

    second = storage.profile_to_initial_resume(sample_profile)
    second.id = "res-2222"
    second.summary = "Updated summary"
    saved2 = storage.save_resume_snapshot(second, label="general - consulting")

    assert saved2.id == saved1.id
    assert len(storage.list_saved_resumes()) == 1
    loaded = storage.load_saved_resume(saved1.id)
    assert loaded is not None
    assert loaded.summary == "Updated summary"

    third = storage.profile_to_initial_resume(sample_profile)
    third.id = "res-3333"
    saved3 = storage.save_resume_snapshot(third, label="General - SWE")
    assert saved3.id != saved1.id
    assert len(storage.list_saved_resumes()) == 2


@pytest.mark.parametrize("bad_id", ["../secret", "foo/bar", "a b", "bad.json", ""])
def test_sanitize_id_rejects_traversal(bad_id: str) -> None:
    with pytest.raises(ValueError):
        storage.sanitize_id(bad_id)
