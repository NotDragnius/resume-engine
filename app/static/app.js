// Resume Engine — Workspace Controller

const SECTION_LABELS = {
  summary: "Professional Summary",
  skills: "Skills",
  experience: "Professional Experience",
  projects: "Project Experience",
  education: "Education",
};

const VALID_TABS = new Set(["tailor", "profile", "saved"]);

const SVG_CHEVRON_UP = `<svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 10l4-4 4 4"/></svg>`;
const SVG_CHEVRON_DOWN = `<svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 6l4 4 4-4"/></svg>`;
const SVG_CHEVRON_LEFT = `<svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10 4l-4 4 4 4"/></svg>`;
const SVG_CHEVRON_RIGHT = `<svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 4l4 4-4 4"/></svg>`;
const SVG_CLOSE = `<svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" aria-hidden="true"><path d="M4 4l8 8M12 4l-8 8"/></svg>`;

const state = {
  activeTab: "tailor",
  profile: null,
  draft: null,
  savedList: [],
  selectedTrack: "SWE",
  importedPreview: null,
  iframeInitialized: false,
  previewTimer: null,
  draftTimer: null,
  lastOverflowLines: 0,
  lastFillPct: 0,
  collapsed: new Set(),
  summaryDismissed: false,
  bulletUndoMap: new Map(),
  profileDirty: false,
  zoomed: false,
  jdOpen: false,
};

// --- Utilities ---

function $(id) {
  return document.getElementById(id);
}

function escapeHtml(str) {
  return String(str ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function autosize(el) {
  if (!el) return;
  el.style.height = "auto";
  el.style.height = `${el.scrollHeight}px`;
}

function autosizeActiveTextareas() {
  document
    .querySelectorAll(".tab-panel.active textarea.autosize")
    .forEach(autosize);
}

function showToast(message, variant = "info") {
  const container = $("toast-container");
  const el = document.createElement("div");
  el.className = `toast ${variant}`;
  if (variant === "error") {
    el.setAttribute("role", "alert");
  }
  el.textContent = message;
  container.appendChild(el);
  requestAnimationFrame(() => el.classList.add("visible"));
  setTimeout(() => {
    el.classList.add("leaving");
    setTimeout(() => el.remove(), 160);
  }, 3600);
}

async function apiJson(url, options = {}) {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try {
      const data = await res.json();
      detail = data.detail || detail;
    } catch (_) {}
    const err = new Error(detail);
    err.status = res.status;
    throw err;
  }
  return res.json();
}

function newLocalId(prefix) {
  return `${prefix}-${Math.random().toString(36).slice(2, 10)}`;
}

// --- Bootstrap ---

async function init() {
  bindTopEvents();
  setupPreviewScaler();

  const [health, profile, draft, saved] = await Promise.all([
    apiJson("/api/health").catch(() => null),
    apiJson("/api/profile"),
    apiJson("/api/draft"),
    apiJson("/api/resumes"),
  ]);

  updateHealthStatus(health);

  state.profile = profile;
  state.draft = draft;
  state.savedList = saved;
  state.selectedTrack = draft.target_track || (profile.track_presets[0]?.name ?? "SWE");

  syncTopBarFromDraft();
  renderTrackPills();
  renderTailorEditor();
  renderProfileEditor();
  renderSavedList();
  updateProfileDirty(false);

  const hashTab = location.hash.replace("#", "").toLowerCase();
  if (VALID_TABS.has(hashTab)) {
    switchTab(hashTab, false);
  }

  await refreshPreview();
  autosizeActiveTextareas();
  if (document.fonts?.ready) {
    document.fonts.ready.then(() => {
      resizePaperScale();
      autosizeActiveTextareas();
    });
  }
}

function updateHealthStatus(health) {
  const el = $("health-status");
  if (!el) return;
  const textEl = el.querySelector(".status-text");
  if (!health) {
    el.className = "health-status warn";
    textEl.textContent = "Server unreachable";
    el.title = "Could not reach local backend";
    return;
  }

  const issues = [];
  if (!health.gemini_configured) issues.push("Gemini key missing");
  if (!health.browser_available) issues.push("PDF engine missing");

  if (issues.length) {
    el.className = "health-status warn";
    textEl.textContent = issues[0];
    el.title = issues.join(" · ");
  } else {
    el.className = "health-status ok";
    textEl.textContent = "Ready";
    el.title = `Gemini model: ${health.gemini_model} · Headless browser ready`;
  }
}

function bindTopEvents() {
  document.querySelectorAll(".nav-tab").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });

  $("btn-toggle-jd").addEventListener("click", () => {
    state.jdOpen = !state.jdOpen;
    $("jd-panel").classList.toggle("hidden", !state.jdOpen);
    $("btn-toggle-jd").setAttribute("aria-expanded", String(state.jdOpen));
    updateJdMeta();
    if (state.jdOpen) {
      autosize($("tailor-jd"));
      $("tailor-jd").focus();
    }
    resizePaperScale();
  });

  $("tailor-jd").addEventListener("input", () => {
    autosize($("tailor-jd"));
    updateJdMeta();
    if (state.draft) {
      state.draft.job_description = $("tailor-jd").value;
      scheduleDraftSave();
    }
  });

  $("btn-clear-jd").addEventListener("click", () => {
    $("tailor-jd").value = "";
    autosize($("tailor-jd"));
    updateJdMeta();
    if (state.draft) {
      state.draft.job_description = "";
      scheduleDraftSave();
    }
  });

  $("tailor-company").addEventListener("input", () => {
    if (state.draft) {
      state.draft.company = $("tailor-company").value;
      scheduleDraftSave();
    }
  });

  $("tailor-note").addEventListener("input", () => {
    if (state.draft) {
      state.draft.user_note = $("tailor-note").value;
      scheduleDraftSave();
    }
  });

  $("btn-generate").addEventListener("click", handleGenerate);
  $("btn-autofit").addEventListener("click", handleAutoFit);
  $("btn-export-pdf").addEventListener("click", () => handleExportPdf(false));

  $("btn-zoom").addEventListener("click", () => {
    state.zoomed = !state.zoomed;
    const btn = $("btn-zoom");
    btn.setAttribute("aria-pressed", String(state.zoomed));
    btn.textContent = state.zoomed ? "Fit page" : "Zoom in";
    resizePaperScale();
  });

  document.querySelectorAll("[data-density]").forEach((btn) => {
    btn.addEventListener("click", () => {
      if (!state.draft) return;
      state.draft.density = btn.dataset.density;
      syncDensityButtons();
      schedulePreviewAndSave();
    });
  });

  $("btn-save-snapshot").addEventListener("click", () => {
    if (!state.draft) return;
    const defaultLabel = state.draft.company.trim()
      ? `${state.draft.company.trim()} — ${state.draft.target_track}`
      : state.draft.label || `General — ${state.draft.target_track}`;
    $("snapshot-label-input").value = defaultLabel;
    $("modal-save").classList.remove("hidden");
    $("snapshot-label-input").focus();
  });

  $("btn-confirm-save").addEventListener("click", handleConfirmSaveSnapshot);
  $("btn-save-profile").addEventListener("click", handleSaveProfile);
  $("btn-open-import").addEventListener("click", () => {
    state.importedPreview = null;
    $("import-preview-box").classList.add("hidden");
    $("btn-import-replace").classList.add("hidden");
    $("btn-import-merge").classList.add("hidden");
    $("btn-parse-pdf").className = "btn btn-primary btn-sm";
    $("modal-import").classList.remove("hidden");
  });
  $("btn-parse-pdf").addEventListener("click", handleParsePdf);
  $("btn-import-merge").addEventListener("click", () => applyImportedProfile("merge"));
  $("btn-import-replace").addEventListener("click", () => applyImportedProfile("replace"));
  $("saved-search").addEventListener("input", renderSavedList);

  document.querySelectorAll("[data-close-modal]").forEach((btn) => {
    btn.addEventListener("click", () => {
      $(btn.dataset.closeModal).classList.add("hidden");
    });
  });

  window.addEventListener("beforeunload", (e) => {
    if (state.profileDirty) {
      e.preventDefault();
      e.returnValue = "";
    }
  });
}

