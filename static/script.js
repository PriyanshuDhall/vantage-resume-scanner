/* Vantage — client-side orchestration. No frameworks: this is a single
   Flask-served page, so vanilla DOM + fetch keeps the surface small. */

(() => {
  "use strict";

  const $ = (sel) => document.querySelector(sel);

  const resumeInput = $("#resume-input");
  const jdInput = $("#jd-input");
  const resumeCount = $("#resume-count");
  const jdCount = $("#jd-count");
  const scanForm = $("#scan-form");
  const scanBtn = $("#scan-btn");
  const formError = $("#form-error");
  const uploadBtn = $("#upload-pdf-btn");
  const pdfFileInput = $("#pdf-file-input");
  const uploadStatus = $("#upload-status");

  const scanBed = $("#scan-bed");
  const scanningState = $("#scanning-state");
  const scanningLabel = $("#scanning-label");
  const results = $("#results");

  let lastAnalysis = null;
  let lastResumeText = "";
  let lastJdText = "";
  let lastTailored = null;
  let lastRoleTitle = "";

  const countWords = (text) => (text.trim() ? text.trim().split(/\s+/).length : 0);

  resumeInput.addEventListener("input", () => { resumeCount.textContent = countWords(resumeInput.value); });
  jdInput.addEventListener("input", () => { jdCount.textContent = countWords(jdInput.value); });

  // -------------------------------------------------------------- pdf upload

  async function uploadPdfAndFillResume(file) {
    if (!file) return;
    if (!file.name.toLowerCase().endsWith(".pdf")) {
      uploadStatus.textContent = "Please choose a .pdf file.";
      uploadStatus.className = "upload-status err";
      return;
    }
    uploadBtn.disabled = true;
    uploadStatus.textContent = "Extracting text\u2026";
    uploadStatus.className = "upload-status";

    const formData = new FormData();
    formData.append("file", file);

    try {
      const res = await fetch("/extract-pdf-text", { method: "POST", body: formData });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(data.error || "Could not read that PDF.");
      }
      resumeInput.value = data.text;
      resumeCount.textContent = countWords(resumeInput.value);
      uploadStatus.textContent = `Extracted from ${file.name} (${data.pages} page${data.pages === 1 ? "" : "s"}, ${countWords(data.text)} words)`;
      uploadStatus.className = "upload-status ok";
    } catch (err) {
      uploadStatus.textContent = err.message || "Could not read that PDF.";
      uploadStatus.className = "upload-status err";
    } finally {
      uploadBtn.disabled = false;
      pdfFileInput.value = "";
    }
  }

  uploadBtn.addEventListener("click", () => pdfFileInput.click());
  pdfFileInput.addEventListener("change", () => uploadPdfAndFillResume(pdfFileInput.files[0]));

  const resumePane = resumeInput.closest(".tray-pane");
  ["dragenter", "dragover"].forEach((evt) => {
    resumePane.addEventListener(evt, (e) => {
      e.preventDefault();
      resumePane.classList.add("drag-over");
    });
  });
  ["dragleave", "drop"].forEach((evt) => {
    resumePane.addEventListener(evt, (e) => {
      e.preventDefault();
      resumePane.classList.remove("drag-over");
    });
  });
  resumePane.addEventListener("drop", (e) => {
    const file = e.dataTransfer.files && e.dataTransfer.files[0];
    if (file) uploadPdfAndFillResume(file);
  });

  // -------------------------------------------------------------- helpers

  function escapeHtml(str) {
    return (str || "").replace(/[&<>"']/g, (c) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    }[c]));
  }

  // Never rely on window.alert() for errors — if the person's browser
  // has "prevent this page from creating additional dialogs" active
  // (which Chrome offers after a couple of alerts on the same page),
  // every subsequent alert() silently no-ops. That's indistinguishable
  // from "nothing happens" and was a real, unreproducible-by-me
  // candidate for a reported "download button doesn't work" bug — an
  // always-visible inline banner can't be silenced that way.
  function showActionError(message) {
    const banner = $("#action-error-banner");
    if (!banner) { console.error(message); return; }
    banner.innerHTML = `<span>${escapeHtml(message)}</span><button type="button" aria-label="Dismiss">&times;</button>`;
    banner.hidden = false;
    banner.querySelector("button").addEventListener("click", () => { banner.hidden = true; });
    banner.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  function clearActionError() {
    const banner = $("#action-error-banner");
    if (banner) banner.hidden = true;
  }

  async function postJson(url, payload) {
    const res = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    let data;
    try { data = await res.json(); } catch { data = {}; }
    if (!res.ok) {
      throw new Error(data.error || `Request failed (${res.status})`);
    }
    return data;
  }

  const SCAN_MESSAGES = [
    "Reading resume structure…",
    "Cross-referencing job requirements…",
    "Scoring category coverage…",
    "Running ATS compatibility checks…",
  ];

  function cycleScanningLabel() {
    let i = 0;
    scanningLabel.textContent = SCAN_MESSAGES[0];
    return setInterval(() => {
      i = (i + 1) % SCAN_MESSAGES.length;
      scanningLabel.textContent = SCAN_MESSAGES[i];
    }, 900);
  }

  // -------------------------------------------------------------- submit

  scanForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    formError.hidden = true;

    const resume = resumeInput.value.trim();
    const jd = jdInput.value.trim();

    if (!resume || !jd) {
      formError.textContent = "Paste both your resume and the job description before scanning.";
      formError.hidden = false;
      return;
    }

    scanBtn.disabled = true;
    scanBed.hidden = true;
    results.hidden = true;
    scanningState.hidden = false;
    const labelTimer = cycleScanningLabel();

    try {
      const data = await postJson("/analyze", { resume, job_description: jd });
      lastAnalysis = data;
      lastResumeText = resume;
      lastJdText = jd;
      lastRoleTitle = data.role_title || "";
      renderResults(data);
      scanningState.hidden = true;
      results.hidden = false;
      results.scrollIntoView({ behavior: "smooth", block: "start" });
    } catch (err) {
      scanningState.hidden = true;
      scanBed.hidden = false;
      formError.textContent = err.message || "Something went wrong. Please try again.";
      formError.hidden = false;
    } finally {
      clearInterval(labelTimer);
      scanBtn.disabled = false;
    }
  });

  // -------------------------------------------------------------- results

  function renderResults(data) {
    renderDial(data.match_score || 0, data.role_title, data.integrity, data.score_breakdown);
    renderRadar(data.radar || []);
    renderAts(data.ats);
    renderSummary(data);

    const sufficient = data.integrity && data.integrity.sufficient;
    $("#gap-panel").hidden = !!sufficient;
    $("#tailor-panel").hidden = !sufficient;

    if (!sufficient) {
      $("#gap-reason").textContent = (data.integrity && data.integrity.reason) || "";
      const hasProject = data.project_gap && data.project_idea;
      $("#gap-project-block").hidden = !hasProject;
      if (hasProject) {
        $("#gap-project-text").textContent = data.project_idea;
        const linksWrap = $("#gap-resources");
        linksWrap.innerHTML = "";
        (data.gap_resources || []).forEach((r) => {
          const item = document.createElement("div");
          item.className = "resource-item";
          const a = document.createElement("a");
          a.href = r.url; a.target = "_blank"; a.rel = "noopener noreferrer";
          a.className = "resource-link"; a.textContent = r.label;
          item.appendChild(a);
          if (r.note) {
            const note = document.createElement("p");
            note.className = "resource-note";
            note.textContent = r.note;
            item.appendChild(note);
          }
          linksWrap.appendChild(item);
        });
      }
    } else {
      $("#tailor-output").hidden = true;
      lastTailored = null;
    }
  }

  function renderDial(score, roleTitle, integrity, breakdown) {
    const clamped = Math.max(0, Math.min(100, score));
    const circumference = 251.2;
    const offset = circumference - (clamped / 100) * circumference;
    const fill = $("#dial-fill");
    fill.style.strokeDashoffset = String(circumference);

    let color = "var(--alert)";
    if (clamped >= 55) color = "var(--signal)";
    else if (clamped >= 35) color = "var(--brass)";
    fill.style.stroke = color;

    requestAnimationFrame(() => { fill.style.strokeDashoffset = String(offset); });

    animateNumber($("#score-number"), 0, Math.round(clamped), 900);
    $("#role-title").textContent = roleTitle ? `Scanned against: ${roleTitle}` : "";
    $("#dial-breakdown").textContent = breakdown
      ? `LLM judgment ${breakdown.llm_judgment} · keyword overlap ${breakdown.keyword_overlap}`
      : "";
    const chip = $("#gate-chip");
    const sufficient = integrity && integrity.sufficient;
    chip.className = "gate-chip " + (sufficient ? "sufficient" : "insufficient");
    chip.textContent = sufficient
      ? `Above threshold (${integrity.threshold}) — ready to tailor`
      : `Below threshold (${integrity ? integrity.threshold : 55}) — build first`;
  }

  function animateNumber(el, from, to, duration) {
    const start = performance.now();
    function tick(now) {
      const p = Math.min(1, (now - start) / duration);
      const eased = 1 - Math.pow(1 - p, 3);
      el.textContent = Math.round(from + (to - from) * eased);
      if (p < 1) requestAnimationFrame(tick);
    }
    requestAnimationFrame(tick);
  }

  function renderRadar(radarData) {
    const mount = $("#radar-mount");
    if (!radarData.length) { mount.innerHTML = ""; return; }

    const size = 260, cx = size / 2, cy = size / 2 - 6, r = 92;
    const n = radarData.length;
    const angleFor = (i) => (Math.PI * 2 * i) / n - Math.PI / 2;

    const point = (i, frac) => {
      const a = angleFor(i);
      return [cx + Math.cos(a) * r * frac, cy + Math.sin(a) * r * frac];
    };

    const rings = [0.25, 0.5, 0.75, 1].map((frac) => {
      const pts = radarData.map((_, i) => point(i, frac).join(",")).join(" ");
      return `<polygon points="${pts}" fill="none" stroke="var(--line-quiet)" stroke-width="1"/>`;
    }).join("");

    const spokes = radarData.map((_, i) => {
      const [x, y] = point(i, 1);
      return `<line x1="${cx}" y1="${cy}" x2="${x}" y2="${y}" stroke="var(--line-quieter)" stroke-width="1"/>`;
    }).join("");

    const dataPts = radarData.map((d, i) => {
      const frac = d.required ? Math.min(1, d.matched / d.required) : (d.matched > 0 ? 1 : 0);
      return point(i, Math.max(frac, 0.04));
    });
    const dataPoly = dataPts.map((p) => p.join(",")).join(" ");

    const labels = radarData.map((d, i) => {
      const [x, y] = point(i, 1.26);
      const anchor = Math.abs(Math.cos(angleFor(i))) < 0.35 ? "middle" : (Math.cos(angleFor(i)) > 0 ? "start" : "end");
      const short = d.category.replace(" & ", " &\n").split("\n");
      return `<text x="${x}" y="${y}" text-anchor="${anchor}" class="radar-label">${escapeHtml(d.category)}</text>`;
    }).join("");

    mount.innerHTML = `
      <svg viewBox="0 0 ${size} ${size - 20}" role="img" aria-label="Skill coverage radar chart">
        <style>
          .radar-label { font-family: var(--font-mono); font-size: 8.5px; fill: var(--text-low); }
        </style>
        ${rings}${spokes}
        <polygon points="${dataPoly}" fill="var(--brass)" fill-opacity="0.22" stroke="var(--brass-soft)" stroke-width="1.6"/>
        ${dataPts.map((p) => `<circle cx="${p[0]}" cy="${p[1]}" r="2.4" fill="var(--brass-soft)"/>`).join("")}
        ${labels}
      </svg>`;
  }

  function renderAts(ats) {
    $("#ats-score-inline").textContent = ats ? `${ats.score}/100` : "";
    const list = $("#ats-list");
    list.innerHTML = "";
    (ats && ats.checks || []).forEach((c) => {
      const li = document.createElement("li");
      li.className = "ats-item " + (c.passed ? "pass" : "fail");
      const mark = c.passed
        ? `<svg class="ats-mark" viewBox="0 0 16 16" fill="none"><circle cx="8" cy="8" r="7" stroke="currentColor" stroke-width="1.3"/><path d="M5 8.2L7 10.2L11 6" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/></svg>`
        : `<svg class="ats-mark" viewBox="0 0 16 16" fill="none"><circle cx="8" cy="8" r="7" stroke="currentColor" stroke-width="1.3"/><path d="M5.5 5.5L10.5 10.5M10.5 5.5L5.5 10.5" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/></svg>`;
      li.innerHTML = `${mark}<span><span class="ats-item-label">${escapeHtml(c.label)}</span><span class="ats-item-detail">${escapeHtml(c.detail)}</span></span>`;
      list.appendChild(li);
    });
  }

  function renderSummary(data) {
    $("#summary-text").textContent = data.summary || "";
    const matchedWrap = $("#matched-skills");
    const missingWrap = $("#missing-skills");
    matchedWrap.innerHTML = "";
    missingWrap.innerHTML = "";
    (data.matched_skills || []).forEach((s) => {
      const c = document.createElement("span"); c.className = "chip matched"; c.textContent = s;
      matchedWrap.appendChild(c);
    });
    (data.missing_skills || []).forEach((s) => {
      const c = document.createElement("span"); c.className = "chip missing"; c.textContent = s;
      missingWrap.appendChild(c);
    });
    if (!(data.matched_skills || []).length) matchedWrap.innerHTML = '<span class="chip">None detected</span>';
    if (!(data.missing_skills || []).length) missingWrap.innerHTML = '<span class="chip">None detected</span>';
  }

  $("#dial-explain-toggle").addEventListener("click", () => {
    const panel = $("#dial-explain");
    panel.hidden = !panel.hidden;
    $("#dial-explain-toggle").textContent = panel.hidden ? "What do these numbers mean?" : "Hide explanation";
  });

  // -------------------------------------------------------------- tailor

  $("#tailor-btn").addEventListener("click", async () => {
    const btn = $("#tailor-btn");
    btn.disabled = true;
    clearActionError();
    const originalLabel = btn.innerHTML;
    btn.innerHTML = "<span>Tailoring…</span>";
    try {
      const data = await postJson("/tailor-resume", { resume: lastResumeText, job_description: lastJdText });
      if (!data.sufficient) {
        // Gate flipped server-side (shouldn't normally happen mid-session) — reflect it honestly.
        $("#tailor-panel").hidden = true;
        $("#gap-panel").hidden = false;
        $("#gap-reason").textContent = (data.integrity && data.integrity.reason) || "";
        return;
      }
      lastTailored = data;
      $("#agent-trace-panel").hidden = true;
      renderTailored(data);
      $("#tailor-output").hidden = false;
      // Auto-run the compatibility re-check right away instead of making
      // this a separate manual click — the single-pass flow otherwise
      // never shows a post-tailor score at all, unlike agent mode, which
      // was a real, confusing inconsistency between the two paths.
      await runRecheck({ silent: true });
    } catch (err) {
      showActionError(err.message || "Could not generate a tailored resume right now.");
    } finally {
      btn.disabled = false;
      btn.innerHTML = originalLabel;
    }
  });

  $("#agent-btn").addEventListener("click", async () => {
    const btn = $("#agent-btn");
    btn.disabled = true;
    clearActionError();
    const originalLabel = btn.innerHTML;
    btn.innerHTML = "<span>Running agent\u2026</span>";
    try {
      const data = await postJson("/tailor-resume/agent", { resume: lastResumeText, job_description: lastJdText });
      if (!data.sufficient) {
        $("#tailor-panel").hidden = true;
        $("#gap-panel").hidden = false;
        $("#gap-reason").textContent = (data.integrity && data.integrity.reason) || "";
        return;
      }
      lastTailored = data;
      renderTailored(data);
      renderAgentTrace(data.agent_trace || [], data.final_score);
      $("#tailor-output").hidden = false;
    } catch (err) {
      showActionError(err.message || "Could not run the tailoring agent right now.");
    } finally {
      btn.disabled = false;
      btn.innerHTML = originalLabel;
    }
  });

  function renderAgentTrace(trace, finalScore) {
    const panel = $("#agent-trace-panel");
    if (!trace.length) { panel.hidden = true; return; }

    const rows = trace.map((step) => {
      const deltaClass = step.delta > 0 ? "up" : "flat";
      const deltaSign = step.delta > 0 ? "+" : "";
      const decisionLabel = {
        continuing: "Continuing",
        stopped_diminishing_returns: "Stopped \u2014 diminishing returns",
        stopped_max_iterations: "Stopped \u2014 max iterations",
        stopped_on_error: "Stopped \u2014 error",
      }[step.decision] || step.decision;
      const decisionClass = step.decision === "continuing" ? "continuing" : "";
      return `
        <div class="agent-trace-step">
          <span class="agent-trace-iter">Pass ${step.iteration}</span>
          <span class="agent-trace-scores">${step.score_before} \u2192 ${step.score_after}</span>
          <span class="agent-trace-delta ${deltaClass}">${deltaSign}${step.delta} pts</span>
          <span class="agent-trace-decision ${decisionClass}">${escapeHtml(decisionLabel)}</span>
        </div>`;
    }).join("");

    panel.innerHTML = `
      <p class="agent-trace-heading">Agent trace \u2014 ${trace.length} pass${trace.length === 1 ? "" : "es"}, final score ${finalScore}</p>
      ${rows}
    `;
    panel.hidden = false;
  }

  function renderTailored(data) {
    const t = data.tailored;

    $("#compare-panel").hidden = true;
    $("#compare-panel").innerHTML = "";

    const fabBanner = $("#fabrication-banner");
    if (data.fabrication_warning) {
      fabBanner.textContent = data.fabrication_warning;
      fabBanner.hidden = false;
    } else fabBanner.hidden = true;

    const pfBanner = $("#pagefit-banner");
    if (data.page_fit_warning) {
      pfBanner.textContent = data.page_fit_warning;
      pfBanner.hidden = false;
    } else pfBanner.hidden = true;

    $("#resume-paper").innerHTML = renderPaperHtml(t);
    $("#extraction-json").textContent = JSON.stringify(data.extraction, null, 2);
    renderRedline(t);
  }

  function renderPaperHtml(t) {
    const h = t.header_lines || [];
    const name = h[0] || "Candidate";
    const contact = h.slice(1).join(" · ");
    let html = `<h3 class="p-name">${escapeHtml(name)}</h3>`;
    if (contact) html += `<p class="p-contact">${escapeHtml(contact)}</p>`;
    html += `<hr class="p-rule">`;

    if (t.sections.Summary) {
      html += `<h4 class="p-heading">Summary</h4><p>${escapeHtml(t.sections.Summary)}</p>`;
    }

    ["Experience", "Projects"].forEach((section) => {
      const entries = t.sections[section];
      if (!entries || !entries.length) return;
      html += `<h4 class="p-heading">${section}</h4>`;
      entries.forEach((e) => {
        const titleLine = [e.title, e.org].filter(Boolean).join(" — ");
        html += `<div class="p-entry"><div class="p-entry-title"><span>${escapeHtml(titleLine)}</span><span class="p-entry-dates">${escapeHtml(e.dates || "")}</span></div>`;
        if (e.bullets && e.bullets.length) {
          html += `<ul class="p-bullets">` + e.bullets.map((b) =>
            `<li class="${b.status}">${escapeHtml(b.text)}</li>`
          ).join("") + `</ul>`;
        }
        html += `</div>`;
      });
    });

    const edu = t.sections.Education;
    if (edu && edu.length) {
      html += `<h4 class="p-heading">Education</h4>`;
      edu.forEach((e) => {
        const titleLine = [e.title, e.org].filter(Boolean).join(" — ");
        const gpa = e.gpa ? ` (GPA: ${escapeHtml(e.gpa)})` : "";
        html += `<div class="p-entry"><div class="p-entry-title"><span>${escapeHtml(titleLine)}${gpa}</span><span class="p-entry-dates">${escapeHtml(e.dates || "")}</span></div></div>`;
      });
    }

    if (t.sections.Skills && t.sections.Skills.length) {
      html += `<h4 class="p-heading">Skills</h4><p class="p-skills">${escapeHtml(t.sections.Skills.join(", "))}</p>`;
    }

    // Any other section (Certifications, Achievements, Publications,
    // Leadership, etc.) — previously omitted from the preview entirely,
    // which hid the fact that it had also been dropped from the actual
    // tailored output. See resume_tailor.py's KNOWN_SECTIONS carry-through.
    const knownSections = new Set(["Summary", "Experience", "Projects", "Education", "Skills"]);
    Object.keys(t.sections).forEach((key) => {
      const value = t.sections[key];
      if (knownSections.has(key) || !Array.isArray(value) || !value.length) return;
      html += `<h4 class="p-heading">${escapeHtml(key)}</h4><ul class="p-bullets">` +
        value.map((line) => `<li>${escapeHtml(String(line))}</li>`).join("") + `</ul>`;
    });

    return html;
  }

  function renderRedline(t) {
    const list = $("#redline-list");
    list.innerHTML = "";
    let anyReworded = false;

    ["Experience", "Projects"].forEach((section) => {
      const entries = t.sections[section] || [];
      entries.forEach((e) => {
        (e.bullets || []).forEach((b) => {
          if (b.status === "reworded" && b.original !== b.text) {
            anyReworded = true;
            const div = document.createElement("div");
            div.className = "redline-item reworded";
            div.innerHTML = `<span class="redline-tag">Reworded</span>` +
              `<span class="redline-old">${escapeHtml(b.original)}</span>` +
              `<span class="redline-new">${escapeHtml(b.text)}</span>`;
            list.appendChild(div);
          }
        });
      });
    });

    if (!anyReworded) {
      const div = document.createElement("div");
      div.className = "redline-item";
      div.innerHTML = `<span class="redline-tag">Kept</span><span class="redline-new">Every bullet was already a strong match — nothing needed rewording.</span>`;
      list.appendChild(div);
    }
  }

  $("#extraction-toggle").addEventListener("click", () => {
    const pre = $("#extraction-json");
    const caret = $("#extraction-caret");
    pre.hidden = !pre.hidden;
    caret.classList.toggle("open", !pre.hidden);
  });

  // ------------------------------------------------------ re-check / compare

  function tailoredToPlainText(t) {
    // Mirrors resume_export.py's structure closely enough that re-scoring
    // this text is a faithful stand-in for "re-upload the tailored PDF" —
    // without depending on a PDF-extraction step this app doesn't have.
    const lines = [];
    lines.push(...(t.header_lines || []));
    lines.push("");
    if (t.sections.Summary) { lines.push("Summary"); lines.push(t.sections.Summary); lines.push(""); }
    ["Experience", "Projects"].forEach((section) => {
      const entries = t.sections[section];
      if (!entries || !entries.length) return;
      lines.push(section);
      entries.forEach((e) => {
        const title = [e.title, e.org].filter(Boolean).join(" -- ");
        lines.push(`${title} ${e.dates || ""}`.trim());
        (e.bullets || []).forEach((b) => lines.push(`- ${b.text}`));
      });
      lines.push("");
    });
    const edu = t.sections.Education;
    if (edu && edu.length) {
      lines.push("Education");
      edu.forEach((e) => {
        const title = [e.title, e.org].filter(Boolean).join(" -- ");
        const gpa = e.gpa ? ` GPA: ${e.gpa}` : "";
        lines.push(`${title} ${e.dates || ""}${gpa}`.trim());
      });
      lines.push("");
    }
    if (t.sections.Skills && t.sections.Skills.length) {
      lines.push("Skills");
      lines.push(t.sections.Skills.join(", "));
      lines.push("");
    }
    // Any other section (Certifications, Achievements, etc.) — omitting
    // these here would make the "re-check compatibility" score look
    // artificially fine even after fixing the actual drop bug, since
    // this text is what gets re-scored. See resume_tailor.py's
    // KNOWN_SECTIONS carry-through for the underlying fix.
    const knownSections = new Set(["Summary", "Experience", "Projects", "Education", "Skills"]);
    Object.keys(t.sections).forEach((key) => {
      const value = t.sections[key];
      if (knownSections.has(key) || !Array.isArray(value) || !value.length) return;
      lines.push(key);
      value.forEach((line) => lines.push(`- ${line}`));
      lines.push("");
    });
    return lines.join("\n").trim();
  }

  $("#recheck-btn").addEventListener("click", () => runRecheck({ silent: false }));

  async function runRecheck({ silent }) {
    if (!lastTailored) return;
    const btn = $("#recheck-btn");
    if (!silent) { btn.disabled = true; clearActionError(); }
    const originalLabel = btn.innerHTML;
    if (!silent) btn.innerHTML = "<span>Re-scanning tailored version…</span>";
    try {
      const tailoredText = tailoredToPlainText(lastTailored.tailored);
      const fresh = await postJson("/analyze", { resume: tailoredText, job_description: lastJdText });
      renderCompare(lastAnalysis, fresh);
    } catch (err) {
      // On the automatic silent run, a failure here just means the score
      // comparison doesn't appear — the tailored resume itself is still
      // fully usable, so this shouldn't interrupt the person with an
      // error for something that isn't blocking.
      if (!silent) showActionError(err.message || "Could not re-check the tailored resume.");
    } finally {
      if (!silent) { btn.disabled = false; btn.innerHTML = originalLabel; }
    }
  }

  function renderCompare(before, after) {
    const panel = $("#compare-panel");
    const beforeScore = before.match_score || 0;
    const afterScore = after.match_score || 0;
    const delta = afterScore - beforeScore;
    const deltaClass = delta > 0 ? "up" : (delta < 0 ? "down" : "flat");
    const deltaSign = delta > 0 ? "+" : "";

    const bb = before.score_breakdown || {};
    const ab = after.score_breakdown || {};

    panel.innerHTML = `
      <p class="compare-heading">Original vs. tailored — same job description, req ${escapeHtml(before.request_id || "?")} → ${escapeHtml(after.request_id || "?")}</p>
      <div class="compare-scores">
        <div class="compare-score-block"><div class="compare-score-num">${beforeScore}</div><div class="compare-score-label">Original</div></div>
        <div class="compare-arrow">→</div>
        <div class="compare-score-block"><div class="compare-score-num">${afterScore}</div><div class="compare-score-label">Tailored</div></div>
        <div class="compare-delta ${deltaClass}">${deltaSign}${delta} pts</div>
      </div>
      <div class="compare-breakdown-grid">
        <div class="compare-breakdown-col">
          <h5>Original breakdown</h5>
          <div class="compare-breakdown-row"><span>LLM judgment</span><span>${bb.llm_judgment ?? "—"}</span></div>
          <div class="compare-breakdown-row"><span>Keyword overlap</span><span>${bb.keyword_overlap ?? "—"}</span></div>
        </div>
        <div class="compare-breakdown-col">
          <h5>Tailored breakdown</h5>
          <div class="compare-breakdown-row"><span>LLM judgment</span><span>${ab.llm_judgment ?? "—"}</span></div>
          <div class="compare-breakdown-row"><span>Keyword overlap</span><span>${ab.keyword_overlap ?? "—"}</span></div>
        </div>
      </div>
      <div class="compare-keywords">
        <h5>Newly-matched JD keywords after tailoring</h5>
        <div class="chip-row">${newlyMatchedChips(before, after)}</div>
      </div>
      <p class="compare-note">Tailoring only rewords and reprioritizes content already in your original resume — it never invents a skill you didn't have. So this delta reflects genuine wording alignment with the JD, not fabricated content.</p>
    `;
    panel.hidden = false;
  }

  function newlyMatchedChips(before, after) {
    const beforeMatched = new Set((before.keyword_matched || []).map((k) => k.toLowerCase()));
    const afterMatched = (after.keyword_matched || []);
    const newly = afterMatched.filter((k) => !beforeMatched.has(k.toLowerCase()));
    if (!newly.length) return '<span class="chip">No new literal keyword matches — try reviewing the redline below.</span>';
    return newly.map((k) => `<span class="chip matched">${escapeHtml(k)}</span>`).join("");
  }

  $("#copy-btn").addEventListener("click", async () => {
    if (!lastTailored) return;
    const btn = $("#copy-btn");
    clearActionError();
    try {
      await navigator.clipboard.writeText(tailoredToPlainText(lastTailored.tailored));
      btn.classList.add("copied");
      const label = btn.querySelector("span");
      const original = label.textContent;
      label.textContent = "Copied!";
      setTimeout(() => { btn.classList.remove("copied"); label.textContent = original; }, 1600);
    } catch (err) {
      showActionError("Could not copy to clipboard — your browser may be blocking it.");
    }
  });

  $("#download-btn").addEventListener("click", async () => {
    if (!lastTailored) return;
    const btn = $("#download-btn");
    btn.disabled = true;
    clearActionError();
    try {
      const res = await fetch("/tailor-resume/pdf", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          tailored: lastTailored.tailored,
          candidate_name: (lastTailored.tailored.header_lines || [])[0] || "",
          role_title: lastRoleTitle || "role",
        }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.error || "Could not generate the PDF.");
      }
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      const disposition = res.headers.get("Content-Disposition") || "";
      const match = disposition.match(/filename="?([^"]+)"?/);
      a.download = match ? match[1] : "resume.pdf";
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
    } catch (err) {
      showActionError(err.message || "Could not download the PDF.");
    } finally {
      btn.disabled = false;
    }
  });
})();
