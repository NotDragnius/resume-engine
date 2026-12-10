# Resume Engine

A local web app that turns one long **Master Profile** into a tailored, strictly **1-page** resume for a specific role or job description in about two minutes, using Gemini to select and reword content and headless Chrome/Edge to render a verified PDF.

I built it because tailoring my resume by hand for each application took 10+ minutes and kept spilling onto a second page.

![Tailor & Review workspace: change summary and editors on the left, live 1-page preview on the right (fictional sample profile)](docs/screenshot.png)

## How it works

1. **Master Profile.** All of your experience (roles, approved alternate job titles, projects, skills, raw notes) lives in one profile that can run far longer than a page. You can pre-fill it by uploading an existing resume PDF: text and link annotations are extracted with `pypdf`, then parsed into the profile schema by Gemini structured output.
2. **Tailor.** Pick a role track (SWE, FDE, Consulting, or any custom title) and optionally paste a job description. Gemini returns a structured selection of which roles and projects to include, reworded bullets, skill groups, and a change summary listing matched keywords and requirements the profile doesn't cover.
3. **Review.** Split-screen workspace: editable content and role/project toggles on the left, a live 1-page preview with a fill/overflow meter on the right. Individual bullets can be tightened or reframed. If content spills over, **Fit to 1 page** first tries a tighter density, then asks Gemini to condense the wording by the measured overflow.
4. **Export.** The resume is rendered as HTML, printed to PDF by a local headless Chrome/Edge, and the page count is checked with `pypdf` before the file is returned.

## Keeping the AI grounded

A resume with made-up claims is worse than no resume, so model output is never trusted directly:

- **Structured output only.** Every Gemini call uses a Pydantic response schema, and responses are validated before use.
- **Facts are copied from the profile, not from the model.** Company, dates, location, education, and contact details always come from the Master Profile. The model only picks items by ID and rewrites bullet wording; unknown IDs and duplicates are dropped.
- **Job-title allowlist.** Each role has a list of approved titles. If the model picks a title outside that list, it falls back to the primary title.
- **Deterministic ordering.** Experience is re-sorted reverse-chronologically in code after both tailoring and Fit to 1 page, regardless of the order the model returns.

Transient Gemini errors (503/429) are retried automatically on fallback models.

## Tech stack

- **Backend:** Python 3.13, FastAPI, Pydantic, Jinja2
- **AI:** Google Gemini via `google-genai` (structured JSON output)
- **PDF:** headless Chrome/Edge `--print-to-pdf`, `pypdf` for import and page-count verification
- **Frontend:** vanilla JavaScript and CSS
- **Storage:** local JSON files with atomic writes (`data/`, git-ignored)
- **Tooling:** `uv`, `pytest`

## Project structure

```
app/
  main.py          FastAPI routes (profile, tailor, rewrite, autofit, preview, export, saved resumes)
  llm.py           Gemini prompts, structured schemas, validation and merge logic
  models.py        Pydantic data models
  pdf_export.py    HTML rendering and headless-browser PDF export
  pdf_import.py    Resume PDF text/link extraction and profile merge
  storage.py       Local JSON persistence
  templates/       Workspace UI and resume template
  static/          Frontend JS and CSS
tests/             pytest suite
docs/design.md     Design document: goals, trade-offs, and guardrails
```

## Running it (Windows)

Requires [uv](https://docs.astral.sh/uv/), Chrome or Edge, and a Gemini API key from [Google AI Studio](https://aistudio.google.com/apikey). `uv` installs Python 3.13 automatically if needed.

1. Copy `.env.example` to `.env` and set `GEMINI_API_KEY`.
2. Double-click `run.bat`, or run:
   ```powershell
   uv sync
   uv run python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
   ```
3. Open http://127.0.0.1:8000.

Your profile and saved resumes are stored locally in `data/` and are never committed.

It's built and tested on Windows. The browser lookup also checks the `PATH` for `chrome`, `chromium`, and `msedge`, so the `uv` command may work on macOS/Linux, but that hasn't been tested.

### Configuration

Set these in `.env`:

| Variable | Default | Purpose |
|---|---|---|
| `GEMINI_API_KEY` | (required) | Your Gemini API key |
| `GEMINI_MODEL` | `gemini-3.6-flash` | Primary model; other flash models are tried on 503/429 errors |
| `GEMINI_VERTEXAI` | `false` | Set to `true` to use Vertex AI Express Mode |
| `RESUME_HEADLESS_BROWSER` | (auto-detected) | Full path to Chrome/Edge if it isn't found automatically |
| `RESUME_ENGINE_DATA_DIR` | `data/` | Folder for the profile, working draft, and saved resumes |

## Tests

```powershell
uv run pytest -v
```

24 tests cover the API, storage (including path-traversal protection on saved-resume IDs), the title allowlist and immutable-fact validation, reverse-chronological ordering, model fallback on 503 errors, and real headless-browser exports that verify a single page and working links. Gemini is mocked, so no API key is needed; the PDF tests do need Chrome or Edge installed.

The design rationale, including approaches considered and the anti-goals the guardrails above are built around, is in [docs/design.md](docs/design.md).