function switchTab(tabName, updateHash = true) {
  if (!VALID_TABS.has(tabName)) return;
  state.activeTab = tabName;
  document.querySelectorAll(".nav-tab").forEach((btn) => {
    const active = btn.dataset.tab === tabName;
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-selected", String(active));
  });
  document.querySelectorAll(".tab-panel").forEach((panel) => {
    panel.classList.toggle("active", panel.id === `tab-${tabName}`);
  });
  if (updateHash) {
    history.replaceState(null, "", `#${tabName}`);
  }
  requestAnimationFrame(() => {
    autosizeActiveTextareas();
    if (tabName === "tailor") {
      resizePaperScale();
    }
  });
}

// --- Track Bar & Generation ---

function syncTopBarFromDraft() {
  if (!state.draft) return;
  $("tailor-company").value = state.draft.company || "";
  $("tailor-note").value = state.draft.user_note || "";
  $("tailor-jd").value = state.draft.job_description || "";
  updateJdMeta();
  syncDensityButtons();
}

function updateJdMeta() {
  const len = $("tailor-jd").value.trim().length;
  $("jd-char-count").textContent = `${len} characters`;
  $("jd-badge").classList.toggle("hidden", len === 0);
  if (state.jdOpen) {
    $("jd-toggle-label").textContent = len > 0 ? `Hide job description · ${len} characters` : "Hide job description";
  } else {
    $("jd-toggle-label").textContent = len > 0 ? `Job description added · ${len} characters` : "Add job description";
  }
}

function syncDensityButtons() {
  const current = state.draft?.density || "standard";
  document.querySelectorAll("[data-density]").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.density === current);
  });
}

function renderTrackPills() {
  const container = $("track-pills");
  const presets = state.profile?.track_presets || [];
  const presetNames = presets.map((p) => p.name);
  const isPreset = presetNames.some(
    (n) => n.toLowerCase() === state.selectedTrack.toLowerCase()
  );

  let html = presets
    .map(
      (p) =>
        `<button type="button" class="seg-btn ${
          p.name.toLowerCase() === state.selectedTrack.toLowerCase() ? "active" : ""
        }" data-track="${escapeHtml(p.name)}">${escapeHtml(p.name)}</button>`
    )
    .join("");

  const customActive = !isPreset || state.selectedTrack === "Custom";
  html += `<button type="button" class="seg-btn ${
    customActive ? "active" : ""
  }" data-track="Custom">Custom…</button>`;
  container.innerHTML = html;

  const customInput = $("custom-track-input");
  customInput.classList.toggle("hidden", !customActive);
  if (customActive && state.selectedTrack !== "Custom") {
    customInput.value = state.selectedTrack;
  }

  container.querySelectorAll("[data-track]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.selectedTrack = btn.dataset.track;
      renderTrackPills();
      if (btn.dataset.track === "Custom") {
        customInput.focus();
      }
      resizePaperScale();
    });
  });
}

async function handleGenerate() {
  const btn = $("btn-generate");
  const previewPane = $("preview-pane");
  const customTitle = $("custom-track-input").value.trim();
  const payload = {
    target_track: state.selectedTrack,
    custom_title: state.selectedTrack === "Custom" ? customTitle : "",
    company: $("tailor-company").value.trim(),
    job_description: $("tailor-jd").value.trim(),
    user_note: $("tailor-note").value.trim(),
    density: state.draft?.density || "standard",
  };

  if (state.selectedTrack === "Custom" && !customTitle) {
    showToast("Enter a custom role title first.", "error");
    $("custom-track-input").focus();
    return;
  }

  btn.disabled = true;
  btn.textContent = "Tailoring…";
  previewPane.classList.add("is-busy");
  try {
    const generated = await apiJson("/api/tailor", {
      method: "POST",
      body: JSON.stringify(payload),
    });
    state.draft = generated;
    state.summaryDismissed = false;
    state.bulletUndoMap.clear();
    renderTailorEditor();
    await refreshPreview();
    setDraftStatus("Draft saved");
    showToast("Tailored draft ready.", "success");
  } catch (err) {
    showToast(err.message, "error");
  } finally {
    btn.disabled = false;
    btn.textContent = "Tailor resume";
    previewPane.classList.remove("is-busy");
  }
}

// --- Draft Save & Preview ---

function setDraftStatus(text, isError = false) {
  const el = $("draft-status");
  if (!el) return;
  el.textContent = text;
  el.classList.toggle("error", isError);
}

function scheduleDraftSave() {
  setDraftStatus("Saving…");
  clearTimeout(state.draftTimer);
  state.draftTimer = setTimeout(async () => {
    if (!state.draft) return;
    try {
      await apiJson("/api/draft", {
        method: "PUT",
        body: JSON.stringify(state.draft),
      });
      setDraftStatus("Draft saved");
    } catch (_) {
      setDraftStatus("Couldn't save draft", true);
    }
  }, 450);
}

function schedulePreviewAndSave() {
  scheduleDraftSave();
  clearTimeout(state.previewTimer);
  state.previewTimer = setTimeout(() => {
    refreshPreview();
  }, 110);
}

// --- Tailor & Review Left Editor ---

function renderTailorEditor() {
  renderChangeSummary();
  const container = $("tailor-sections-container");
  if (!state.draft) {
    container.innerHTML = "";
    return;
  }

  container.innerHTML = "";
  const order = state.draft.section_order || [];
  order.forEach((secKey, idx) => {
    const card = document.createElement("div");
    card.className = "card section-card";
    const isCollapsed = state.collapsed.has(secKey);
    const bodyId = `sec-body-${secKey}`;
    card.appendChild(buildSectionHeader(secKey, idx, order.length, bodyId, isCollapsed));

    const body = document.createElement("div");
    body.id = bodyId;
    body.className = `section-card-body${isCollapsed ? " hidden" : ""}`;

    if (secKey === "summary") {
      body.appendChild(buildSummaryEditor());
    } else if (secKey === "skills") {
      body.appendChild(buildSkillsEditor());
    } else if (secKey === "experience") {
      body.appendChild(buildExperienceEditor());
    } else if (secKey === "projects") {
      body.appendChild(buildProjectsEditor());
    } else if (secKey === "education") {
      body.appendChild(buildEducationEditor());
    }
    card.appendChild(body);
    container.appendChild(card);
  });

  autosizeActiveTextareas();
}

function renderChangeSummary() {
  const card = $("change-summary-card");
  const cs = state.draft?.change_summary;
  if (
    state.summaryDismissed ||
    !cs ||
    (!cs.included_rationale?.length &&
      !cs.omitted_items?.length &&
      !cs.matched_keywords?.length &&
      !cs.jd_gaps?.length)
  ) {
    card.classList.add("hidden");
    return;
  }

  card.classList.remove("hidden");
  card.innerHTML = `
    <div class="summary-card-head">
      <h3>What changed &amp; job fit</h3>
      <button type="button" class="btn btn-ghost btn-icon-sq" id="btn-hide-summary" aria-label="Hide summary">${SVG_CLOSE}</button>
    </div>
    <div class="summary-columns">
      <div>
        <strong>Selections</strong>
        <ul>${(cs.included_rationale || []).map((x) => `<li>${escapeHtml(x)}</li>`).join("") || "<li>Tailored to target track</li>"}</ul>
      </div>
      <div>
        <strong>Left off this version</strong>
        <ul>${(cs.omitted_items || []).map((x) => `<li>${escapeHtml(x)}</li>`).join("") || "<li>None</li>"}</ul>
      </div>
    </div>
    ${
      cs.matched_keywords?.length
        ? `<div class="kw-list">${cs.matched_keywords
            .map((k) => `<span class="kw-pill">${escapeHtml(k)}</span>`)
            .join("")}</div>`
        : ""
    }
    ${
      cs.jd_gaps?.length
        ? `<div class="kw-list">${cs.jd_gaps
            .map((g) => `<span class="gap-pill">Gap: ${escapeHtml(g)}</span>`)
            .join("")}</div>`
        : ""
    }
  `;
  $("btn-hide-summary").addEventListener("click", () => {
    state.summaryDismissed = true;
    card.classList.add("hidden");
  });
}

