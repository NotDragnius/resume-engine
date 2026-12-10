"""HTML resume rendering and headless Chrome/Edge PDF export with 1-page verification."""

from __future__ import annotations

import io
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape
from pypdf import PdfReader

from app.config import TEMPLATES_DIR
from app.models import TailoredResume

_jinja_env = Environment(
    loader=FileSystemLoader(str(TEMPLATES_DIR)),
    autoescape=select_autoescape(["html", "xml"]),
)


class PdfExportError(RuntimeError):
    """Raised when headless browser discovery or PDF printing fails."""


def normalize_href(url: str) -> str:
    """Ensure web URLs include a valid scheme for clickable PDF links."""
    raw = url.strip()
    if not raw:
        return ""
    if raw.startswith(("http://", "https://", "mailto:", "tel:")):
        return raw
    return f"https://{raw}"


def display_url(url: str) -> str:
    """Format a URL cleanly without protocol prefix or trailing slash."""
    cleaned = re.sub(r"^https?://", "", url.strip(), flags=re.IGNORECASE)
    cleaned = re.sub(r"^mailto:", "", cleaned, flags=re.IGNORECASE)
    return cleaned.rstrip("/")


def _build_contact_parts(resume: TailoredResume) -> list[dict[str, str]]:
    c = resume.contact
    parts: list[dict[str, str]] = []
    if c.location.strip():
        parts.append({"label": c.location.strip(), "href": ""})
    if c.phone.strip():
        parts.append({"label": c.phone.strip(), "href": ""})
    if c.email.strip():
        email = c.email.strip()
        parts.append({"label": email, "href": f"mailto:{email}"})
    if c.linkedin_url.strip():
        parts.append(
            {
                "label": display_url(c.linkedin_url),
                "href": normalize_href(c.linkedin_url),
            }
        )
    if c.portfolio_url.strip():
        parts.append(
            {
                "label": display_url(c.portfolio_url),
                "href": normalize_href(c.portfolio_url),
            }
        )
    if c.github_url.strip():
        parts.append(
            {
                "label": display_url(c.github_url),
                "href": normalize_href(c.github_url),
            }
        )
    return parts


def render_resume_html(resume: TailoredResume) -> tuple[str, str]:
    """Render full HTML document and the inner #resume-root HTML block."""
    template = _jinja_env.get_template("resume.html")

    included_experiences = [exp for exp in resume.experiences if exp.included]
    included_projects = [
        {
            "name": proj.name,
            "url": proj.url,
            "href": normalize_href(proj.url) if proj.url.strip() else "",
            "display_url": display_url(proj.url) if proj.url.strip() else "",
            "date_range": proj.date_range,
            "bullets": proj.bullets,
        }
        for proj in resume.projects
        if proj.included
    ]

    full_html = template.render(
        resume=resume,
        contact_parts=_build_contact_parts(resume),
        included_experiences=included_experiences,
        included_projects=included_projects,
    )

    match = re.search(
        r'(<div id="resume-root".*?</div>\s*)</body>',
        full_html,
        flags=re.DOTALL,
    )
    root_html = match.group(1).strip() if match else full_html
    return full_html, root_html


def find_headless_browser() -> Path:
    """Locate Chrome or Edge on Windows/Unix for headless PDF generation."""
    env_override = os.environ.get("RESUME_HEADLESS_BROWSER", "").strip()
    candidates: list[Path] = []
    if env_override:
        candidates.append(Path(env_override))

    local_app = os.environ.get("LOCALAPPDATA", "")
    windows_paths = [
        Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
        Path(r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"),
        Path(local_app) / "Google" / "Chrome" / "Application" / "chrome.exe" if local_app else Path(),
        Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
        Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
    ]
    candidates.extend([p for p in windows_paths if str(p) != "."])

    for cmd in ("chrome", "google-chrome", "chromium", "msedge"):
        resolved = shutil.which(cmd)
        if resolved:
            candidates.append(Path(resolved))

    for candidate in candidates:
        if candidate.is_file():
            return candidate

    raise PdfExportError(
        "Could not find Google Chrome or Microsoft Edge for PDF export. "
        "Install Chrome/Edge or set RESUME_HEADLESS_BROWSER."
    )


def export_resume_pdf(resume: TailoredResume) -> tuple[bytes, int]:
    """Render the resume HTML to PDF via headless Chrome/Edge and verify page count."""
    browser = find_headless_browser()
    full_html, _ = render_resume_html(resume)

    with tempfile.TemporaryDirectory(
        prefix="resume_pdf_", ignore_cleanup_errors=True
    ) as tmp_dir:
        tmp_path = Path(tmp_dir)
        html_path = tmp_path / "resume.html"
        pdf_path = tmp_path / "resume.pdf"
        user_data_dir = tmp_path / "browser_profile"
        user_data_dir.mkdir(parents=True, exist_ok=True)

        html_path.write_text(full_html, encoding="utf-8")

        cmd = [
            str(browser),
            "--headless=new",
            "--disable-gpu",
            "--no-first-run",
            "--no-default-browser-check",
            f"--user-data-dir={user_data_dir}",
            "--no-pdf-header-footer",
            f"--print-to-pdf={pdf_path}",
            html_path.as_uri(),
        ]
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        if proc.returncode != 0 or not pdf_path.is_file():
            raise PdfExportError(
                f"Headless browser PDF export failed (code {proc.returncode}): "
                f"{proc.stderr.strip() or proc.stdout.strip()}"
            )

        pdf_bytes = pdf_path.read_bytes()

    reader = PdfReader(io.BytesIO(pdf_bytes))
    return pdf_bytes, len(reader.pages)
