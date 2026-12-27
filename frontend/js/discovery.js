const STATE_KEY = "pancat_discovery_state_v1";

const state = {
  devices: [],
  sessions: [],
  elements: [],
  selected: new Map(),
  collapsed: new Set(),
  recording: false,
  recordedSteps: [],
};

const $ = (id) => document.getElementById(id);

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function setStatus(msg, type = "") {
  const el = $("statusText");
  if (!el) return;
  el.textContent = msg;
  el.className = type === "err" ? "feedback err" : type === "ok" ? "feedback ok" : "";
}

function clearRecordedSteps() {
  state.recordedSteps = [];
  if ($("recordedStepsHint")) {
    $("recordedStepsHint").textContent = "0 navigation step(s) recorded";
  }
}

function openThumbModal(el, num, primary) {
  const modal = $("thumbModal");
  if (!modal || !el.thumbnail_path) return;
  const displayLabel = (el.aria_label || el.text || "(unlabeled)").slice(0, 120);
  $("thumbModalImg").src = `/api/discovery/thumbnails/${encodeURIComponent(el.thumbnail_path)}`;
  $("thumbModalTitle").textContent = `#${num}  ${el.tag}${el.role ? `:${el.role}` : ""} — ${displayLabel}`;
  $("thumbModalMeta").textContent = primary
    ? `Locator (${primary.strategy}): ${primary.value}  |  matches: ${primary.match_count}${primary.unique ? " (unique)" : ""}`
    : "No candidate locator available";
  modal.hidden = false;
}

function closeThumbModal() {
  const modal = $("thumbModal");
  if (!modal) return;
  modal.hidden = true;
  $("thumbModalImg").src = "";
}

$("thumbModalClose")?.addEventListener("click", closeThumbModal);
$("thumbModalBackdrop")?.addEventListener("click", closeThumbModal);
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && !$("thumbModal")?.hidden) {
    closeThumbModal();
  }
});

function saveState() {
  try {
    sessionStorage.setItem(
      STATE_KEY,
      JSON.stringify({
        sessionId: $("sessionId")?.value || "",
        deviceId: $("deviceSelect")?.value || "",
        groupId: $("groupId")?.value || "",
        family: $("familyInput")?.value || "",
        includeThumbs: Boolean($("includeThumbs")?.checked ?? true),
        hideMissingThumbs: Boolean($("hideMissingThumbs")?.checked ?? true),
        maxElements: $("maxElementsInput")?.value || "120",
        elements: state.elements,
        selected: Array.from(state.selected.entries()),
        collapsed: Array.from(state.collapsed),
        recordedSteps: state.recordedSteps,
      })
    );
  } catch {
    // Ignore storage quota errors if the extracted list is very large
  }
}

function restoreState() {
  try {
    const raw = sessionStorage.getItem(STATE_KEY);
    if (!raw) return;
    const saved = JSON.parse(raw);
    if (Array.isArray(saved.elements)) state.elements = saved.elements;
    if (Array.isArray(saved.selected)) state.selected = new Map(saved.selected);
    if (Array.isArray(saved.collapsed)) state.collapsed = new Set(saved.collapsed);
    if (Array.isArray(saved.recordedSteps)) state.recordedSteps = saved.recordedSteps;

    if (saved.groupId && $("groupId")) $("groupId").value = saved.groupId;
    if (saved.family && $("familyInput")) $("familyInput").value = saved.family;
    if (typeof saved.includeThumbs === "boolean" && $("includeThumbs")) {
      $("includeThumbs").checked = saved.includeThumbs;
    }
    if (typeof saved.hideMissingThumbs === "boolean" && $("hideMissingThumbs")) {
      $("hideMissingThumbs").checked = saved.hideMissingThumbs;
    }
    if (saved.maxElements && $("maxElementsInput")) {
      $("maxElementsInput").value = saved.maxElements;
    }
    if ($("recordedStepsHint")) {
      $("recordedStepsHint").textContent = `${state.recordedSteps.length} navigation step(s) recorded`;
    }
    if (state.elements.length) {
      renderCandidates();
      setStatus(`Restored ${state.elements.length} extracted elements`, "ok");
    }
  } catch {
    // Ignore corrupt sessionStorage entries
  }
}