function buildSectionHeader(secKey, idx, total, bodyId, isCollapsed) {
  const label = SECTION_LABELS[secKey] || secKey;
  const head = document.createElement("div");
  head.className = "section-card-header";
  head.innerHTML = `
    <h3 class="section-card-title">${escapeHtml(label)}</h3>
    <div class="section-header-actions">
      <button type="button" class="btn btn-ghost btn-icon-sq" data-move="-1" aria-label="Move ${escapeHtml(label)} up" ${idx === 0 ? "disabled" : ""}>${SVG_CHEVRON_UP}</button>
      <button type="button" class="btn btn-ghost btn-icon-sq" data-move="1" aria-label="Move ${escapeHtml(label)} down" ${idx === total - 1 ? "disabled" : ""}>${SVG_CHEVRON_DOWN}</button>
      <button type="button" class="btn btn-ghost btn-icon-sq" data-collapse aria-expanded="${String(!isCollapsed)}" aria-controls="${bodyId}" aria-label="${isCollapsed ? "Expand" : "Collapse"} ${escapeHtml(label)}">
        <span class="chevron-icon${isCollapsed ? " collapsed" : ""}">${SVG_CHEVRON_DOWN}</span>
      </button>
    </div>
  `;
  head.querySelectorAll("[data-move]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const delta = Number(btn.dataset.move);
      const arr = [...state.draft.section_order];
      const next = idx + delta;
      if (next < 0 || next >= arr.length) return;
      [arr[idx], arr[next]] = [arr[next], arr[idx]];
      state.draft.section_order = arr;
      renderTailorEditor();
      schedulePreviewAndSave();
    });
  });
  head.querySelector("[data-collapse]").addEventListener("click", () => {
    if (state.collapsed.has(secKey)) {
      state.collapsed.delete(secKey);
    } else {
      state.collapsed.add(secKey);
    }
    renderTailorEditor();
  });
  return head;
}

function buildSummaryEditor() {
  const wrap = document.createElement("div");
  wrap.innerHTML = `
    <label class="item-check" style="margin-bottom:8px;">
      <input type="checkbox" id="chk-include-summary" ${state.draft.include_summary ? "checked" : ""} />
      Include Professional Summary on resume
    </label>
    <textarea id="draft-summary-text" class="textarea autosize" rows="1" aria-label="Professional Summary" ${state.draft.include_summary ? "" : "disabled"}>${escapeHtml(state.draft.summary)}</textarea>
  `;
  const ta = wrap.querySelector("#draft-summary-text");
  wrap.querySelector("#chk-include-summary").addEventListener("change", (e) => {
    state.draft.include_summary = e.target.checked;
    ta.disabled = !e.target.checked;
    schedulePreviewAndSave();
  });
  ta.addEventListener("input", (e) => {
    autosize(ta);
    state.draft.summary = e.target.value;
    schedulePreviewAndSave();
  });
  return wrap;
}

function buildSkillsEditor() {
  const wrap = document.createElement("div");
  const headRow = document.createElement("div");
  headRow.style.marginBottom = "12px";
  const headingId = "draft-skills-heading";
  headRow.innerHTML = `
    <label class="field-label" for="${headingId}">Section heading</label>
    <input id="${headingId}" type="text" class="input" value="${escapeHtml(state.draft.skills_heading)}" />
  `;
  headRow.querySelector("input").addEventListener("input", (e) => {
    state.draft.skills_heading = e.target.value;
    schedulePreviewAndSave();
  });
  wrap.appendChild(headRow);

  state.draft.skills.forEach((grp, idx) => {
    const row = document.createElement("div");
    row.className = "skill-edit-row";
    row.innerHTML = `
      <input type="text" class="input" data-field="cat" value="${escapeHtml(grp.category)}" placeholder="Category" aria-label="Skill category" />
      <textarea class="textarea autosize" rows="1" data-field="items" placeholder="Comma-separated skills" aria-label="Skills list">${escapeHtml(grp.items.join(", "))}</textarea>
      <button type="button" class="btn btn-ghost btn-icon-sq" title="Remove skill line" aria-label="Remove skill line">${SVG_CLOSE}</button>
    `;
    row.querySelector('[data-field="cat"]').addEventListener("input", (e) => {
      grp.category = e.target.value;
      schedulePreviewAndSave();
    });
    const itemsTa = row.querySelector('[data-field="items"]');
    itemsTa.addEventListener("input", (e) => {
      autosize(itemsTa);
      grp.items = e.target.value.split(",").map((s) => s.trim()).filter(Boolean);
      schedulePreviewAndSave();
    });
    row.querySelector("button").addEventListener("click", () => {
      state.draft.skills.splice(idx, 1);
      renderTailorEditor();
      schedulePreviewAndSave();
    });
    wrap.appendChild(row);
  });

  const addBtn = document.createElement("button");
  addBtn.type = "button";
  addBtn.className = "btn btn-secondary btn-sm";
  addBtn.textContent = "Add skill line";
  addBtn.addEventListener("click", () => {
    state.draft.skills.push({ id: newLocalId("skill"), category: "New Category", items: [] });
    renderTailorEditor();
    schedulePreviewAndSave();
  });
  wrap.appendChild(addBtn);
  return wrap;
}

function buildExperienceEditor() {
  const wrap = document.createElement("div");
  const included = state.draft.experiences.filter((e) => e.included);
  const omitted = state.draft.experiences.filter((e) => !e.included);

  included.forEach((exp) => {
    const box = document.createElement("div");
    box.className = "entry-block";

    const allowlist = exp.allowed_titles?.length ? exp.allowed_titles : [exp.selected_title];
    const inAllowlist = allowlist.includes(exp.selected_title);
    const selectId = `title-sel-${exp.source_id}`;

    box.innerHTML = `
      <div class="entry-head">
        <label class="item-check">
          <input type="checkbox" checked />
          <span>${escapeHtml(exp.company)} <span class="muted">(${escapeHtml(exp.date_range)})</span></span>
        </label>
        <button type="button" class="btn btn-ghost btn-sm" data-toggle-manual>Edit title</button>
      </div>
      <div style="margin-bottom:10px;">
        <label class="field-label" for="${selectId}">Job title</label>
        <select id="${selectId}" class="select" data-title-select>
          ${allowlist
            .map(
              (t) =>
                `<option value="${escapeHtml(t)}" ${t === exp.selected_title ? "selected" : ""}>${escapeHtml(t)}</option>`
            )
            .join("")}
          ${!inAllowlist ? `<option value="${escapeHtml(exp.selected_title)}" selected>${escapeHtml(exp.selected_title)} (manual)</option>` : ""}
        </select>
        <input type="text" class="input hidden" data-title-manual value="${escapeHtml(exp.selected_title)}" aria-label="Manual job title" style="margin-top:6px;" />
      </div>
      <div class="bullets-list" data-bullets></div>
      <button type="button" class="btn btn-ghost btn-sm" data-add-bullet style="margin-top:6px;">Add bullet</button>
    `;

    box.querySelector('input[type="checkbox"]').addEventListener("change", (e) => {
      exp.included = e.target.checked;
      renderTailorEditor();
      schedulePreviewAndSave();
    });

    const selectEl = box.querySelector("[data-title-select]");
    const manualEl = box.querySelector("[data-title-manual]");
    selectEl.addEventListener("change", (e) => {
      exp.selected_title = e.target.value;
      manualEl.value = e.target.value;
      schedulePreviewAndSave();
    });
    box.querySelector("[data-toggle-manual]").addEventListener("click", () => {
      manualEl.classList.toggle("hidden");
      if (!manualEl.classList.contains("hidden")) manualEl.focus();
    });
    manualEl.addEventListener("input", (e) => {
      exp.selected_title = e.target.value;
      schedulePreviewAndSave();
    });

    renderBulletList(box.querySelector("[data-bullets]"), exp.bullets, "experience", exp.source_id);

    box.querySelector("[data-add-bullet]").addEventListener("click", () => {
      exp.bullets.push("New bullet point...");
      renderTailorEditor();
      schedulePreviewAndSave();
    });

    wrap.appendChild(box);
  });

  if (omitted.length) {
    const bucket = document.createElement("div");
    bucket.className = "omitted-bucket";
    bucket.innerHTML = `<div class="omitted-title">Left off this version</div>`;
    omitted.forEach((exp) => {
      const chip = document.createElement("div");
      chip.className = "omitted-chip";
      chip.innerHTML = `
        <span><strong>${escapeHtml(exp.selected_title)}</strong> — ${escapeHtml(exp.company)}</span>
        <button type="button" class="btn btn-secondary btn-sm">Include role</button>
      `;
      chip.querySelector("button").addEventListener("click", () => {
        exp.included = true;
        renderTailorEditor();
        schedulePreviewAndSave();
      });
      bucket.appendChild(chip);
    });
    wrap.appendChild(bucket);
  }

  return wrap;
}

