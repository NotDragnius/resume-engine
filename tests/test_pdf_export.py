"""Tests for HTML resume rendering and real headless Chrome/Edge PDF export."""

from __future__ import annotations

import io
from pypdf import PdfReader

from app import pdf_export, pdf_import, storage
from app.models import MasterProfile, TailoredExperience


def test_render_resume_html_respects_section_order_and_div_balance(sample_profile: MasterProfile) -> None:
    resume = storage.profile_to_initial_resume(sample_profile)
    resume.section_order = ["education", "projects", "experience", "skills", "summary"]
    resume.include_summary = False

    full_html, root_html = pdf_export.render_resume_html(resume)
    assert "Professional Summary" not in full_html
    assert full_html.index("Education") < full_html.index("Project Experience")
    assert full_html.index("Project Experience") < full_html.index("Professional Experience")
    assert root_html.startswith('<div id="resume-root"')
    assert root_html.count("<div") == root_html.count("</div>")


def test_real_headless_pdf_export_one_page_and_links(sample_profile: MasterProfile) -> None:
    resume = storage.profile_to_initial_resume(sample_profile)
    pdf_bytes, page_count = pdf_export.export_resume_pdf(resume)

    assert page_count == 1
    reader = PdfReader(io.BytesIO(pdf_bytes))
    text = reader.pages[0].extract_text() or ""
    assert "John Smith" in text
    assert "Acme Digital" in text

    _, extracted_links = pdf_import.extract_pdf_text_and_links(pdf_bytes)
    assert any("mailto:john@example.com" in link for link in extracted_links)
    assert any("linkedin.com/in/johnsmith" in link for link in extracted_links)
    assert any("github.com/example/pixel-quest" in link for link in extracted_links)


def test_real_headless_pdf_detects_overflow(sample_profile: MasterProfile) -> None:
    resume = storage.profile_to_initial_resume(sample_profile)
    # Duplicate lots of long roles to guarantee > 1 page overflow
    for idx in range(12):
        resume.experiences.append(
            TailoredExperience(
                source_id=f"extra-{idx}",
                included=True,
                selected_title="Software Engineer",
                allowed_titles=["Software Engineer"],
                company=f"Overflow Company {idx}",
                date_range="Jan 2022 – Dec 2024",
                bullets=[
                    "Engineered high-throughput microservices and distributed event pipelines across multiple regions.",
                    "Architected automated integration testing frameworks reducing release regressions across teams.",
                    "Collaborated with product designers and enterprise stakeholders to deliver complex dashboards.",
                ],
            )
        )

    _, page_count = pdf_export.export_resume_pdf(resume)
    assert page_count > 1
