# Resume Engine — Design Document

**Originally written:** 2026-11-21  
**Last verified against the code:** 2026-12-09  
**Status:** Implemented

---

## 1. Intent & Why

The user is a job seeker applying across multiple distinct role tracks — for example **Software Engineering (SWE)**, **Forward Deployed Engineering (FDE)**, and **Consulting** — as well as high-priority roles with specific job descriptions.

Each track needs a different 1-page resume, and tailoring one by hand has four compounding pain points:

1. **Multi-track switching:** Applying to SWE vs. FDE vs. Consulting requires swapping which roles/projects appear on the resume (drawing from extra roles, job titles, and projects that don't all fit on one page) and reframing wording for the target track.
2. **High-priority JD tailoring:** For top-choice jobs, the user often has the underlying experience, just worded differently than the job description — requiring careful bullet and skills rewording to match the posting.
3. **Time sink:** Manual editing takes 10+ minutes per application, which adds up to hours across a job search.
4. **Strict 1-page constraint:** Even when the wording is right, edits frequently push content onto page 2, forcing tedious manual cutting and formatting surgery.

**What success looks like:** Turn a 10+ minute manual editing chore into a repeatable, under-2-minute workflow — pick a role track (and optionally paste a job description), get an accurate, grounded 1-page draft in seconds, spend 30–60 seconds reviewing/tweaking with a live 1-page preview, and export a crisp, submission-ready 1-page PDF.

---

## 2. Goals, Non-Goals, and Anti-Goals

### Goals
- **Reusable Master Profile:** Import an existing resume PDF once to pre-populate the profile, then add extra roles, alternate/approved job titles, extra projects, skills, and raw context notes. Stored locally and reused across every application.
- **Two Tailoring Modes (powered by Gemini):**
  - **Role-Track Mode (no JD):** Choose a track preset (SWE, FDE, Consulting) or enter any custom target role title; AI selects the best roles/projects from the Master Profile and reframes wording and skill ordering to fit.
  - **JD-Tailored Mode (optional JD):** Paste a specific job description; AI maps real Master Profile experience to the posting's priorities and terminology.
- **Quick Review + Live 1-Page Preview:** Split-screen workspace showing editable content, role/project on/off toggles, and a summary of what changed/was cut on the left, paired with a pixel-accurate live 1-page resume preview and real-time fit/overflow meter on the right.
- **Hard 1-Page Guarantee:** Live preview measures exact printable US Letter height; one-click "Fit to 1 page" steps density down or condenses content via Gemini within readable typography bounds; PDF export verifies page count == 1.
- **Clean Single-Column Visual Fidelity:** A crisp, ATS-friendly layout (centered name + contact links, full-width ruled section headers, right-aligned dates, selectable text, clickable URLs).
- **Saved Application History:** Save each finalized resume locally (e.g., `"Stripe — FDE"`, `"General — SWE"`) with its target role and optional JD, so the user can see which version was sent to each company and reopen/tweak/re-export later.

### Non-Goals
- Multi-user accounts, authentication, cloud hosting, or public SaaS deployment.
- Graphic/multi-column template marketplace or drag-and-drop visual designer.
- Cover letter generation, automated job-board scraping, or auto-apply workflows.
- DOCX export (PDF is the submission target).

### Anti-Goals
- **Hallucinated experience:** Inventing employers, dates, degrees, tools, or metrics not backed by the Master Profile. Trust is broken if the user has to worry about fake claims on a submitted resume.
- **Preview-vs-PDF mismatch or page-2 spill:** A preview that looks like 1 page but exports to 2 pages, or looks visually different in the downloaded PDF.
- **Micro-font cramming:** Forcing overflow onto 1 page by shrinking body font to unreadable sizes (< 9.5pt) instead of tightening wording or trimming lower-relevance bullets.
- **Fussy repeated setup:** Requiring file uploads, manual print-dialog header/footer removal, or re-entering info on each job application.
- **Secret/data leaks:** Committing the Gemini API key or personal resume data to git.

---

## 3. Constraints

- **Local Environment:** Windows with **Python 3.13**, **`uv`**, and **Google Chrome** or **Microsoft Edge**. No Node.js toolchain is required.
- **AI Provider:** Google **Gemini** via the official `google-genai` Python SDK.
  - **Client & Models:** `genai.Client(api_key=key)` by default, with an optional `GEMINI_VERTEXAI=true` toggle for Vertex AI Express Mode. Defaults to `gemini-3.6-flash` (configurable via `GEMINI_MODEL` in `.env`) and automatically falls back across other flash models on transient `503`/`429` errors.
  - **Secrets & Storage:** The API key lives exclusively in gitignored `.env` (`GEMINI_API_KEY=...`). Profile and resume data live exclusively in gitignored `data/`.
- **Resume Typography & Layout Bounds:**
  - Paper size: US Letter (`8.5in × 11in`), single column.
  - Font stack: `'Calibri', 'Segoe UI', Arial, sans-serif`.
  - Readability floors: body font size stays within `9.5pt–10.5pt`; page padding stays within `0.45in–0.55in`.
  - PDF links (`mailto:`, LinkedIn, portfolio, project URLs) remain clickable and text remains selectable (ATS-friendly).

- **Resume Visual & Layout Specification:**
  - **Header Block:** Centered bold full name (`16pt` at standard density) on line 1; centered contact bar on line 2 (`Location • Phone • Email • LinkedIn • Portfolio/GitHub`) using `•` separators, clean display labels (without `https://` prefixes), and blue (`#1155cc`) clickable non-underlined hyperlinks.
  - **Section Headers:** Left-aligned bold (`11pt` at standard density), Title Case, followed by a full-width solid black bottom border (`1pt solid #000`) spanning the printable width.
  - **Core Sections:**
    1. `Professional Summary`: Plain 2–4 line paragraph block (no bullets).
    2. `Technical & Soft Skills` (or `Technical Skills` when tailored): Compact stacked rows, each formatted as **Bold Category Label:** comma-separated list (e.g., `Languages:`, `Software & Tools:`, `Key Competencies:`).
    3. `Professional Experience`: Split header row per entry (**`Job Title - Company`**, plus `, Location` when present, left-aligned; **date range** right-aligned), followed by bullet items.
    4. `Project Experience`: Split header row per entry (**Project Name** + optional ` | ` + **blue clickable display URL** left-aligned; optional **date range** right-aligned), followed by bullet items.
    5. `Education`: Split row per entry (**`School | Degree`** left-aligned, **date range** right-aligned), with an optional sub-line for GPA/coursework/honors when present in the Master Profile.

---

## 4. Approaches Considered

1. **Local Python Web App — FastAPI + Interactive HTML/CSS/JS UI + Headless Chrome/Edge PDF *(Picked)***
   - Uses Python 3.13 + `uv` + a Chrome/Edge browser already on the machine (no Node.js setup).
   - Live preview and PDF export render the **exact same HTML/CSS** via the same Blink engine, giving pixel-identical PDFs with clickable links, selectable text, and reliable 1-page height measurement.
   - Local JSON storage keeps personal data private with zero hosting cost.
   - *Tradeoff:* Runs locally on one computer rather than on a public URL reachable from other devices.
2. **Hosted Full-Stack Web App — Next.js / React + Cloud Storage**
   - Accessible from any device via a public URL.
   - *Tradeoff:* Requires a Node.js toolchain, hosting/auth/cloud DB setup, and managing heavyweight headless Chromium in serverless/cloud hosting. Overkill for a personal job-search tool.
3. **Zero-Backend Browser App — Static HTML/JS + `window.print()` + `localStorage`**
   - Simplest codebase with no backend server.
   - *Tradeoff:* Weak PDF upload parsing, requires manual browser Print-dialog tweaking (disabling headers/footers) on every export, and `localStorage` is fragile/easy to wipe.

**Why Approach 1 won:** Works with a standard Windows setup and no extra runtimes, solves the 1-page PDF fidelity problem cleanly, and keeps the workflow fast and private.

---

## 5. Architecture & Data

```
 Browser (app/static/app.js)  ──HTTP/JSON──►  FastAPI (app/main.py)
                                                 ├─ app/llm.py         Gemini prompts, schemas, validation
                                                 ├─ app/pdf_export.py  Jinja2 render → headless Chrome/Edge → pypdf
                                                 ├─ app/pdf_import.py  pypdf text/link extraction → Gemini → merge
                                                 └─ app/storage.py     atomic JSON reads/writes in data/
```

| File | Contents | Written when |
|---|---|---|
| `data/profile.json` | The Master Profile (source of truth, including track presets) | User saves the Master Profile tab, or imports/merges a PDF |
| `data/draft.json` | The working tailored resume shown in Tailor & Review | Auto-saved ~450ms after edits; replaced on Generate, Fit to 1 page, or opening a saved version |
| `data/resumes/<id>.json` | Named saved versions | User saves a draft; saving again with the same label updates the existing file in place |

If no draft exists yet, the server builds one directly from the Master Profile. Snapshot IDs used in file paths are validated against `^[A-Za-z0-9_-]{1,80}$` to prevent path traversal, and all writes go through a temp-file-then-rename so a crash can't leave a half-written file.

---

## 6. Product Design

### Workspace Navigation
A single local web app served at `http://127.0.0.1:8000` (started via `run.bat`) with three top-level tabs, in this order:

1. **Tailor & Review** (default landing view)
2. **Master Profile**
3. **Saved versions**

A URL hash (`#profile`, `#saved`) opens a specific tab directly.

---

### Tab: Master Profile
The single source of truth for everything the user has done — intentionally allowed to be **much longer than 1 page** so tailoring has real material to select from. Supports **5 core resume sections** (`Professional Summary`, `Technical & Soft Skills` / `Technical Skills`, `Professional Experience`, `Project Experience`, `Education`); no separate Certifications or Leadership/Activities sections.

- **Import from Existing Resume PDF:** Upload a PDF. The backend extracts text and page `/Annots` link URIs via `pypdf` and uses Gemini structured output to populate Master Profile fields (matching `mailto:` / LinkedIn / portfolio / project hyperlinks to the right fields). The parsed result is shown for review first, then either merged into the existing profile (so extra roles aren't overwritten) or used to replace it.
- **Contact Info:** Full name, location, phone, email, LinkedIn URL, portfolio and GitHub URLs.
- **Professional Summary Baseline:** Default summary paragraph and optional career-angle notes so Gemini can adapt (or omit) the summary consistently per track.
- **Education:** School, degree, dates, optional GPA/coursework/honors.
- **Experience Bank:** All roles, including ones not currently on any resume. Each role stores:
  - Company, location (optional), date range
  - Primary job title + **Alternate/Approved Titles** (a **strict allowlist** of truthful job titles the AI may choose from on different tracks)
  - Track relevance tags (e.g., `SWE`, `FDE`, `Consulting`, `Education`)
  - Bullet points (the canonical facts)
  - **Raw Notes:** Freeform notes about technologies, scope, or impact that didn't fit on the original resume — giving Gemini authentic facts to draw from without inventing anything.
- **Project Bank:** Technical/consulting/academic projects (name, URL, tech stack, optional dates, bullets, raw notes).
- **Skills Bank:** Categorized skills (e.g., Programming Languages, Frameworks & Tools, Spoken Languages, Core Competencies). Gemini can reorder categories and select the most relevant skills per track.
- **Role Track Presets:** Editable presets for **SWE**, **FDE**, and **Consulting**, stored in the profile. Each preset holds tailoring guidance (what to emphasize), a skills heading, a default **`section_order`** across the 5 core sections, and whether to include the Professional Summary. Any other role can be targeted with a custom title.

---

### Tab: Tailor & Review
The daily fast-path workspace designed to finish a tailored 1-page resume in under 2 minutes.

```
+-------------------------------------------------------------------------+
| [Tailor & Review*]  [Master Profile]  [Saved versions]                  |
+-------------------------------------------------------------------------+
| Target: [ SWE | FDE | Consulting | Custom... ]   Company/Label: [____]  |
| Optional Job Description: [ Paste JD here (collapsible)... ]            |
| Optional Note: [ e.g. "highlight school capstone" ]   [ Generate -> ]   |
+----------------------------------+--------------------------------------+
| QUICK REVIEW & CONTROLS          | LIVE 1-PAGE PREVIEW                  |
|                                  | [Fits 1 page · 95%] [Fit] [PDF]      |
| What Changed & Fit Notes         | Density: (Compact | Std | Relaxed)   |
| - Included 3 roles, 2 projects   | +----------------------------------+ |
| - Dropped: Math Tutor (for SWE)  | |            John Smith            | |
| - Matched JD terms: Python, SQL  | | New York, NY • ... • LinkedIn    | |
|                                  | | ________________________________ | |
| [x] Professional Summary         | | Technical Skills                 | |
| [x] Solutions Engineer - Acme    | | ________________________________ | |
|     Title: [Solutions Eng.   v]  | | Professional Experience          | |
|     • Editable bullet...         | | ...                              | |
|       [Tighten] [Reframe]        | |                                  | |
| [x] Teaching Fellow              | | Project Experience               | |
| [ ] Math Tutor (click to add)    | | ...                              | |
| [x] Project: Pixel Quest         | | Education                        | |
| ...                              | +----------------------------------+ |
+----------------------------------+--------------------------------------+
```

#### Tailoring Behavior
Gemini receives the full Master Profile, the selected track preset (or custom title), the optional JD, and an optional user note, and returns structured JSON (validated against a Pydantic schema). The prompt instructs it to:

1. **Plan first:** Build a `jd_signal_map` — the 4–6 highest-weight requirements in the JD, each mapped to the profile experiences/projects that prove it — before selecting content.
2. **Let the JD lead:** When a JD is provided, its priorities override generic track defaults for which roles, projects, titles, summary, and skills appear.
3. **Pick the best approved title** for each role from its allowlist, rather than defaulting to the primary title.
4. **Mine raw notes and all projects** for the strongest proof, choosing 1–2 projects that match best.
5. **Stay within a 1-page budget:** 3–4 roles + 1–2 projects, 10–13 bullets total (10–12 when a summary is included), each bullet ≤ 160 characters, 2–3 skill lines; strongest bullet first in each role.
6. **Write a factual summary** (2–3 lines) when included, avoiding clichés.
7. **Never fabricate,** and report honestly: unselected items go in `change_summary.omitted_items`, and unbacked JD requirements go in `change_summary.jd_gaps`.

The response also includes a **Change Summary** shown in the UI: rationale for what was included, omitted items, matched keywords, and JD gaps.

#### Truthfulness Enforcement (Prompt + Code)
The prompt forbids fabrication, but the backend doesn't rely on it. `validate_and_merge_tailored_output` in `app/llm.py` enforces:

- **Facts copied from the profile, not the model:** company, location, and date range for every role; all education entries; and contact info. The model only chooses items by ID and rewrites bullet wording.
- **Unknown or duplicate IDs are dropped.**
- **Title allowlist:** a title outside the role's approved list falls back to the primary title.
- **Deterministic ordering:** experiences are re-sorted reverse-chronologically in code ("Present" first) after both tailoring and Fit to 1 page, regardless of model output order.
- **Nothing is lost:** roles and projects the model didn't pick are kept in the draft as unchecked items, so the user can toggle them back on.

#### Quick Review Loop
- **Inline Editing:** Edit any summary, skill line, role title (chosen from the allowlist), or bullet directly in the left pane; the preview refreshes ~110ms after edits stop.
- **Section Reordering:** Up/down controls reorder the 5 core sections for an individual resume (initialized from the track preset's `section_order`).
- **Role / Project Toggles:** Every role and project from the Master Profile is visible — included items are checked and editable; omitted items can be pulled back in with a single click.
- **Targeted AI Actions:**
  - Per-bullet **Tighten** (shorten by ~25–35%) or **Reframe** (emphasize terminology relevant to the target track/JD), grounded only in that item's source bullets and raw notes.
  - Global **Fit to 1 page** button when content overflows.
- **Density Selector:** `Compact` / `Standard` / `Relaxed` adjusts body font (`9.5pt` / `10pt` / `10.5pt`), name and heading sizes, spacing, and page padding (vertical `0.45in` / `0.50in` / `0.55in`) without violating the readability floors.
- **Working Draft Auto-Save:** The draft is saved to `data/draft.json` ~450ms after edits, so refreshing the browser doesn't lose work.

#### Hard 1-Page Enforcement
1. **Budgeted First Pass:** The tailoring prompt's 1-page budget (above) means most generations land at ~90–100% of a page immediately.
2. **Live Pixel-Exact Meter:** The preview renders inside an exact `8.5in × 11in` container (scaled to fit the pane via CSS transform) using the same HTML/CSS as the PDF export. The browser compares content height to printable height and shows either a fill percentage or an estimated overflow line count.
3. **Fit to 1 page:** If the overflow is ≤ 2 lines and density isn't already Compact, it first steps density down one level and re-measures. If that isn't enough, it calls a Gemini condensation pass with the exact overflow amount, asking it to cut at least that many lines plus one — tightening bullets first, and only dropping the weakest bullet on a lower-priority item when overflow is ≥ 4 lines — while keeping approved titles and facts.
4. **Export-Time Verification:** The backend prints the HTML with headless Chrome/Edge (`--headless=new --print-to-pdf --no-pdf-header-footer`) and counts pages with `pypdf`. If the result is more than 1 page, the API returns `409` and the UI tells the user to fit the resume first. (The API accepts `allow_overflow` to bypass this; the UI doesn't expose it.)

Browser discovery checks the `RESUME_HEADLESS_BROWSER` environment variable, then standard Chrome and Edge install paths on Windows, then `chrome`/`chromium`/`msedge` on the PATH, and returns a clear error if none is found.

---

### Tab: Saved versions
- Stores named snapshots (e.g., `Stripe — FDE`, `General — SWE`) in `data/resumes/`.
- Each snapshot stores its label, target track, company, optional JD text, `section_order`, density, full resume content, change summary, and last-modified timestamp.
- Supports **Open** (loads it into Tailor & Review as the working draft), **Duplicate**, **Download PDF**, and **Delete**.

---

## 7. Testing

The `pytest` suite (24 tests) uses an isolated temporary data folder and a sample profile, and mocks Gemini so no API key is needed. It covers:

- **API:** health/profile endpoints; the tailor → rewrite → autofit → export flow; saved-resume CRUD; export with Unicode labels.
- **Storage:** profile/draft save and load, snapshot CRUD, in-place update on matching label, and rejection of path-traversal IDs.
- **AI validation:** client configuration (API key and Vertex modes), the title allowlist and copied-from-profile facts, reverse-chronological sorting (including after Auto-Fit), model fallback on `503`, and mocked tailor/rewrite/autofit calls.
- **PDF:** section-order rendering, real headless exports that verify a single page and clickable links (via `pypdf` link extraction), and overflow detection.
- **Import:** merging an imported profile without overwriting existing extra roles.

Not currently covered: the Gemini-backed PDF-to-profile parsing step (`parse_resume_text_to_profile`).