function buildProjectsEditor() {
  const wrap = document.createElement("div");
  const included = state.draft.projects.filter((p) => p.included);
  const omitted = state.draft.projects.filter((p) => !p.included);

  included.forEach((proj) => {
    const box = document.createElement("div");
    box.className = "entry-block";
    box.innerHTML = `
      <div class="entry-head">
        <label class="item-check">
          <input type="checkbox" checked />
          <span>${escapeHtml(proj.name)}</span>
        </label>
      </div>
      <div class="bullets-list" data-bullets></div>
      <button type="button" class="btn btn-ghost btn-sm" data-add-bullet style="margin-top:6px;">Add bullet</button>
    `;
    box.querySelector('input[type="checkbox"]').addEventListener("change", (e) => {
      proj.included = e.target.checked;
      renderTailorEditor();
      schedulePreviewAndSave();
    });
    renderBulletList(box.querySelector("[data-bullets]"), proj.bullets, "project", proj.source_id);
    box.querySelector("[data-add-bullet]").addEventListener("click", () => {
      proj.bullets.push("New project bullet...");
      renderTailorEditor();
      schedulePreviewAndSave();
    });
    wrap.appendChild(box);
  });

  if (omitted.length) {
    const bucket = document.createElement("div");
    bucket.className = "omitted-bucket";
    bucket.innerHTML = `<div class="omitted-title">Left off this version</div>`;
    omitted.forEach((proj) => {
      const chip = document.createElement("div");
      chip.className = "omitted-chip";
      chip.innerHTML = `
        <span><strong>${escapeHtml(proj.name)}</strong></span>
        <button type="button" class="btn btn-secondary btn-sm">Include project</button>
      `;
      chip.querySelector("button").addEventListener("click", () => {
        proj.included = true;
        renderTailorEditor();
        schedulePreviewAndSave();
      });
      bucket.appendChild(chip);
    });
    wrap.appendChild(bucket);
  }

  return wrap;
}

function buildEducationEditor() {
  const wrap = document.createElement("div");
  state.draft.education.forEach((edu) => {
    const box = document.createElement("div");
    box.className = "entry-block";
    box.innerHTML = `
      <div class="grid-2" style="margin-bottom:8px;">
        <div>
          <label class="field-label">School</label>
          <input type="text" class="input" data-field="school" value="${escapeHtml(edu.school)}" />
        </div>
        <div>
          <label class="field-label">Dates</label>
          <input type="text" class="input" data-field="date_range" value="${escapeHtml(edu.date_range)}" />
        </div>
      </div>
      <div class="grid-2">
        <div>
          <label class="field-label">Degree</label>
          <input type="text" class="input" data-field="degree" value="${escapeHtml(edu.degree)}" />
        </div>
        <div>
          <label class="field-label">Details (optional)</label>
          <input type="text" class="input" data-field="details" value="${escapeHtml(edu.details)}" placeholder="GPA or coursework" />
        </div>
      </div>
    `;
    box.querySelectorAll("[data-field]").forEach((inp) => {
      inp.addEventListener("input", (e) => {
        edu[inp.dataset.field] = e.target.value;
        schedulePreviewAndSave();
      });
    });
    wrap.appendChild(box);
  });
  return wrap;
}

function renderBulletList(container, bullets, sourceType, sourceId) {
  container.innerHTML = "";
  bullets.forEach((b, idx) => {
    const undoKey = `${sourceType}:${sourceId}:${idx}`;
    const hasUndo = state.bulletUndoMap.has(undoKey);

    const row = document.createElement("div");
    row.className = `bullet-row${hasUndo ? " has-undo" : ""}`;
    row.innerHTML = `
      <textarea class="textarea autosize" rows="1" aria-label="Resume bullet">${escapeHtml(b)}</textarea>
      <div class="bullet-actions">
        ${hasUndo ? `<button type="button" class="btn btn-ghost btn-sm" data-undo>Undo</button>` : ""}
        <button type="button" class="btn btn-ghost btn-sm" data-mode="tighten">Tighten</button>
        <button type="button" class="btn btn-ghost btn-sm" data-mode="reframe">Reframe</button>
        <button type="button" class="btn btn-ghost btn-icon-sq" data-del aria-label="Remove bullet">${SVG_CLOSE}</button>
      </div>
    `;
    const textarea = row.querySelector("textarea");
    textarea.addEventListener("input", (e) => {
      autosize(textarea);
      bullets[idx] = e.target.value;
      if (state.bulletUndoMap.has(undoKey)) {
        state.bulletUndoMap.delete(undoKey);
        row.classList.remove("has-undo");
        row.querySelector("[data-undo]")?.remove();
      }
      schedulePreviewAndSave();
    });

    const undoBtn = row.querySelector("[data-undo]");
    if (undoBtn) {
      undoBtn.addEventListener("click", () => {
        const previous = state.bulletUndoMap.get(undoKey);
        if (previous === undefined) return;
        bullets[idx] = previous;
        state.bulletUndoMap.delete(undoKey);
        renderBulletList(container, bullets, sourceType, sourceId);
        autosizeActiveTextareas();
        schedulePreviewAndSave();
      });
    }

    row.querySelectorAll("[data-mode]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const mode = btn.dataset.mode;
        const rowButtons = row.querySelectorAll("button");
        rowButtons.forEach((button) => {
          button.disabled = true;
        });
        textarea.setAttribute("aria-busy", "true");
        const oldLabel = btn.textContent;
        btn.textContent = mode === "tighten" ? "Tightening…" : "Reframing…";

        try {
          const previousText = bullets[idx];
          const res = await apiJson("/api/rewrite-bullet", {
            method: "POST",
            body: JSON.stringify({
              source_type: sourceType,
              source_id: sourceId,
              bullet: previousText,
              target_track: state.draft.target_track,
              job_description: state.draft.job_description,
              mode,
            }),
          });
          state.bulletUndoMap.set(undoKey, previousText);
          bullets[idx] = res.bullet;
          renderBulletList(container, bullets, sourceType, sourceId);
          autosizeActiveTextareas();
          schedulePreviewAndSave();
        } catch (err) {
          showToast(err.message, "error");
          btn.textContent = oldLabel;
          textarea.removeAttribute("aria-busy");
          rowButtons.forEach((button) => {
            button.disabled = false;
          });
        }
      });
    });

    row.querySelector("[data-del]").addEventListener("click", () => {
      state.bulletUndoMap.delete(undoKey);
      bullets.splice(idx, 1);
      renderTailorEditor();
      schedulePreviewAndSave();
    });
    container.appendChild(row);
  });
}

// --- Live Preview, Exact Fit Measurement, Auto-Fit & PDF Export ---