async function api(path, options = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  const payload = await res.json();
  if (!res.ok || payload.success === false) {
    throw new Error(payload.error?.message || `HTTP ${res.status}`);
  }
  return payload.data;
}

function syncDeviceFields(force = false) {
  const deviceId = $("deviceSelect").value;
  const device = state.devices.find((d) => (d.device_id || d.id) === deviceId);
  if (!device) return;

  if (force) {
    const matchingSession = [...state.sessions]
      .reverse()
      .find((s) => s.device_id === deviceId);
    if (matchingSession && $("sessionId").value !== matchingSession.session_id) {
      $("sessionId").value = matchingSession.session_id;
    } else if (!matchingSession) {
      $("sessionId").value = "";
    }
    clearRecordedSteps();
  }

  if (force && state.selected.size > 0) {
    state.selected.clear();
    renderCandidates();
    setStatus(`Switched to ${deviceId} — cleared previous selections`, "ok");
  }

  const model = device.family || device.model || "";
  if (model && (force || !$("familyInput").value.trim())) {
    $("familyInput").value = model;
  } else if (force) {
    $("familyInput").value = "";
  }
  if (force || !$("groupId").value.trim()) {
    $("groupId").value = `${deviceId.toLowerCase()}-audit`;
  }
  saveState();
}

function syncSessionDevice(force = false) {
  const sid = $("sessionId").value;
  const session = state.sessions.find((s) => s.session_id === sid);
  if (session?.device_id) {
    const changed = $("deviceSelect").value !== session.device_id;
    $("deviceSelect").value = session.device_id;
    syncDeviceFields(force || changed);
  } else {
    saveState();
  }
}

async function loadDevices() {
  const devices = await api("/api/devices");
  state.devices = devices;
  const select = $("deviceSelect");
  if (!devices.length) {
    select.innerHTML = `<option value="">No devices configured</option>`;
    return;
  }
  select.innerHTML = devices
    .map((d) => {
      const id = d.device_id || d.id;
      const label = d.name && d.name !== id ? `${d.name} (${id})` : id;
      return `<option value="${escapeHtml(id)}">${escapeHtml(label)}</option>`;
    })
    .join("");
  syncDeviceFields();
}

async function loadExistingSessions(preferredId = "") {
  const select = $("sessionId");
  const previous = preferredId || select.value;
  const sessions = await api("/api/browser/sessions");
  state.sessions = sessions;

  select.innerHTML = "";
  if (!sessions.length) {
    select.innerHTML = `<option value="">No active sessions</option>`;
    syncSessionButtons();
    return;
  }

  for (const s of sessions) {
    const opt = document.createElement("option");
    opt.value = s.session_id;
    const urlLabel = s.current_url || "unknown";
    opt.textContent = `${s.session_id} — ${s.device_id || "unknown"} (${s.state || "unknown"}) [${urlLabel}]`;
    select.appendChild(opt);
  }

  if (previous && sessions.some((s) => s.session_id === previous)) {
    select.value = previous;
  } else {
    const live = [...sessions]
      .reverse()
      .find((s) => s.current_url && s.current_url !== "about:blank");
    select.value = live ? live.session_id : sessions[sessions.length - 1].session_id;
  }

  syncSessionDevice();
  setStatus(`Attached to session ${select.value}`, "ok");
  syncSessionButtons();
}

