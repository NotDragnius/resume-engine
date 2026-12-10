"""FastAPI application and REST API endpoints for Resume Engine."""

from __future__ import annotations

import re
import unicodedata

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app import llm, pdf_export, pdf_import, storage
from app.config import STATIC_DIR, TEMPLATES_DIR, get_gemini_api_key, get_gemini_model
from app.models import (
    AutoFitRequest,
    ExportPdfRequest,
    MasterProfile,
    RenderPreviewRequest,
    RewriteBulletRequest,
    SavedResumeSummary,
    SaveResumeRequest,
    TailoredResume,
    TailorRequest,
)

app = FastAPI(title="Resume Engine", version="0.1.0")
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))


def _browser_available() -> bool:
    try:
        pdf_export.find_headless_browser()
        return True
    except pdf_export.PdfExportError:
        return False


@app.get("/", response_class=HTMLResponse)
def index(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(request, "index.html")


@app.get("/api/health")
def health() -> dict:
    return {
        "status": "ok",
        "gemini_configured": bool(get_gemini_api_key()),
        "gemini_model": get_gemini_model(),
        "browser_available": _browser_available(),
    }


@app.get("/api/profile", response_model=MasterProfile)
def get_profile() -> MasterProfile:
    return storage.load_profile()


@app.put("/api/profile", response_model=MasterProfile)
def update_profile(profile: MasterProfile) -> MasterProfile:
    return storage.save_profile(profile)


@app.post("/api/profile/import-pdf", response_model=MasterProfile)
async def import_profile_pdf(file: UploadFile = File(...)) -> MasterProfile:
    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Please upload a .pdf file.")
    pdf_bytes = await file.read()
    if not pdf_bytes:
        raise HTTPException(status_code=400, detail="Uploaded PDF is empty.")
    try:
        return pdf_import.import_resume_pdf(pdf_bytes)
    except llm.GeminiConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"Failed to parse PDF: {exc}") from exc


@app.post("/api/profile/merge", response_model=MasterProfile)
def merge_profile(imported: MasterProfile) -> MasterProfile:
    current = storage.load_profile()
    merged = pdf_import.merge_profiles(current, imported)
    return storage.save_profile(merged)


@app.get("/api/draft", response_model=TailoredResume)
def get_draft() -> TailoredResume:
    draft = storage.load_draft()
    if draft is not None:
        return draft
    return storage.profile_to_initial_resume(storage.load_profile())


@app.put("/api/draft", response_model=TailoredResume)
def put_draft(resume: TailoredResume) -> TailoredResume:
    return storage.save_draft(resume)


@app.post("/api/tailor", response_model=TailoredResume)
def tailor(req: TailorRequest) -> TailoredResume:
    profile = storage.load_profile()
    if not profile.experiences and not profile.projects:
        raise HTTPException(
            status_code=400,
            detail="Add at least one experience or project to your Master Profile first.",
        )
    try:
        tailored = llm.tailor_resume(
            profile=profile,
            target_track=req.target_track,
            custom_title=req.custom_title,
            company=req.company,
            job_description=req.job_description,
            user_note=req.user_note,
            density=req.density,
        )
    except llm.GeminiConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except llm.GeminiGenerationError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    return storage.save_draft(tailored)


@app.post("/api/rewrite-bullet")
def rewrite_single_bullet(req: RewriteBulletRequest) -> dict[str, str]:
    profile = storage.load_profile()
    source_bullets: list[str] = []
    raw_notes = ""
    if req.source_type == "experience":
        for exp in profile.experiences:
            if exp.id == req.source_id:
                source_bullets = exp.bullets
                raw_notes = exp.raw_notes
                break
    else:
        for proj in profile.projects:
            if proj.id == req.source_id:
                source_bullets = proj.bullets
                raw_notes = proj.raw_notes
                break

    if not source_bullets and req.bullet.strip():
        source_bullets = [req.bullet.strip()]

    try:
        rewritten = llm.rewrite_bullet(
            bullet=req.bullet,
            source_bullets=source_bullets,
            raw_notes=raw_notes,
            target_track=req.target_track,
            job_description=req.job_description,
            mode=req.mode,
        )
    except llm.GeminiConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except llm.GeminiGenerationError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    return {"bullet": rewritten}


@app.post("/api/autofit", response_model=TailoredResume)
def autofit(req: AutoFitRequest) -> TailoredResume:
    profile = storage.load_profile()
    try:
        condensed = llm.autofit_condense(
            resume=req.resume,
            profile=profile,
            overflow_lines=req.overflow_lines,
        )
    except llm.GeminiConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except llm.GeminiGenerationError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    return storage.save_draft(condensed)


@app.post("/api/render-preview")
def render_preview(req: RenderPreviewRequest) -> dict[str, str]:
    full_html, root_html = pdf_export.render_resume_html(req.resume)
    return {
        "html": full_html,
        "root_html": root_html,
        "density": req.resume.density,
    }


def _safe_download_filename(resume: TailoredResume, explicit: str) -> str:
    raw = explicit.strip() or f"{resume.contact.full_name or 'Resume'} - {resume.label or resume.target_track}"
    raw = raw.replace("\u2014", "-").replace("\u2013", "-")
    ascii_only = unicodedata.normalize("NFKD", raw).encode("ascii", "ignore").decode("ascii")
    cleaned = re.sub(r'[<>:"/\\|?*]+', "", ascii_only)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if not cleaned:
        cleaned = "Resume"
    if not cleaned.lower().endswith(".pdf"):
        cleaned = f"{cleaned}.pdf"
    return cleaned


@app.post("/api/export-pdf")
def export_pdf(req: ExportPdfRequest) -> Response:
    try:
        pdf_bytes, page_count = pdf_export.export_resume_pdf(req.resume)
    except pdf_export.PdfExportError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    if page_count > 1 and not req.allow_overflow:
        return JSONResponse(
            status_code=409,
            content={
                "detail": (
                    f"Resume exports to {page_count} pages. "
                    "Click Auto-Fit to 1 Page before downloading."
                ),
                "page_count": page_count,
            },
        )

    filename = _safe_download_filename(req.resume, req.filename)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-Page-Count": str(page_count),
        },
    )


@app.get("/api/resumes", response_model=list[SavedResumeSummary])
def get_saved_resumes() -> list[SavedResumeSummary]:
    return storage.list_saved_resumes()


@app.get("/api/resumes/{resume_id}", response_model=TailoredResume)
def get_saved_resume(resume_id: str) -> TailoredResume:
    try:
        item = storage.load_saved_resume(resume_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if item is None:
        raise HTTPException(status_code=404, detail="Saved resume not found.")
    return item


@app.post("/api/resumes", response_model=TailoredResume)
def save_resume(req: SaveResumeRequest) -> TailoredResume:
    try:
        return storage.save_resume_snapshot(req.resume, label=req.label)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.delete("/api/resumes/{resume_id}")
def delete_resume(resume_id: str) -> dict[str, bool]:
    try:
        deleted = storage.delete_saved_resume(resume_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not deleted:
        raise HTTPException(status_code=404, detail="Saved resume not found.")
    return {"deleted": True}