function setupPreviewScaler() {
  const stage = $("paper-stage");
  if (typeof ResizeObserver !== "undefined") {
    new ResizeObserver(resizePaperScale).observe(stage);
  }
  window.addEventListener("resize", () => {
    resizePaperScale();
    autosizeActiveTextareas();
  });
}

function resizePaperScale() {
  const stage = $("paper-stage");
  const box = $("paper-scale-box");
  const iframe = $("resume-preview-iframe");
  if (!stage || !box || !iframe) return;

  const topbarH = document.querySelector(".topbar")?.offsetHeight || 56;
  const toolbarH = $("preview-toolbar")?.offsetHeight || 48;
  const stickyTop = topbarH + toolbarH + 28;
  const stageTop = Math.max(stickyTop, stage.getBoundingClientRect().top);

  const widthFit = (stage.clientWidth - 32) / 816;
  let scale;

  if (state.zoomed) {
    scale = Math.max(0.45, Math.min(1, widthFit));
    stage.classList.add("zoomed");
    stage.style.height = "";
    stage.style.maxHeight = `${Math.max(360, window.innerHeight - stageTop - 24)}px`;
  } else {
    const heightFit = (window.innerHeight - stageTop - 24) / 1056;
    scale = Math.max(0.45, Math.min(1, widthFit, heightFit));
    stage.classList.remove("zoomed");
    stage.style.maxHeight = "";
    stage.style.height = `${Math.round(1056 * scale + 32)}px`;
  }

  box.style.width = `${Math.round(816 * scale)}px`;
  box.style.height = `${Math.round(1056 * scale)}px`;
  iframe.style.transform = `scale(${scale})`;
}

async function refreshPreview() {
  if (!state.draft) return;
  const data = await apiJson("/api/render-preview", {
    method: "POST",
    body: JSON.stringify({ resume: state.draft }),
  });

  const iframe = $("resume-preview-iframe");
  const doc = iframe.contentDocument;
  if (!state.iframeInitialized || !doc || !doc.getElementById("resume-root")) {
    doc.open();
    doc.write(data.html);
    doc.close();
    state.iframeInitialized = true;
  } else {
    const existingRoot = doc.getElementById("resume-root");
    existingRoot.outerHTML = data.root_html;
  }

  requestAnimationFrame(measureFit);
}

function measureFit() {
  const iframe = $("resume-preview-iframe");
  const doc = iframe.contentDocument;
  const pageEl = doc?.getElementById("resume-root");
  const contentEl = doc?.querySelector(".page-content");
  if (!pageEl || !contentEl) return;

  const style = doc.defaultView.getComputedStyle(pageEl);
  const padTop = parseFloat(style.paddingTop) || 0;
  const padBottom = parseFloat(style.paddingBottom) || 0;
  const linePx = parseFloat(style.lineHeight) || 16;

  // US Letter height at 96dpi is exactly 11in = 1056px
  const printablePx = 1056 - padTop - padBottom;
  const contentPx = contentEl.getBoundingClientRect().height;
  const pct = Math.round((contentPx / printablePx) * 100);
  const overflowPx = contentPx - printablePx;
  const overflowLines = overflowPx > 1 ? Math.ceil(overflowPx / linePx) : 0;

  state.lastOverflowLines = overflowLines;
  state.lastFillPct = pct;

  const badge = $("fit-badge");
  const autofitBtn = $("btn-autofit");

  if (overflowLines > 0) {
    badge.className = "fit-badge overflow";
    badge.textContent = `Overflows by ~${overflowLines} line${overflowLines === 1 ? "" : "s"}`;
    autofitBtn.classList.remove("hidden");
  } else if (pct >= 96) {
    badge.className = "fit-badge tight";
    badge.textContent = `Fits 1 page · ${pct}% (tight)`;
    autofitBtn.classList.add("hidden");
  } else {
    badge.className = "fit-badge ok";
    badge.textContent = `Fits 1 page · ${pct}%`;
    autofitBtn.classList.add("hidden");
  }
}

async function handleAutoFit() {
  if (!state.draft) return;
  if (state.lastOverflowLines <= 0) {
    showToast("Already fits on 1 page.", "success");
    return;
  }

  const btn = $("btn-autofit");
  btn.disabled = true;
  btn.textContent = "Fitting…";

  try {
    if (state.lastOverflowLines <= 2 && state.draft.density !== "compact") {
      state.draft.density = state.draft.density === "relaxed" ? "standard" : "compact";
      syncDensityButtons();
      await refreshPreview();
      await new Promise((r) => setTimeout(r, 40));
      measureFit();
      scheduleDraftSave();
      if (state.lastOverflowLines <= 0) {
        showToast(`Adjusted density to ${state.draft.density} — fits 1 page.`, "success");
        return;
      }
    }

    const condensed = await apiJson("/api/autofit", {
      method: "POST",
      body: JSON.stringify({
        resume: state.draft,
        overflow_lines: Math.max(1, state.lastOverflowLines),
      }),
    });
    state.draft = condensed;
    renderTailorEditor();
    await refreshPreview();
    setDraftStatus("Draft saved");
    showToast("Condensed draft to fit 1 page.", "success");
  } catch (err) {
    showToast(err.message, "error");
  } finally {
    btn.disabled = false;
    btn.textContent = "Fit to 1 page";
  }
}

async function handleExportPdf(allowOverflow) {
  if (!state.draft) return;
  const btn = $("btn-export-pdf");
  const prevHtml = btn.innerHTML;
  btn.disabled = true;
  btn.textContent = "Exporting…";

  try {
    const res = await fetch("/api/export-pdf", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        resume: state.draft,
        allow_overflow: allowOverflow,
      }),
    });

    if (res.status === 409) {
      const data = await res.json();
      showToast(data.detail || "Resume exceeds 1 page. Click Fit to 1 page.", "error");
      return;
    }

    if (!res.ok) {
      const data = await res.json().catch(() => ({}));
      throw new Error(data.detail || `PDF export failed (${res.status})`);
    }

    const blob = await res.blob();
    const disp = res.headers.get("Content-Disposition") || "";
    const match = disp.match(/filename="([^"]+)"/);
    const filename = match ? match[1] : "Resume.pdf";

    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
    showToast(`Downloaded 1-page PDF (${filename}).`, "success");
  } catch (err) {
    showToast(err.message, "error");
  } finally {
    btn.disabled = false;
    btn.innerHTML = prevHtml;
  }
}

// --- Saved Versions ---

async function handleConfirmSaveSnapshot() {
  const label = $("snapshot-label-input").value.trim();
  if (!label) {
    showToast("Enter a version label.", "error");
    return;
  }
  try {
    const existing = state.savedList.find(
      (item) => item.label.trim().toLowerCase() === label.toLowerCase()
    );
    const snapshotPayload = {
      ...state.draft,
      id: existing ? existing.id : newLocalId("res"),
    };
    await apiJson("/api/resumes", {
      method: "POST",
      body: JSON.stringify({ resume: snapshotPayload, label }),
    });
    $("modal-save").classList.add("hidden");
    state.savedList = await apiJson("/api/resumes");
    renderSavedList();
    showToast(`${existing ? "Updated" : "Saved"} "${label}".`, "success");
  } catch (err) {
    showToast(err.message, "error");
  }
}