function renderCandidates() {
  const q = $("filterInput").value.trim().toLowerCase();
  const hideMissingThumbs = Boolean($("hideMissingThumbs")?.checked ?? true);
  const list = $("candidateList");
  list.innerHTML = "";

  const indexed = state.elements.map((el, index) => ({ el, num: index + 1 }));
  const filtered = indexed.filter(({ el }) => {
    if (hideMissingThumbs && !el.thumbnail_path) return false;
    return `${el.tag} ${el.role || ""} ${el.text} ${el.aria_label || ""}`.toLowerCase().includes(q);
  });

  for (const { el, num } of filtered) {
    const primary = el.locators[0] || null;
    const isChecked = state.selected.has(el.candidate_id);
    const isCollapsed = state.collapsed.has(el.candidate_id);
    const savedLabel = state.selected.get(el.candidate_id)?.label || "";
    const displayLabel = (el.aria_label || el.text || "(unlabeled)").slice(0, 90);
    const li = document.createElement("li");
    li.className = `card${isCollapsed ? " is-collapsed" : ""}`;
    li.innerHTML = `
      <div class="thumb-col">
        ${el.thumbnail_path
          ? `<img class="thumb" src="/api/discovery/thumbnails/${encodeURIComponent(el.thumbnail_path)}" alt="preview" />`
          : `<div class="thumb thumb-placeholder">No preview</div>`}
      </div>
      <div>
        <div class="card-header-row">
          <button type="button" class="collapse-btn" title="${isCollapsed ? "Expand" : "Collapse"}" aria-expanded="${!isCollapsed}">${isCollapsed ? "▸" : "▾"}</button>
          <span class="badge">#${num}</span>
          <span class="badge">${escapeHtml(el.tag)}${el.role ? `:${escapeHtml(el.role)}` : ""}</span>
          <span class="badge ${primary?.unique ? "unique" : ""}">
            ${primary ? `${escapeHtml(primary.match_count)} match` : "no locator"}
          </span>
          <strong>${escapeHtml(displayLabel)}</strong>
        </div>
        <div class="row-actions">
          <label><input type="checkbox" ${isChecked ? "checked" : ""} /> Select</label>
          <input type="text" placeholder="Target label (e.g. security-rules)" value="${escapeHtml(savedLabel)}" />
          <button type="button" class="validate-btn">Highlight</button>
        </div>
      </div>
    `;

    const thumbImg = li.querySelector("img.thumb");
    if (thumbImg) {
      thumbImg.title = "Click to zoom";
      thumbImg.addEventListener("click", () => openThumbModal(el, num, primary));
      thumbImg.addEventListener("error", () => {
        const placeholder = document.createElement("div");
        placeholder.className = "thumb thumb-placeholder";
        placeholder.textContent = "No preview";
        thumbImg.replaceWith(placeholder);
      }, { once: true });
    }

    const collapseBtn = li.querySelector(".collapse-btn");
    const headerRow = li.querySelector(".card-header-row");
    const toggleCollapse = () => {
      if (state.collapsed.has(el.candidate_id)) {
        state.collapsed.delete(el.candidate_id);
      } else {
        state.collapsed.add(el.candidate_id);
      }
      const nowCollapsed = state.collapsed.has(el.candidate_id);
      li.classList.toggle("is-collapsed", nowCollapsed);
      collapseBtn.textContent = nowCollapsed ? "▸" : "▾";
      collapseBtn.title = nowCollapsed ? "Expand" : "Collapse";
      collapseBtn.setAttribute("aria-expanded", String(!nowCollapsed));
      saveState();
    };
    collapseBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      toggleCollapse();
    });
    headerRow.addEventListener("click", toggleCollapse);

    const checkbox = li.querySelector('input[type="checkbox"]');
    const labelInput = li.querySelector('input[type="text"]');
    const validateBtn = li.querySelector(".validate-btn");

    const syncSelection = () => {
      if (checkbox.checked) {
        state.selected.set(el.candidate_id, {
          target_id: el.candidate_id,
          label: labelInput.value.trim() || el.aria_label || el.text.slice(0, 40) || el.candidate_id,
          route_url: el.route_url,
          capture_mode: "element",
          primary_locator: primary,
          fallback_locators: el.locators.slice(1),
          navigation_steps: [...state.recordedSteps],
          reference_thumbnail: el.thumbnail_path,
        });
      } else {
        state.selected.delete(el.candidate_id);
      }
      saveState();
    };

    checkbox.addEventListener("change", syncSelection);
    labelInput.addEventListener("input", () => { if (checkbox.checked) syncSelection(); });
    validateBtn.addEventListener("click", async () => {
      if (!primary) return;
      validateBtn.disabled = true;
      validateBtn.textContent = "Highlighting...";
      try {
        const res = await api("/api/discovery/validate", {
          method: "POST",
          body: JSON.stringify({
            session_id: $("sessionId").value.trim(),
            strategy: primary.strategy,
            value: primary.value,
            highlight: true,
          }),
        });
        setStatus(`Matches: ${res.match_count} (visible: ${res.visible_count})`, "ok");
      } catch (err) {
        setStatus(`Validate failed: ${err.message}`, "err");
      } finally {
        validateBtn.disabled = false;
        validateBtn.textContent = "Highlight";
      }
    });

    list.appendChild(li);
  }
}

