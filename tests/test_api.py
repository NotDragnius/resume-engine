"""FastAPI endpoint integration tests."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import llm, main, storage
from app.models import MasterProfile, TailoredExperience


@pytest.fixture
def client(isolated_data_dir: Path, sample_profile: MasterProfile) -> TestClient:
    storage.save_profile(sample_profile)
    return TestClient(main.app)


def test_health_and_profile_endpoints(client: TestClient) -> None:
    index_resp = client.get("/")
    assert index_resp.status_code == 200
    assert "Resume Engine" in index_resp.text
    assert client.get("/static/app.css").status_code == 200
    assert client.get("/static/app.js").status_code == 200

    resp = client.get("/api/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["browser_available"] is True

    prof = client.get("/api/profile").json()
    assert prof["contact"]["full_name"] == "John Smith"

    prof["contact"]["location"] = "Brooklyn, NY"
    updated = client.put("/api/profile", json=prof)
    assert updated.status_code == 200
    assert updated.json()["contact"]["location"] == "Brooklyn, NY"


def test_tailor_rewrite_autofit_and_export_flow(
    client: TestClient,
    sample_profile: MasterProfile,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    initial = storage.profile_to_initial_resume(sample_profile)

    monkeypatch.setattr(llm, "tailor_resume", lambda **kwargs: initial)
    tailor_resp = client.post(
        "/api/tailor",
        json={"target_track": "SWE", "company": "Stripe", "job_description": "Python SWE"},
    )
    assert tailor_resp.status_code == 200
    draft = tailor_resp.json()
    assert draft["contact"]["full_name"] == "John Smith"

    monkeypatch.setattr(llm, "rewrite_bullet", lambda **kwargs: "Compact grounded bullet.")
    rw_resp = client.post(
        "/api/rewrite-bullet",
        json={
            "source_type": "experience",
            "source_id": "exp-1",
            "bullet": "Long bullet",
            "target_track": "SWE",
            "mode": "tighten",
        },
    )
    assert rw_resp.status_code == 200
    assert rw_resp.json()["bullet"] == "Compact grounded bullet."

    monkeypatch.setattr(llm, "autofit_condense", lambda **kwargs: initial)
    fit_resp = client.post("/api/autofit", json={"resume": draft, "overflow_lines": 2})
    assert fit_resp.status_code == 200

    prev_resp = client.post("/api/render-preview", json={"resume": draft})
    assert prev_resp.status_code == 200
    assert "John Smith" in prev_resp.json()["root_html"]

    # 1-page PDF export succeeds
    pdf_resp = client.post("/api/export-pdf", json={"resume": draft})
    assert pdf_resp.status_code == 200
    assert pdf_resp.headers["content-type"] == "application/pdf"
    assert pdf_resp.headers["x-page-count"] == "1"

    # Overflowing resume blocked with 409 unless allow_overflow=True
    big_draft = storage.profile_to_initial_resume(sample_profile)
    for idx in range(12):
        big_draft.experiences.append(
            TailoredExperience(
                source_id=f"big-{idx}",
                included=True,
                selected_title="Engineer",
                allowed_titles=["Engineer"],
                company=f"MegaCorp {idx}",
                date_range="2020-2025",
                bullets=["Bullet one " * 12, "Bullet two " * 12, "Bullet three " * 12],
            )
        )
    overflow_resp = client.post("/api/export-pdf", json={"resume": big_draft.model_dump(mode="json")})
    assert overflow_resp.status_code == 409
    assert overflow_resp.json()["page_count"] > 1


def test_saved_resumes_api_crud(client: TestClient, sample_profile: MasterProfile) -> None:
    resume = storage.profile_to_initial_resume(sample_profile)
    save_resp = client.post(
        "/api/resumes",
        json={"resume": resume.model_dump(mode="json"), "label": "Stripe — FDE"},
    )
    assert save_resp.status_code == 200
    snap_id = save_resp.json()["id"]

    list_resp = client.get("/api/resumes")
    assert list_resp.status_code == 200
    assert len(list_resp.json()) == 1

    get_resp = client.get(f"/api/resumes/{snap_id}")
    assert get_resp.status_code == 200
    assert get_resp.json()["label"] == "Stripe — FDE"

    del_resp = client.delete(f"/api/resumes/{snap_id}")
    assert del_resp.status_code == 200
    assert client.get(f"/api/resumes/{snap_id}").status_code == 404


def test_export_pdf_handles_unicode_label(
    client: TestClient, sample_profile: MasterProfile
) -> None:
    resume = storage.profile_to_initial_resume(sample_profile)
    resume.label = "General — Consulting (Café)"

    resp = client.post("/api/export-pdf", json={"resume": resume.model_dump(mode="json")})
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "application/pdf"
    assert resp.headers["x-page-count"] == "1"
    disp = resp.headers["content-disposition"]
    assert "General - Consulting (Cafe).pdf" in disp