function renderSavedList() {
  $("saved-count-pill").textContent = String(state.savedList.length);
  const query = $("saved-search").value.trim().toLowerCase();
  const list = state.savedList.filter(
    (s) =>
      !query ||
      s.label.toLowerCase().includes(query) ||
      s.target_track.toLowerCase().includes(query) ||
      s.company.toLowerCase().includes(query)
  );

  const container = $("saved-list");
  if (!list.length) {
    container.innerHTML = `
      <div class="card saved-card">
        <p class="muted">${query ? "No saved versions match that filter." : "No saved versions yet."}</p>
        <div>
          <button type="button" class="btn btn-secondary btn-sm" id="btn-empty-go-tailor">Go to Tailor &amp; Review</button>
        </div>
      </div>
    `;
    container.querySelector("#btn-empty-go-tailor")?.addEventListener("click", () => switchTab("tailor"));
    return;
  }

  container.innerHTML = "";
  list.forEach((item) => {
    const card = document.createElement("div");
    card.className = "card saved-card";
    card.innerHTML = `
      <div>
        <h3 class="saved-card-title">${escapeHtml(item.label)}</h3>
        <div class="saved-meta">
          <span>${escapeHtml(item.target_track)}</span>
          ${item.has_jd ? `<span class="badge badge-info">Job description</span>` : ""}
          <span>· ${escapeHtml(item.density)}</span>
          <span>· ${new Date(item.updated_at).toLocaleDateString()}</span>
        </div>
      </div>
      <div class="saved-actions">
        <button type="button" class="btn btn-secondary btn-sm" data-act="open">Open</button>
        <button type="button" class="btn btn-ghost btn-sm" data-act="dup">Duplicate</button>
        <button type="button" class="btn btn-ghost btn-sm" data-act="pdf">Download PDF</button>
        <button type="button" class="btn btn-ghost btn-sm" data-act="del">Delete</button>
      </div>
    `;

    card.querySelector('[data-act="open"]').addEventListener("click", async () => {
      const loaded = await apiJson(`/api/resumes/${encodeURIComponent(item.id)}`);
      state.draft = { ...loaded, id: "draft" };
      state.selectedTrack = loaded.target_track;
      state.bulletUndoMap.clear();
      await apiJson("/api/draft", { method: "PUT", body: JSON.stringify(state.draft) });
      syncTopBarFromDraft();
      renderTrackPills();
      renderTailorEditor();
      switchTab("tailor");
      await refreshPreview();
      setDraftStatus("Draft saved");
    });

    card.querySelector('[data-act="dup"]').addEventListener("click", async () => {
      const loaded = await apiJson(`/api/resumes/${encodeURIComponent(item.id)}`);
      const copy = { ...loaded, id: newLocalId("res") };
      await apiJson("/api/resumes", {
        method: "POST",
        body: JSON.stringify({ resume: copy, label: `${loaded.label} (Copy)` }),
      });
      state.savedList = await apiJson("/api/resumes");
      renderSavedList();
      showToast("Version duplicated.", "success");
    });

    card.querySelector('[data-act="pdf"]').addEventListener("click", async () => {
      const loaded = await apiJson(`/api/resumes/${encodeURIComponent(item.id)}`);
      const prev = state.draft;
      state.draft = loaded;
      await handleExportPdf(false);
      state.draft = prev;
    });

    card.querySelector('[data-act="del"]').addEventListener("click", async () => {
      if (!confirm(`Delete "${item.label}"?`)) return;
      await apiJson(`/api/resumes/${encodeURIComponent(item.id)}`, { method: "DELETE" });
      state.savedList = await apiJson("/api/resumes");
      renderSavedList();
      showToast("Version deleted.");
    });

    container.appendChild(card);
  });
}

// --- Master Profile Editor & PDF Import ---

function updateProfileDirty(isDirty) {
  state.profileDirty = isDirty;
  const indicator = $("profile-dirty-status");
  const saveBtn = $("btn-save-profile");
  if (indicator) indicator.classList.toggle("hidden", !isDirty);
  if (saveBtn) saveBtn.disabled = !isDirty;
}

function markProfileDirty() {
  if (!state.profileDirty) {
    updateProfileDirty(true);
  }
}