async function refreshGroups() {
  const groups = await api("/api/discovery/groups");
  if (!groups.length) {
    $("groupsList").innerHTML = `<div class="field-hint">No target groups saved yet.</div>`;
    return;
  }
  $("groupsList").innerHTML = groups
    .map((g) => {
      const name = escapeHtml(g.name || g.group_id);
      const id = escapeHtml(g.group_id);
      const showId = g.name && g.name !== g.group_id;
      const model = escapeHtml(g.family || "any");
      const count = g.targets.length;
      return `
        <div class="group-card" data-group-id="${id}" data-family="${escapeHtml(g.family || "")}" style="cursor: pointer;" title="Click to load this group into Step 2">
          <div class="group-card-header">
            <div class="group-card-title">
              <strong>${name}</strong>${showId ? ` <span class="group-card-id">(${id})</span>` : ""}
            </div>
            <div class="group-card-actions" style="display:flex;gap:0.35rem;">
              <button type="button" class="group-rename-btn" data-rename-group="${id}" data-group-name="${name}" title="Rename group ${id}">Rename</button>
              <button type="button" class="group-delete-btn" data-delete-id="${id}" title="Delete group ${id}">Delete</button>
            </div>
          </div>
          <div class="group-card-meta">
            <span>Model: ${model}</span>
            <span>Targets: ${count}</span>
          </div>
        </div>
      `;
    })
    .join("");

  $("groupsList").querySelectorAll(".group-card").forEach((card) => {
    card.addEventListener("click", () => {
      $("groupId").value = card.dataset.groupId || "";
      $("familyInput").value = card.dataset.family || "";
      saveState();
      setStatus(`Selected group: ${card.dataset.groupId}`, "ok");
    });
  });

  $("groupsList").querySelectorAll(".group-delete-btn").forEach((btn) => {
    btn.addEventListener("click", async (e) => {
      e.stopPropagation();
      const groupId = btn.dataset.deleteId;
      if (!groupId) return;
      if (!confirm(`Delete saved target group "${groupId}"? This cannot be undone.`)) return;

      btn.disabled = true;
      btn.textContent = "Deleting...";
      try {
        await api(`/api/discovery/groups/${encodeURIComponent(groupId)}`, {
          method: "DELETE",
        });
        if ($("groupId").value.trim() === groupId) {
          $("groupId").value = "";
          $("familyInput").value = "";
          saveState();
        }
        setStatus(`Deleted group "${groupId}"`, "ok");
        await refreshGroups();
      } catch (err) {
        setStatus(`Delete failed: ${err.message}`, "err");
        btn.disabled = false;
        btn.textContent = "Delete";
      }
    });
  });
}

$("deviceSelect").addEventListener("change", () => syncDeviceFields(true));
$("sessionId").addEventListener("change", () => { syncSessionDevice(true); syncSessionButtons(); });
$("groupId")?.addEventListener("input", saveState);
$("familyInput")?.addEventListener("input", saveState);
$("includeThumbs")?.addEventListener("change", saveState);
$("hideMissingThumbs")?.addEventListener("change", () => {
  saveState();
  renderCandidates();
});
$("maxElementsInput")?.addEventListener("input", saveState);


function syncSessionButtons() {
  const hasSelected = Boolean($("sessionId")?.value?.trim());
  const hasAny = state.sessions.length > 0;
  if ($("closeSessionBtn")) $("closeSessionBtn").disabled = !hasSelected;
  if ($("closeAllSessionsBtn")) $("closeAllSessionsBtn").disabled = !hasAny;
}