function renderProfileEditor() {
  const root = $("profile-editor");
  const p = state.profile;
  if (!p) return;
  root.innerHTML = "";

  // 1. Contact Info
  const contactCard = document.createElement("div");
  contactCard.className = "card profile-card";
  contactCard.innerHTML = `
    <div class="profile-card-head"><h3>Contact information</h3></div>
    <div class="grid-3">
      <div><label class="field-label">Full name</label><input class="input" data-c="full_name" value="${escapeHtml(p.contact.full_name)}" /></div>
      <div><label class="field-label">Location</label><input class="input" data-c="location" value="${escapeHtml(p.contact.location)}" /></div>
      <div><label class="field-label">Phone</label><input class="input" data-c="phone" value="${escapeHtml(p.contact.phone)}" /></div>
      <div><label class="field-label">Email</label><input class="input" data-c="email" value="${escapeHtml(p.contact.email)}" /></div>
      <div><label class="field-label">LinkedIn URL</label><input class="input" data-c="linkedin_url" value="${escapeHtml(p.contact.linkedin_url)}" /></div>
      <div><label class="field-label">Portfolio URL</label><input class="input" data-c="portfolio_url" value="${escapeHtml(p.contact.portfolio_url)}" /></div>
      <div><label class="field-label">GitHub URL (optional)</label><input class="input" data-c="github_url" value="${escapeHtml(p.contact.github_url)}" /></div>
    </div>
  `;
  contactCard.querySelectorAll("[data-c]").forEach((inp) => {
    inp.addEventListener("input", (e) => {
      p.contact[inp.dataset.c] = e.target.value;
      markProfileDirty();
    });
  });
  root.appendChild(contactCard);

  // 2. Summary Baseline
  const sumCard = document.createElement("div");
  sumCard.className = "card profile-card";
  sumCard.innerHTML = `
    <div class="profile-card-head"><h3>Summary baseline</h3></div>
    <div class="grid-2">
      <div>
        <label class="field-label">Baseline summary</label>
        <textarea class="textarea autosize" rows="1" data-s="summary_baseline">${escapeHtml(p.summary_baseline)}</textarea>
      </div>
      <div>
        <label class="field-label">Positioning notes (for Gemini)</label>
        <textarea class="textarea autosize" rows="1" data-s="summary_notes" placeholder="Additional strengths, themes, or target focus…">${escapeHtml(p.summary_notes)}</textarea>
      </div>
    </div>
  `;
  sumCard.querySelectorAll("[data-s]").forEach((inp) => {
    inp.addEventListener("input", (e) => {
      autosize(inp);
      p[inp.dataset.s] = e.target.value;
      markProfileDirty();
    });
  });
  root.appendChild(sumCard);

  // 3. Experience Bank
  const expCard = document.createElement("div");
  expCard.className = "card profile-card";
  expCard.innerHTML = `
    <div class="profile-card-head">
      <h3>Experience bank</h3>
      <button type="button" class="btn btn-secondary btn-sm" data-add-exp>Add role</button>
    </div>
    <div data-list></div>
  `;
  const expList = expCard.querySelector("[data-list]");
  p.experiences.forEach((exp, idx) => {
    const box = document.createElement("div");
    box.className = "entry-block";
    box.innerHTML = `
      <div class="entry-head">
        <strong>${escapeHtml(exp.primary_title || "Role")} — ${escapeHtml(exp.company || "Company")}</strong>
        <button type="button" class="btn btn-ghost btn-sm" data-del>Remove role</button>
      </div>
      <div class="grid-3" style="margin-bottom:8px;">
        <div><label class="field-label">Primary job title</label><input class="input" data-f="primary_title" value="${escapeHtml(exp.primary_title)}" /></div>
        <div><label class="field-label">Company</label><input class="input" data-f="company" value="${escapeHtml(exp.company)}" /></div>
        <div><label class="field-label">Dates</label><input class="input" data-f="date_range" value="${escapeHtml(exp.date_range)}" /></div>
      </div>
      <div class="grid-2" style="margin-bottom:8px;">
        <div>
          <label class="field-label">Approved alternate titles (Gemini may only use these)</label>
          <input class="input" data-list="alternate_titles" value="${escapeHtml(exp.alternate_titles.join(", "))}" placeholder="e.g. Data Analyst, Business Analyst" />
        </div>
        <div>
          <label class="field-label">Track tags</label>
          <input class="input" data-list="tags" value="${escapeHtml(exp.tags.join(", "))}" placeholder="SWE, FDE, Consulting" />
        </div>
      </div>
      <div class="grid-2">
        <div>
          <label class="field-label">Bullets (one per line)</label>
          <textarea class="textarea autosize" rows="1" data-lines="bullets">${escapeHtml(exp.bullets.join("\n"))}</textarea>
        </div>
        <div>
          <label class="field-label">Extra context / raw notes</label>
          <textarea class="textarea autosize" rows="1" data-f="raw_notes" placeholder="Unlisted tech stack, metrics, or scope facts…">${escapeHtml(exp.raw_notes)}</textarea>
        </div>
      </div>
    `;
    box.querySelectorAll("[data-f]").forEach((inp) => {
      inp.addEventListener("input", (e) => {
        if (inp.tagName === "TEXTAREA") autosize(inp);
        exp[inp.dataset.f] = e.target.value;
        markProfileDirty();
      });
    });
    box.querySelectorAll("[data-list]").forEach((inp) => {
      inp.addEventListener("input", (e) => {
        exp[inp.dataset.list] = e.target.value.split(",").map((s) => s.trim()).filter(Boolean);
        markProfileDirty();
      });
    });
    const bTa = box.querySelector('[data-lines="bullets"]');
    bTa.addEventListener("input", (e) => {
      autosize(bTa);
      exp.bullets = e.target.value.split("\n").map((s) => s.trim()).filter(Boolean);
      markProfileDirty();
    });
    box.querySelector("[data-del]").addEventListener("click", () => {
      p.experiences.splice(idx, 1);
      markProfileDirty();
      renderProfileEditor();
    });
    expList.appendChild(box);
  });
  expCard.querySelector("[data-add-exp]").addEventListener("click", () => {
    p.experiences.push({
      id: newLocalId("exp"),
      company: "",
      location: "",
      date_range: "",
      primary_title: "",
      alternate_titles: [],
      tags: [],
      bullets: [],
      raw_notes: "",
    });
    markProfileDirty();
    renderProfileEditor();
  });
  root.appendChild(expCard);

  // 4. Project Bank
  const projCard = document.createElement("div");
  projCard.className = "card profile-card";
  projCard.innerHTML = `
    <div class="profile-card-head">
      <h3>Project bank</h3>
      <button type="button" class="btn btn-secondary btn-sm" data-add-proj>Add project</button>
    </div>
    <div data-list></div>
  `;
  const projList = projCard.querySelector("[data-list]");
  p.projects.forEach((proj, idx) => {
    const box = document.createElement("div");
    box.className = "entry-block";
    box.innerHTML = `
      <div class="entry-head">
        <strong>${escapeHtml(proj.name || "Project")}</strong>
        <button type="button" class="btn btn-ghost btn-sm" data-del>Remove project</button>
      </div>
      <div class="grid-3" style="margin-bottom:8px;">
        <div><label class="field-label">Project name</label><input class="input" data-f="name" value="${escapeHtml(proj.name)}" /></div>
        <div><label class="field-label">URL</label><input class="input" data-f="url" value="${escapeHtml(proj.url)}" /></div>
        <div><label class="field-label">Dates (optional)</label><input class="input" data-f="date_range" value="${escapeHtml(proj.date_range)}" /></div>
      </div>
      <div class="grid-2" style="margin-bottom:8px;">
        <div><label class="field-label">Tech stack</label><input class="input" data-list="tech_stack" value="${escapeHtml(proj.tech_stack.join(", "))}" /></div>
        <div><label class="field-label">Track tags</label><input class="input" data-list="tags" value="${escapeHtml(proj.tags.join(", "))}" /></div>
      </div>
      <div class="grid-2">
        <div><label class="field-label">Bullets (one per line)</label><textarea class="textarea autosize" rows="1" data-lines="bullets">${escapeHtml(proj.bullets.join("\n"))}</textarea></div>
        <div><label class="field-label">Extra context / raw notes</label><textarea class="textarea autosize" rows="1" data-f="raw_notes">${escapeHtml(proj.raw_notes)}</textarea></div>
      </div>
    `;
    box.querySelectorAll("[data-f]").forEach((inp) => {
      inp.addEventListener("input", (e) => {
        if (inp.tagName === "TEXTAREA") autosize(inp);
        proj[inp.dataset.f] = e.target.value;
        markProfileDirty();
      });
    });
    box.querySelectorAll("[data-list]").forEach((inp) => {
      inp.addEventListener("input", (e) => {
        proj[inp.dataset.list] = e.target.value.split(",").map((s) => s.trim()).filter(Boolean);
        markProfileDirty();
      });
    });
    const bTa = box.querySelector('[data-lines="bullets"]');
    bTa.addEventListener("input", (e) => {
      autosize(bTa);
      proj.bullets = e.target.value.split("\n").map((s) => s.trim()).filter(Boolean);
      markProfileDirty();
    });
    box.querySelector("[data-del]").addEventListener("click", () => {
      p.projects.splice(idx, 1);
      markProfileDirty();
      renderProfileEditor();
    });
    projList.appendChild(box);
  });
  projCard.querySelector("[data-add-proj]").addEventListener("click", () => {
    p.projects.push({
      id: newLocalId("proj"),
      name: "",
      url: "",
      tech_stack: [],
      date_range: "",
      tags: [],
      bullets: [],
      raw_notes: "",
    });
    markProfileDirty();
    renderProfileEditor();
  });
  root.appendChild(projCard);

  // 5. Skills Bank
  const skillsCard = document.createElement("div");
  skillsCard.className = "card profile-card";
  skillsCard.innerHTML = `
    <div class="profile-card-head">
      <h3>Skills bank</h3>
      <button type="button" class="btn btn-secondary btn-sm" data-add-skill>Add category</button>
    </div>
    <div data-list></div>
  `;
  const skList = skillsCard.querySelector("[data-list]");
  p.skills.forEach((sk, idx) => {
    const row = document.createElement("div");
    row.className = "skill-edit-row";
    row.innerHTML = `
      <input class="input" data-f="category" value="${escapeHtml(sk.category)}" placeholder="Category" aria-label="Skill category" />
      <textarea class="textarea autosize" rows="1" data-items placeholder="Comma-separated skills" aria-label="Skills">${escapeHtml(sk.items.join(", "))}</textarea>
      <button type="button" class="btn btn-ghost btn-icon-sq" aria-label="Remove skill category">${SVG_CLOSE}</button>
    `;
    row.querySelector('[data-f="category"]').addEventListener("input", (e) => {
      sk.category = e.target.value;
      markProfileDirty();
    });
    const itemsTa = row.querySelector("[data-items]");
    itemsTa.addEventListener("input", (e) => {
      autosize(itemsTa);
      sk.items = e.target.value.split(",").map((s) => s.trim()).filter(Boolean);
      markProfileDirty();
    });
    row.querySelector("button").addEventListener("click", () => {
      p.skills.splice(idx, 1);
      markProfileDirty();
      renderProfileEditor();
    });
    skList.appendChild(row);
  });
  skillsCard.querySelector("[data-add-skill]").addEventListener("click", () => {
    p.skills.push({ id: newLocalId("skill"), category: "", items: [] });
    markProfileDirty();
    renderProfileEditor();
  });
  root.appendChild(skillsCard);

  // 6. Education
  const eduCard = document.createElement("div");
  eduCard.className = "card profile-card";
  eduCard.innerHTML = `
    <div class="profile-card-head">
      <h3>Education</h3>
      <button type="button" class="btn btn-secondary btn-sm" data-add-edu>Add degree</button>
    </div>
    <div data-list></div>
  `;
  const eduList = eduCard.querySelector("[data-list]");
  p.education.forEach((edu, idx) => {
    const row = document.createElement("div");
    row.className = "entry-block";
    row.innerHTML = `
      <div class="entry-head">
        <strong>${escapeHtml(edu.school || "Institution")}</strong>
        <button type="button" class="btn btn-ghost btn-sm" data-del>Remove degree</button>
      </div>
      <div class="grid-2" style="margin-bottom:8px;">
        <div><label class="field-label">School</label><input class="input" data-f="school" value="${escapeHtml(edu.school)}" /></div>
        <div><label class="field-label">Dates</label><input class="input" data-f="date_range" value="${escapeHtml(edu.date_range)}" placeholder="Sep 2019 - May 2023" /></div>
      </div>
      <div class="grid-2">
        <div><label class="field-label">Degree</label><input class="input" data-f="degree" value="${escapeHtml(edu.degree)}" /></div>
        <div><label class="field-label">Details (optional)</label><input class="input" data-f="details" value="${escapeHtml(edu.details)}" placeholder="GPA, coursework, or honors" /></div>
      </div>
    `;
    row.querySelectorAll("[data-f]").forEach((inp) => {
      inp.addEventListener("input", (e) => {
        edu[inp.dataset.f] = e.target.value;
        markProfileDirty();
      });
    });
    row.querySelector("[data-del]").addEventListener("click", () => {
      p.education.splice(idx, 1);
      markProfileDirty();
      renderProfileEditor();
    });
    eduList.appendChild(row);
  });
  eduCard.querySelector("[data-add-edu]").addEventListener("click", () => {
    p.education.push({ id: newLocalId("edu"), school: "", degree: "", date_range: "", details: "" });
    markProfileDirty();
    renderProfileEditor();
  });
  root.appendChild(eduCard);

  // 7. Role Track Presets
  const trackCard = document.createElement("div");
  trackCard.className = "card profile-card";
  trackCard.innerHTML = `
    <div class="profile-card-head">
      <h3>Role track presets</h3>
      <button type="button" class="btn btn-secondary btn-sm" data-add-track>Add track</button>
    </div>
    <div data-list></div>
  `;
  const tList = trackCard.querySelector("[data-list]");
  p.track_presets.forEach((tr, idx) => {
    const box = document.createElement("div");
    box.className = "entry-block";
    box.innerHTML = `
      <div class="entry-head">
        <strong>${escapeHtml(tr.name || "Track")}</strong>
        <button type="button" class="btn btn-ghost btn-sm" data-del>Remove track</button>
      </div>
      <div class="grid-3" style="margin-bottom:8px;">
        <div><label class="field-label">Track name</label><input class="input" data-f="name" value="${escapeHtml(tr.name)}" /></div>
        <div><label class="field-label">Skills heading</label><input class="input" data-f="skills_heading" value="${escapeHtml(tr.skills_heading)}" /></div>
        <div style="display:flex; align-items:end; padding-bottom:6px;">
          <label class="item-check"><input type="checkbox" data-chk ${tr.include_summary ? "checked" : ""} /> Include Summary</label>
        </div>
      </div>
      <div style="margin-bottom:10px;">
        <label class="field-label">Tailoring guidance</label>
        <textarea class="textarea autosize" rows="1" data-f="guidance">${escapeHtml(tr.guidance)}</textarea>
      </div>
      <div>
        <label class="field-label">Default section order</label>
        <div class="track-order-list" data-order></div>
      </div>
    `;
    box.querySelectorAll("[data-f]").forEach((inp) => {
      inp.addEventListener("input", (e) => {
        if (inp.tagName === "TEXTAREA") autosize(inp);
        tr[inp.dataset.f] = e.target.value;
        markProfileDirty();
      });
    });
    box.querySelector("[data-chk]").addEventListener("change", (e) => {
      tr.include_summary = e.target.checked;
      markProfileDirty();
    });
    const orderRow = box.querySelector("[data-order]");
    tr.section_order.forEach((secKey, sIdx) => {
      const label = SECTION_LABELS[secKey] || secKey;
      const pill = document.createElement("div");
      pill.className = "track-order-chip";
      pill.innerHTML = `
        <span>${escapeHtml(label)}</span>
        <button type="button" class="btn btn-ghost btn-icon-sq" data-m="-1" aria-label="Move ${escapeHtml(label)} earlier" ${sIdx === 0 ? "disabled" : ""}>${SVG_CHEVRON_LEFT}</button>
        <button type="button" class="btn btn-ghost btn-icon-sq" data-m="1" aria-label="Move ${escapeHtml(label)} later" ${sIdx === tr.section_order.length - 1 ? "disabled" : ""}>${SVG_CHEVRON_RIGHT}</button>
      `;
      pill.querySelectorAll("[data-m]").forEach((b) => {
        b.addEventListener("click", () => {
          const delta = Number(b.dataset.m);
          const next = sIdx + delta;
          if (next < 0 || next >= tr.section_order.length) return;
          [tr.section_order[sIdx], tr.section_order[next]] = [
            tr.section_order[next],
            tr.section_order[sIdx],
          ];
          markProfileDirty();
          renderProfileEditor();
        });
      });
      orderRow.appendChild(pill);
    });
    box.querySelector("[data-del]").addEventListener("click", () => {
      p.track_presets.splice(idx, 1);
      markProfileDirty();
      renderProfileEditor();
    });
    tList.appendChild(box);
  });
  trackCard.querySelector("[data-add-track]").addEventListener("click", () => {
    p.track_presets.push({
      id: newLocalId("track"),
      name: "New Track",
      guidance: "",
      skills_heading: "Technical Skills",
      include_summary: true,
      section_order: ["summary", "skills", "experience", "projects", "education"],
    });
    markProfileDirty();
    renderProfileEditor();
  });
  root.appendChild(trackCard);

  autosizeActiveTextareas();
}