$("closeSessionBtn")?.addEventListener("click", async () => {
  const sessionId = $("sessionId")?.value?.trim();
  if (!sessionId) return;
  const btn = $("closeSessionBtn");
  btn.disabled = true;
  btn.textContent = "Closing...";
  setStatus(`Closing session ${sessionId}...`);
  try {
    await api(`/api/browser/sessions/${encodeURIComponent(sessionId)}`, {
      method: "DELETE",
    });
    hideSessionReadyModal();
    showBrowserActionBanner(null);
    await loadExistingSessions();
    setStatus(`Closed session ${sessionId}`, "ok");
  } catch (err) {
    setStatus(`Close session failed: ${err.message}`, "err");
  } finally {
    btn.textContent = "Close";
    syncSessionButtons();
  }
});

$("closeAllSessionsBtn")?.addEventListener("click", async () => {
  if (!state.sessions.length) return;
  if (!confirm(`Close all ${state.sessions.length} active browser session(s)?`)) return;
  const btn = $("closeAllSessionsBtn");
  btn.disabled = true;
  btn.textContent = "Closing...";
  const ids = state.sessions.map((s) => s.session_id).filter(Boolean);
  let closed = 0;
  let failed = 0;
  setStatus(`Closing ${ids.length} session(s)...`);
  try {
    for (const sid of ids) {
      try {
        await api(`/api/browser/sessions/${encodeURIComponent(sid)}`, {
          method: "DELETE",
        });
        closed += 1;
      } catch {
        failed += 1;
      }
    }
    hideDiscoveryProgress();
    hideSessionReadyModal();
    showBrowserActionBanner(null);
    state.recording = false;
    clearRecordedSteps();
    saveState();
    await loadExistingSessions();
    setStatus(
      failed
        ? `Closed ${closed} session(s), ${failed} failed`
        : `Closed all ${closed} session(s) — environment reset`,
      failed ? "err" : "ok"
    );
  } finally {
    btn.textContent = "Close All";
    syncSessionButtons();
  }
});

$("refreshSessionsBtn")?.addEventListener("click", async () => {
  const btn = $("refreshSessionsBtn");
  btn.disabled = true;
  try {
    await loadExistingSessions();
  } catch (err) {
    setStatus(`Refresh failed: ${err.message}`, "err");
  } finally {
    btn.disabled = false;
  }
});

/* --- Discovery progress & session-ready pop-up helpers --- */
let _progressTimer = null;
let _progressStartedAt = 0;

function formatElapsed(ms) {
  const totalSec = Math.max(0, Math.floor(ms / 1000));
  const mm = String(Math.floor(totalSec / 60)).padStart(2, "0");
  const ss = String(totalSec % 60).padStart(2, "0");
  return `Elapsed: ${mm}:${ss}`;
}

function showDiscoveryProgress(title, subtitle) {
  const backdrop = $("discovery-progress-backdrop");
  if (!backdrop) return;
  if ($("discovery-progress-title")) $("discovery-progress-title").textContent = title;
  if ($("discovery-progress-subtitle")) $("discovery-progress-subtitle").textContent = subtitle;
  if ($("discovery-progress-elapsed")) $("discovery-progress-elapsed").textContent = "Elapsed: 00:00";
  backdrop.hidden = false;
  _progressStartedAt = Date.now();
  if (_progressTimer) clearInterval(_progressTimer);
  _progressTimer = setInterval(() => {
    const el = $("discovery-progress-elapsed");
    if (el) el.textContent = formatElapsed(Date.now() - _progressStartedAt);
  }, 500);
}

function hideDiscoveryProgress() {
  if (_progressTimer) {
    clearInterval(_progressTimer);
    _progressTimer = null;
  }
  const backdrop = $("discovery-progress-backdrop");
  if (backdrop) backdrop.hidden = true;
}

function showBrowserActionBanner(sessionId) {
  const banner = $("browserActionBanner");
  if (!banner) return;
  if (sessionId) {
    const code = $("browserActionSessionId");
    if (code) code.textContent = sessionId;
    banner.hidden = false;
  } else {
    banner.hidden = true;
  }
}

function showSessionReadyModal(sessionId) {
  const backdrop = $("discovery-ready-backdrop");
  if (!backdrop) return;
  const sidEl = $("discovery-ready-session-id");
  if (sidEl) sidEl.textContent = sessionId || "";
  backdrop.hidden = false;
}

function hideSessionReadyModal() {
  const backdrop = $("discovery-ready-backdrop");
  if (backdrop) backdrop.hidden = true;
}

$("discovery-ready-interact-btn")?.addEventListener("click", () => {
  hideSessionReadyModal();
});

$("discovery-ready-extract-btn")?.addEventListener("click", () => {
  hideSessionReadyModal();
  $("extractBtn")?.click();
});

$("startSessionBtn").addEventListener("click", async () => {
  const deviceId = $("deviceSelect").value;
  if (!deviceId) return alert("Select a device first.");
  const btn = $("startSessionBtn");
  const originalText = btn.textContent;
  btn.disabled = true;
  btn.textContent = "Connecting...";
  setStatus(`Launching browser & logging into ${deviceId}...`);
  showBrowserActionBanner(null);
  showDiscoveryProgress(
    "Opening Browser Session…",
    `Launching browser and logging into ${deviceId}…`
  );
  try {
    const res = await api(`/api/browser/devices/${encodeURIComponent(deviceId)}/login-test`, {
      method: "POST",
      body: JSON.stringify({
        headless: false,
        ignore_https_errors: true,
        keep_open: true,
      }),
    });
    if (!res.authenticated) {
      $("sessionId").value = "";
      showBrowserActionBanner(null);
      setStatus(`Login failed: ${res.message}`, "err");
      return;
    }
    await loadExistingSessions(res.session_id);
    hideDiscoveryProgress();
    showBrowserActionBanner(res.session_id);
    showSessionReadyModal(res.session_id);
    setStatus(`Connected to ${deviceId} (session: ${res.session_id})`, "ok");
  } catch (err) {
    setStatus(`Session failed: ${err.message}`, "err");
  } finally {
    hideDiscoveryProgress();
    btn.disabled = false;
    btn.textContent = originalText;
  }
});

$("recordStepsBtn")?.addEventListener("click", async () => {
  const sessionId = $("sessionId").value.trim();
  if (!sessionId) return alert("Start a session first.");
  const btn = $("recordStepsBtn");
  btn.disabled = true;
  const action = state.recording ? "stop" : "start";
  try {
    const res = await api("/api/discovery/record-steps", {
      method: "POST",
      body: JSON.stringify({ session_id: sessionId, action }),
    });
    state.recording = Boolean(res.recording);
    state.recordedSteps = res.steps || [];
    saveState();
    btn.textContent = state.recording ? "Stop Recording" : "Record Steps";
    $("recordedStepsHint").textContent = state.recording
      ? "Recording clicks in browser..."
      : `${state.recordedSteps.length} navigation step(s) recorded`;
    setStatus(
      state.recording
        ? "Recording navigation clicks in the Playwright window..."
        : `Stopped recording (${state.recordedSteps.length} steps captured)`,
      "ok"
    );
  } catch (err) {
    setStatus(`Record toggle failed: ${err.message}`, "err");
  } finally {
    btn.disabled = false;
  }
});

$("extractBtn").addEventListener("click", async () => {
  const sessionId = $("sessionId").value.trim();
  if (!sessionId) return alert("Start a session first.");

  const includeThumbnails = Boolean($("includeThumbs")?.checked ?? true);
  const rawMax = parseInt($("maxElementsInput")?.value ?? "120", 10);
  const maxElements = Number.isFinite(rawMax) ? Math.min(500, Math.max(1, rawMax)) : 120;
  if ($("maxElementsInput")) $("maxElementsInput").value = String(maxElements);

  const btn = $("extractBtn");
  const originalText = btn.textContent;
  btn.disabled = true;
  btn.textContent = "Extracting...";
  setStatus(
    `Extracting up to ${maxElements} elements (${includeThumbnails ? "with" : "without"} thumbnails)...`
  );
  showDiscoveryProgress(
    "Extracting Elements…",
    `Scanning active browser session (${sessionId}) — up to ${maxElements} elements${includeThumbnails ? " with thumbnails" : ""}…`
  );
  try {
    const data = await api("/api/discovery/extract", {
      method: "POST",
      body: JSON.stringify({
        session_id: sessionId,
        include_thumbnails: includeThumbnails,
        max_elements: maxElements,
      }),
    });
    state.elements = data.elements;
    clearRecordedSteps();
    saveState();
    const hitCap = data.elements.length >= maxElements;
    setStatus(
      `Extracted ${data.elements.length} element(s)${hitCap ? ` (hit max ${maxElements} — raise Max elements to see more)` : ""}`,
      "ok"
    );
    renderCandidates();
  } catch (err) {
    setStatus(`Extract failed: ${err.message}`, "err");
  } finally {
    hideDiscoveryProgress();
    btn.disabled = false;
    btn.textContent = originalText;
  }
});