async function handleSaveProfile() {
  const btn = $("btn-save-profile");
  btn.disabled = true;
  try {
    state.profile = await apiJson("/api/profile", {
      method: "PUT",
      body: JSON.stringify(state.profile),
    });
    updateProfileDirty(false);
    renderTrackPills();
    showToast("Master Profile saved.", "success");
  } catch (err) {
    btn.disabled = false;
    showToast(err.message, "error");
  }
}

async function handleParsePdf() {
  const file = $("import-pdf-file").files?.[0];
  if (!file) {
    showToast("Select a PDF file first.", "error");
    return;
  }
  const btn = $("btn-parse-pdf");
  btn.disabled = true;
  btn.textContent = "Parsing…";
  try {
    const form = new FormData();
    form.append("file", file);
    const res = await fetch("/api/profile/import-pdf", { method: "POST", body: form });
    if (!res.ok) {
      const data = await res.json().catch(() => ({}));
      throw new Error(data.detail || "Failed to parse PDF");
    }
    const parsed = await res.json();
    state.importedPreview = parsed;
    const previewBox = $("import-preview-box");
    previewBox.innerHTML = `
      <strong>Parsed: ${escapeHtml(parsed.contact.full_name || "Unknown")}</strong><br/>
      ${parsed.experiences.length} experience roles, ${parsed.projects.length} projects, ${parsed.skills.length} skill groups, ${parsed.education.length} education entries.<br/>
      <span class="muted">${escapeHtml(parsed.contact.email)} ${escapeHtml(parsed.contact.linkedin_url)}</span>
    `;
    previewBox.classList.remove("hidden");
    btn.className = "btn btn-secondary btn-sm";
    $("btn-import-replace").classList.remove("hidden");
    $("btn-import-merge").classList.remove("hidden");
  } catch (err) {
    showToast(err.message, "error");
  } finally {
    btn.disabled = false;
    btn.textContent = "Parse PDF";
  }
}

async function applyImportedProfile(mode) {
  if (!state.importedPreview) return;
  try {
    if (mode === "merge") {
      state.profile = await apiJson("/api/profile/merge", {
        method: "POST",
        body: JSON.stringify(state.importedPreview),
      });
    } else {
      state.profile = await apiJson("/api/profile", {
        method: "PUT",
        body: JSON.stringify(state.importedPreview),
      });
    }
    $("modal-import").classList.add("hidden");
    updateProfileDirty(false);
    renderProfileEditor();
    renderTrackPills();
    showToast("Profile updated from PDF.", "success");
  } catch (err) {
    showToast(err.message, "error");
  }
}

init().catch((err) => {
  showToast(`Startup error: ${err.message}`, "error");
});