$("saveBtn").addEventListener("click", async () => {
  const groupId = $("groupId").value.trim();
  if (!groupId) return alert("Enter a Target Group ID (e.g. pa-5580-audit)");
  const targets = Array.from(state.selected.values());
  if (!targets.length) return alert("Select at least one element first.");
  const btn = $("saveBtn");
  const originalText = btn.textContent;
  btn.disabled = true;
  btn.textContent = "Saving...";
  try {
    await api("/api/discovery/groups/targets", {
      method: "POST",
      body: JSON.stringify({
        group_id: groupId,
        family: $("familyInput").value.trim() || null,
        targets,
      }),
    });
    clearRecordedSteps();
    saveState();
    setStatus(`Saved ${targets.length} targets to ${groupId}`, "ok");
    await refreshGroups();
  } catch (err) {
    setStatus(`Save failed: ${err.message}`, "err");
  } finally {
    btn.disabled = false;
    btn.textContent = originalText;
  }
});

$("filterInput").addEventListener("input", renderCandidates);

$("clearListBtn")?.addEventListener("click", () => {
  if (!state.elements.length && !state.selected.size && !state.recordedSteps.length) return;
  state.elements = [];
  state.selected.clear();
  state.collapsed.clear();
  clearRecordedSteps();
  if ($("filterInput")) $("filterInput").value = "";
  saveState();
  renderCandidates();
  setStatus("Cleared extracted list", "ok");
});

restoreState();
Promise.all([loadDevices(), loadExistingSessions(), refreshGroups()]).catch((err) => {
  setStatus(`Init warning: ${err.message}`, "err");
});

document.addEventListener("click", async (ev) => {
  const btn = ev.target.closest("[data-rename-group]");
  if (!btn) return;
  ev.stopPropagation();
  const oldId = btn.getAttribute("data-rename-group");
  const oldName = btn.getAttribute("data-group-name") || oldId;
  const input = prompt("New group name:", oldId);
  if (input === null) return;
  const next = input.trim();
  if (!next || next === oldId) return;
  try {
    const res = await api(`/api/discovery/groups/${encodeURIComponent(oldId)}`, {
      method: "PATCH",
      body: JSON.stringify({
        new_group_id: next,
        name: next,
      }),
    });
    const updatedId = res?.group_id || next;
    const updatedName = res?.name || next;
    const card = btn.closest(".group-card");
    if (card) {
      card.setAttribute("data-group-id", updatedId);
      const titleEl = card.querySelector(".group-card-title");
      if (titleEl) {
        titleEl.innerHTML = `<strong>${escapeHtml(updatedName)}</strong>${updatedName !== updatedId ? ` <span class="group-card-id">(${escapeHtml(updatedId)})</span>` : ""}`;
      }
      btn.setAttribute("data-rename-group", updatedId);
      btn.setAttribute("data-group-name", updatedName);
      btn.setAttribute("title", `Rename group ${updatedId}`);
      const delBtn = card.querySelector(".group-delete-btn");
      if (delBtn) {
        delBtn.setAttribute("data-delete-id", updatedId);
        delBtn.setAttribute("title", `Delete group ${updatedId}`);
      }
    }
    const groupIdEl = $("groupId");
    if (groupIdEl) {
      const currentVal = groupIdEl.value.trim();
      if (currentVal === oldId || currentVal === oldName) {
        groupIdEl.value = updatedName;
        groupIdEl.dispatchEvent(new Event("input", { bubbles: true }));
      }
    }
    await refreshGroups();
    setStatus(`Renamed group ${oldId} -> ${updatedId}`, "ok");
  } catch (err) {
    setStatus(`Rename failed: ${err.message}`, "err");
  }
});