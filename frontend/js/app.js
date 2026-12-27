import { apiGet } from "./api.js";
import { renderDevicesView } from "./devices.js";
import { renderNav } from "./navigation.js";

const navEl = document.getElementById("nav-list");
const viewEl = document.getElementById("view-root");
const pillEl = document.getElementById("health-pill");
const emblemEl = document.getElementById("brand-emblem");

const HEALTH_POLL_INTERVAL_MS = 10000;

let currentTab = "Dashboard";
let healthData = null;
let lastCheckedAt = null;
let isBackendHealthy = false;
let healthPollTimer = null;

function esc(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function formatBytes(bytes) {
  const n = Number(bytes || 0);
  if (n < 1024) return `${n} B`;
  if (n < 1024 ** 2) return `${(n / 1024).toFixed(1)} KB`;
  if (n < 1024 ** 3) return `${(n / 1024 ** 2).toFixed(1)} MB`;
  return `${(n / 1024 ** 3).toFixed(2)} GB`;
}

function formatRunTime(value) {
  if (!value) return "—";
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return String(value);
  const pad = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
}

function setHealthUI(ok, label) {
  if (pillEl) {
    pillEl.textContent = label;
    pillEl.className = ok ? "pill ok" : "pill err";
  }
  if (emblemEl) {
    emblemEl.className = ok ? "brand-emblem ok" : "brand-emblem err";
  }
}

async function checkHealth({ silent = false } = {}) {
  try {
    healthData = await apiGet("/api/health");
    const wasDown = !isBackendHealthy;
    isBackendHealthy = true;
    setHealthUI(true, "Healthy");
    if (!silent && currentTab === "Dashboard" && wasDown) {
      await renderDashboard();
    }
    return { ok: true, error: null };
  } catch (err) {
    isBackendHealthy = false;
    setHealthUI(false, err?.code || "Offline");
    return { ok: false, error: err };
  }
}

function ensureThumbModal() {
  if (!document.getElementById("target-thumb-modal-styles")) {
    const style = document.createElement("style");
    style.id = "target-thumb-modal-styles";
    style.textContent = `
      .target-thumb-btn {
        background: transparent;
        border: 0;
        padding: 0;
        cursor: zoom-in;
        display: inline-flex;
        border-radius: 4px;
        overflow: hidden;
      }
      .target-thumb-btn:hover img {
        opacity: 0.88;
        outline: 1px solid rgba(255, 255, 255, 0.35);
      }
      .thumb-modal {
        position: fixed;
        inset: 0;
        z-index: 1000;
        display: flex;
        align-items: center;
        justify-content: center;
        padding: 1.5rem;
      }
      .thumb-modal[hidden] {
        display: none;
      }
      .thumb-modal-backdrop {
        position: absolute;
        inset: 0;
        background: rgba(0, 0, 0, 0.72);
        backdrop-filter: blur(2px);
      }
      .thumb-modal-content {
        position: relative;
        z-index: 1;
        max-width: min(92vw, 1000px);
        max-height: 90vh;
        background: #1e2229;
        color: #f3f4f6;
        border: 1px solid rgba(255, 255, 255, 0.18);
        border-radius: 10px;
        padding: 0.9rem 1rem 1rem;
        display: flex;
        flex-direction: column;
        gap: 0.65rem;
        box-shadow: 0 20px 50px rgba(0, 0, 0, 0.5);
      }
      .thumb-modal-header {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 1rem;
        font-size: 0.92rem;
        font-weight: 600;
      }
      #thumbModalClose {
        background: transparent;
        border: 1px solid rgba(255, 255, 255, 0.25);
        color: inherit;
        border-radius: 6px;
        width: 28px;
        height: 28px;
        cursor: pointer;
        flex-shrink: 0;
      }
      .thumb-modal-stage {
        display: flex;
        align-items: center;
        justify-content: center;
        overflow: auto;
        background: repeating-conic-gradient(#2c313c 0% 25%, #232730 0% 50%) 50% / 16px 16px;
        border: 1px solid rgba(255, 255, 255, 0.12);
        border-radius: 6px;
        padding: 0.75rem;
      }
      #thumbModalImg {
        max-width: 100%;
        max-height: 68vh;
        object-fit: contain;
        border-radius: 3px;
      }
      #thumbModalMeta {
        font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
        font-size: 0.78rem;
        opacity: 0.9;
        word-break: break-all;
      }
    `;
    document.head.appendChild(style);
  }

  let modal = document.getElementById("thumbModal");
  if (!modal) {
    modal = document.createElement("div");
    modal.id = "thumbModal";
    modal.className = "thumb-modal";
    modal.hidden = true;
    modal.innerHTML = `
      <div class="thumb-modal-backdrop" id="thumbModalBackdrop"></div>
      <div class="thumb-modal-content" role="dialog" aria-modal="true" aria-labelledby="thumbModalTitle">
        <div class="thumb-modal-header">
          <span id="thumbModalTitle"></span>
          <div style="display:flex;align-items:center;gap:0.45rem;">
            <a id="thumbModalOpenLink" class="btn-sm" href="#" target="_blank" rel="noopener noreferrer" style="text-decoration:none;">Open Raw</a>
            <button id="thumbModalClose" type="button" title="Close (Esc)">✕</button>
          </div>
        </div>
        <div class="thumb-modal-stage">
          <img id="thumbModalImg" alt="Full-size target preview" />
        </div>
        <div id="thumbModalMeta"></div>
      </div>
    `;
    document.body.appendChild(modal);

    const closeModal = () => {
      modal.hidden = true;
      const img = document.getElementById("thumbModalImg");
      if (img) img.src = "";
    };

    document.getElementById("thumbModalClose")?.addEventListener("click", closeModal);
    document.getElementById("thumbModalBackdrop")?.addEventListener("click", closeModal);
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && !modal.hidden) {
        closeModal();
      }
    });
  }
  return modal;
}

function openTargetThumbModal({ url, title, meta }) {
  const modal = ensureThumbModal();
  const img = document.getElementById("thumbModalImg");
  const titleEl = document.getElementById("thumbModalTitle");
  const metaEl = document.getElementById("thumbModalMeta");
  const openLink = document.getElementById("thumbModalOpenLink");

  if (titleEl) titleEl.textContent = title || "Target Preview";
  if (img) {
    img.src = url;
    img.alt = title || "Target Preview";
  }
  if (metaEl) metaEl.textContent = meta || "";
  if (openLink) openLink.href = url;
  modal.hidden = false;
}

async function refreshDashboard() {
  const btn = viewEl.querySelector("#dashboard-refresh-btn");
  if (btn) {
    btn.disabled = true;
    btn.textContent = "Refreshing...";
  }
  await checkHealth({ silent: true });
  await renderDashboard();
}

function renderEmbeddedView(title, url) {
  viewEl.innerHTML = `
    <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:0.5rem;">
      <span class="muted" style="font-size:0.85rem;">${esc(title)}</span>
      <a href="${esc(url)}" target="_blank" rel="noopener" class="muted" style="font-size:0.85rem;">Open in new tab ↗</a>
    </div>
    <iframe
      src="${esc(url)}"
      title="${esc(title)}"
      style="border:0;width:100%;height:calc(100vh - 110px);background:transparent;display:block;"
    ></iframe>
  `;
}

async function renderDashboard() {
  if (!healthData) {
    viewEl.innerHTML = `<div class="card"><h2>Dashboard</h2><p class="muted">Loading system status...</p></div>`;
    return;
  }

  const [devicesRes, sessionsRes, groupsRes, runsRes] = await Promise.allSettled([
    apiGet("/api/devices"),
    apiGet("/api/browser/sessions"),
    apiGet("/api/discovery/groups"),
    apiGet("/api/runs"),
  ]);

  const devicesOk = devicesRes.status === "fulfilled";
  const sessionsOk = sessionsRes.status === "fulfilled";
  const groupsOk = groupsRes.status === "fulfilled";
  const runsOk = runsRes.status === "fulfilled";

  const devices = devicesOk ? devicesRes.value || [] : [];
  const sessions = sessionsOk ? sessionsRes.value || [] : [];
  const groups = groupsOk ? groupsRes.value || [] : [];
  const runs = runsOk ? runsRes.value || [] : [];

  lastCheckedAt = new Date();

  const totalTargets = groups.reduce((acc, g) => acc + (g.targets?.length || 0), 0);
  const showQuickStart = devices.length === 0 || groups.length === 0 || runs.length === 0;

  const latestRun = runs.length
    ? [...runs].sort((a, b) => {
        const ta = new Date(a.created_at || a.started_at || a.timestamp || 0).getTime();
        const tb = new Date(b.created_at || b.started_at || b.timestamp || 0).getTime();
        return tb - ta;
      })[0]
    : null;

  const latestStatus = (latestRun?.status || "").toLowerCase();
  const latestStatusClass =
    latestStatus === "passed" || latestStatus === "completed" || latestStatus === "ok"
      ? "ok"
      : latestStatus === "failed" || latestStatus === "error"
      ? "err"
      : "";
  const latestDevice = latestRun?.device_id || latestRun?.device || "—";
  const latestGroup = latestRun?.group_id || latestRun?.group || "—";
  const latestTime = formatRunTime(
    latestRun?.completed_at || latestRun?.created_at || latestRun?.started_at || latestRun?.timestamp
  );

  const quickStartHtml = showQuickStart
    ? `
      <div class="card quickstart-card">
        <h2>Quick Start</h2>
        <p class="muted">Follow these steps to run your first firewall collection job:</p>
        <div class="quickstart-steps">
          <button type="button" class="quickstart-step ${devices.length ? "done" : ""}" data-nav="Devices">
            ${devices.length ? "✓" : "1."} Add a Device
          </button>
          <button type="button" class="quickstart-step ${totalTargets ? "done" : ""}" data-nav="Discovery">
            ${totalTargets ? "✓" : "2."} Open Discovery &amp; Capture
          </button>
          <button type="button" class="quickstart-step ${groups.length ? "done" : ""}" data-nav="Targets">
            ${groups.length ? "✓" : "3."} Review Targets
          </button>
          <button type="button" class="quickstart-step ${runs.length ? "done" : ""}" data-nav="Collection Jobs">
            ${runs.length ? "✓" : "4."} Start an Audit Run
          </button>
        </div>
      </div>
    `
    : "";

  const sources = healthData.sources || {};
  const disk = healthData.disk;
  const folderUsage = healthData.folder_usage || [];
  const playwright = healthData.playwright;

  const playwrightRow = playwright
    ? `
          <tr>
            <td><strong>Playwright / Chromium</strong></td>
            <td>
              <span class="pill ${playwright.ready ? "ok" : "err"}">
                ${playwright.ready ? "Ready" : "Missing"}
              </span>
              <span class="muted" style="margin-left:0.35rem;font-size:0.82rem;"><code>${esc(playwright.detail || "")}</code></span>
            </td>
            <td class="muted">Headless browser engine required for Discovery and Collection Jobs</td>
            <td><code>${esc(sources.playwright || "runtime check")}</code></td>
          </tr>
    `
    : "";

  const ONE_MB = 1024 ** 2;
  const ONE_GB = 1024 ** 3;
  const ARTIFACTS_WARN_BYTES = 500 * ONE_MB;
  const ARTIFACTS_ERR_BYTES = 2 * ONE_GB;
  const DISK_WARN_BYTES = 5 * ONE_GB;
  const DISK_ERR_BYTES = 1 * ONE_GB;

  const folderPurposes = {
    config: "App settings, devices, and target groups",
    "config/profiles": "Saved discovery and collection profiles",
    jobs: "Runtime job definitions and queue state",
    logs: "Application logs for troubleshooting",
    temp: "Temporary scratch space during runs",
    artifacts: "Run outputs, screenshots, and thumbnails",
  };

  const folderRows = folderUsage.length
    ? folderUsage
        .map((f) => {
          const isWritable = f.exists && f.writable;
          const isArtifacts = f.path === "artifacts";
          const purpose = folderPurposes[f.path] || "Application runtime directory";
          let sizeNote = "";
          if (isArtifacts && f.bytes >= ARTIFACTS_ERR_BYTES) {
            sizeNote = ` <span class="pill err">Large</span> <button type="button" class="btn-sm" style="margin-left:0.35rem;padding:0.1rem 0.45rem;font-size:0.75rem;" data-nav="Collection Jobs">Prune Runs</button>`;
          } else if (isArtifacts && f.bytes >= ARTIFACTS_WARN_BYTES) {
            sizeNote = ` <span class="pill">Growing</span> <button type="button" class="btn-sm" style="margin-left:0.35rem;padding:0.1rem 0.45rem;font-size:0.75rem;" data-nav="Collection Jobs">Prune Runs</button>`;
          }
          return `
          <tr>
            <td><code>${esc(f.path)}</code></td>
            <td><span class="pill ${isWritable ? "ok" : "err"}">${
              !f.exists ? "Missing" : f.writable ? "Writable" : "Read-only"
            }</span></td>
            <td class="muted">${esc(purpose)}</td>
            <td>${f.files}</td>
            <td>${formatBytes(f.bytes)}${sizeNote}</td>
          </tr>
        `;
        })
        .join("")
    : `<tr><td colspan="5" class="muted">No folder utilization data reported by /api/health yet.</td></tr>`;

  let diskPill = "";
  if (disk) {
    if (disk.free_bytes < DISK_ERR_BYTES) {
      diskPill = ` <span class="pill err">Low Disk</span>`;
    } else if (disk.free_bytes < DISK_WARN_BYTES) {
      diskPill = ` <span class="pill">Getting Low</span>`;
    } else {
      diskPill = ` <span class="pill ok">Healthy</span>`;
    }
  }

  const diskLine = disk
    ? `<p class="muted" style="margin:0.5rem 0 0;">Host disk: <strong>${formatBytes(disk.free_bytes)}</strong> free of ${formatBytes(disk.total_bytes)}${diskPill}</p>`
    : "";

  const systemHealthHtml = `
    <div class="card card-spaced">
      <h2>System Health</h2>
      <table class="table" style="table-layout:fixed;width:100%;">
        <colgroup>
          <col style="width:18%;" />
          <col style="width:14%;" />
          <col style="width:34%;" />
          <col style="width:34%;" />
        </colgroup>
        <thead>
          <tr><th>Setting</th><th>Value</th><th>Meaning</th><th>Defined In</th></tr>
        </thead>
        <tbody>
          <tr>
            <td><strong>App</strong></td>
            <td>${esc(healthData.app)} v${esc(healthData.version)}</td>
            <td class="muted">Running application name and release version</td>
            <td><code>${esc(sources.app || "config/application.json")}</code></td>
          </tr>
          <tr>
            <td><strong>Environment</strong></td>
            <td>${esc(healthData.environment)}</td>
            <td class="muted">Runtime mode (local, dev, or prod)</td>
            <td><code>${esc(sources.environment || "config/application.json")}</code></td>
          </tr>
          <tr>
            <td><strong>Storage</strong></td>
            <td>${esc(healthData.storage)}</td>
            <td class="muted">Persistence backend for configs and run artifacts</td>
            <td><code>${esc(sources.storage || "backend/services/config_service.py")}</code></td>
          </tr>
          ${playwrightRow}
        </tbody>
      </table>

      <h3 style="margin:1rem 0 0.4rem;font-size:0.95rem;">Folder Utilization</h3>
      <table class="table" style="table-layout:fixed;width:100%;">
        <colgroup>
          <col style="width:18%;" />
          <col style="width:14%;" />
          <col style="width:34%;" />
          <col style="width:10%;" />
          <col style="width:24%;" />
        </colgroup>
        <thead>
          <tr><th>Directory</th><th>Status</th><th>Purpose</th><th>Files</th><th>Size</th></tr>
        </thead>
        <tbody>${folderRows}</tbody>
      </table>
      ${diskLine}
    </div>
  `;

  viewEl.innerHTML = `
    ${quickStartHtml}
    <div class="card">
      <div style="display:flex;align-items:center;justify-content:space-between;gap:0.75rem;flex-wrap:wrap;margin-bottom:0.5rem;">
        <div>
          <h2 style="margin:0;">Workspace Summary</h2>
          <p class="muted" style="margin:0.2rem 0 0;">Click any module row to open it.</p>
        </div>
        <div style="display:flex;align-items:center;gap:0.6rem;">
          <span class="muted" style="font-size:0.82rem;">Last checked: ${esc(lastCheckedAt.toLocaleTimeString([], { hour12: false }))}</span>
          <button type="button" id="dashboard-refresh-btn" class="btn-sm">Refresh</button>
        </div>
      </div>
      <table class="table" style="table-layout:fixed;width:100%;">
        <colgroup>
          <col style="width:18%;" />
          <col style="width:14%;" />
          <col style="width:68%;" />
        </colgroup>
        <thead>
          <tr><th>Module</th><th>Status</th><th>Details</th></tr>
        </thead>
        <tbody>
          <tr class="row-link" data-nav="Devices">
            <td><strong>Devices</strong></td>
            <td>
              ${
                devicesOk
                  ? `<span class="pill ${devices.length ? "ok" : ""}">${devices.length ? "Ready" : "Needs Setup"}</span>`
                  : `<span class="pill err">Unavailable</span>`
              }
            </td>
            <td>${devicesOk ? `${devices.length} configured` : `<span class="feedback err">Failed to load /api/devices</span>`}</td>
          </tr>
          <tr class="row-link" data-nav="Discovery">
            <td><strong>Browser Sessions</strong></td>
            <td>
              ${
                sessionsOk
                  ? `<span class="pill ${sessions.length ? "ok" : ""}">${sessions.length ? "Active" : "Idle"}</span>`
                  : `<span class="pill err">Unavailable</span>`
              }
            </td>
            <td>${sessionsOk ? `${sessions.length} active session(s)` : `<span class="feedback err">Failed to load /api/browser/sessions</span>`}</td>
          </tr>
          <tr class="row-link" data-nav="Targets">
            <td><strong>Targets</strong></td>
            <td>
              ${
                groupsOk
                  ? `<span class="pill ${totalTargets ? "ok" : ""}">${totalTargets ? "Ready" : "Empty"}</span>`
                  : `<span class="pill err">Unavailable</span>`
              }
            </td>
            <td>${groupsOk ? `${groups.length} group(s) · ${totalTargets} saved target(s)` : `<span class="feedback err">Failed to load /api/discovery/groups</span>`}</td>
          </tr>
          <tr class="row-link" data-nav="Collection Jobs">
            <td><strong>Collection Jobs</strong></td>
            <td>
              ${
                runsOk
                  ? `<span class="pill ${latestRun ? latestStatusClass : ""}">${latestRun ? esc(latestRun.status || "Recorded") : "Empty"}</span>`
                  : `<span class="pill err">Unavailable</span>`
              }
            </td>
            <td>
              ${
                runsOk
                  ? `${runs.length} audit run(s) recorded${
                      latestRun
                        ? `<br/><span class="muted" style="font-size:0.82rem;">Latest: <code>${esc(latestDevice)}</code> / <code>${esc(latestGroup)}</code> · ${esc(latestTime)}</span>`
                        : ""
                    }`
                  : `<span class="feedback err">Failed to load /api/runs</span>`
              }
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    ${systemHealthHtml}
  `;

  viewEl.querySelectorAll("[data-nav]").forEach((el) => {
    el.addEventListener("click", () => selectTab(el.dataset.nav));
  });

  const refreshBtn = viewEl.querySelector("#dashboard-refresh-btn");
  if (refreshBtn) {
    refreshBtn.addEventListener("click", refreshDashboard);
  }
}

async function renderTargetsView() {
  ensureThumbModal();
  viewEl.innerHTML = `<div class="card"><h2>Saved Targets</h2><p class="muted">Loading target groups from /api/discovery/groups...</p></div>`;
  try {
    const groups = await apiGet("/api/discovery/groups");
    if (!groups.length) {
      viewEl.innerHTML = `
        <div class="card">
          <h2>Saved Targets</h2>
          <p class="muted">No target groups saved yet. Open the <strong>Discovery</strong> tab to extract elements and save targets.</p>
        </div>
      `;
      return;
    }

    const groupsById = new Map(groups.map((g) => [g.group_id, g]));

    viewEl.innerHTML = groups
      .map((g) => {
        const targets = g.targets || [];
        const rows = targets.length
          ? targets
              .map((t, idx) => {
                const primary = t.primary_locator;
                const fallbacks = t.fallback_locators || [];
                const isFirst = idx === 0;
                const isLast = idx === targets.length - 1;
                const thumbUrl = t.reference_thumbnail
                  ? `/api/discovery/thumbnails/${encodeURIComponent(t.reference_thumbnail)}`
                  : "";
                const locatorMeta = primary
                  ? `Locator (${primary.strategy}): ${primary.value}  |  matches: ${primary.match_count}${primary.unique ? " (unique)" : ""}`
                  : "No candidate locator available";
                const thumb = thumbUrl
                  ? `<button
                       type="button"
                       class="target-thumb-btn"
                       data-thumb-url="${esc(thumbUrl)}"
                       data-thumb-title="${esc(`${t.label} (${t.target_id})`)}"
                       data-thumb-meta="${esc(locatorMeta)}"
                       title="Click to zoom"
                       aria-label="Preview ${esc(t.label)}"
                     >
                       <img src="${esc(thumbUrl)}" alt="${esc(t.label)}" style="width:72px;height:44px;object-fit:cover;border-radius:4px;display:block;" />
                     </button>`
                  : `<span class="muted">—</span>`;
                return `
                  <tr>
                    <td>${thumb}</td>
                    <td style="overflow-wrap:anywhere;"><strong>${esc(t.label)}</strong><br/><span class="muted" style="font-size:0.8rem;"><code>${esc(t.target_id)}</code></span></td>
                    <td style="overflow-wrap:anywhere;"><code style="font-size:0.8rem;">${esc(t.route_url || "—")}</code></td>
                    <td style="overflow-wrap:anywhere;">
                      ${
                        primary
                          ? `<code>${esc(primary.strategy)}: ${esc(primary.value)}</code>
                             <span class="pill ${primary.unique ? "ok" : ""}">${esc(primary.match_count)} match</span>`
                          : `<span class="muted">none</span>`
                      }
                    </td>
                    <td>${fallbacks.length ? fallbacks.length : "0"}</td>
                    <td style="white-space:nowrap;">
                      <button type="button" class="btn-target-move" data-group-id="${esc(g.group_id)}" data-idx="${idx}" data-move="top" title="Move to top" ${isFirst ? "disabled" : ""}>⤒</button>
                      <button type="button" class="btn-target-move" data-group-id="${esc(g.group_id)}" data-idx="${idx}" data-move="up" title="Move up" ${isFirst ? "disabled" : ""}>↑</button>
                      <button type="button" class="btn-target-move" data-group-id="${esc(g.group_id)}" data-idx="${idx}" data-move="down" title="Move down" ${isLast ? "disabled" : ""}>↓</button>
                      <button type="button" class="btn-target-move" data-group-id="${esc(g.group_id)}" data-idx="${idx}" data-move="bottom" title="Move to bottom" ${isLast ? "disabled" : ""}>⤓</button>
                      <button type="button" class="btn-target-delete" data-group-id="${esc(g.group_id)}" data-target-id="${esc(t.target_id)}" data-label="${esc(t.label)}" title="Delete target" style="margin-left:0.35rem;color:#f87171;">✕</button>
                    </td>
                  </tr>
                `;
              })
              .join("")
          : `<tr><td colspan="6" class="muted">No targets in this group yet.</td></tr>`;

        return `
          <div class="card" style="margin-bottom: 1rem;">
            <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:0.75rem;">
              <div>
                <h2 style="margin:0;">${esc(g.name)} <code style="font-size:0.85rem;">(${esc(g.group_id)})</code></h2>
                <p class="muted" style="margin:0.25rem 0 0;">Model: ${esc(g.family || "any")} · Targets: ${targets.length}</p>
              </div>
              <button type="button" class="btn-group-rename" data-group-id="${esc(g.group_id)}" data-group-name="${esc(g.name || g.group_id)}" title="Rename group">Rename</button>
            </div>
            <table class="table" style="table-layout:fixed;width:100%;">
              <colgroup>
                <col style="width:92px;" />
                <col style="width:22%;" />
                <col style="width:24%;" />
                <col />
                <col style="width:84px;" />
                <col style="width:176px;" />
              </colgroup>
              <thead>
                <tr>
                  <th>Preview</th>
                  <th>Target</th>
                  <th>Route URL</th>
                  <th>Primary Locator</th>
                  <th>Fallbacks</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>${rows}</tbody>
            </table>
          </div>
        `;
      })
      .join("");

    viewEl.querySelectorAll(".target-thumb-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        openTargetThumbModal({
          url: btn.dataset.thumbUrl || "",
          title: btn.dataset.thumbTitle || "Target Preview",
          meta: btn.dataset.thumbMeta || "",
        });
      });
    });

    viewEl.querySelectorAll(".btn-target-move").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const groupId = btn.dataset.groupId;
        const idx = parseInt(btn.dataset.idx, 10);
        const move = btn.dataset.move;
        const group = groupsById.get(groupId);
        if (!group || !Array.isArray(group.targets)) return;

        const nextTargets = [...group.targets];
        const [item] = nextTargets.splice(idx, 1);
        if (!item) return;

        if (move === "top") nextTargets.unshift(item);
        else if (move === "bottom") nextTargets.push(item);
        else if (move === "up") nextTargets.splice(Math.max(0, idx - 1), 0, item);
        else if (move === "down") nextTargets.splice(Math.min(nextTargets.length, idx + 1), 0, item);

        btn.disabled = true;
        try {
          const res = await fetch("/api/discovery/groups/targets", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              group_id: group.group_id,
              name: group.name,
              family: group.family ?? null,
              panos_minor: group.panos_minor ?? null,
              targets: nextTargets,
              replace_existing: true,
            }),
          });
          const payload = await res.json();
          if (!res.ok || payload.success === false) {
            throw new Error(payload.error?.message || `HTTP ${res.status}`);
          }
          await renderTargetsView();
        } catch (err) {
          alert(`Reorder failed: ${err.message}`);
          btn.disabled = false;
        }
      });
    });

    viewEl.querySelectorAll(".btn-target-delete").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const groupId = btn.dataset.groupId;
        const targetId = btn.dataset.targetId;
        const label = btn.dataset.label || targetId;
        if (!confirm(`Delete target "${label}" from group "${groupId}"?`)) return;

        btn.disabled = true;
        try {
          const res = await fetch(
            `/api/discovery/groups/${encodeURIComponent(groupId)}/targets/${encodeURIComponent(targetId)}`,
            { method: "DELETE" }
          );
          const payload = await res.json();
          if (!res.ok || payload.success === false) {
            throw new Error(payload.error?.message || `HTTP ${res.status}`);
          }
          await renderTargetsView();
        } catch (err) {
          alert(`Delete failed: ${err.message}`);
          btn.disabled = false;
        }
      });
    });
  } catch (err) {
    viewEl.innerHTML = `<div class="card"><h2>Saved Targets</h2><p class="feedback err">Failed to load: ${esc(err.message)}</p></div>`;
  }
}

function renderView() {
  switch (currentTab) {
    case "Dashboard":
      renderDashboard();
      break;
    case "Devices":
      renderDevicesView(viewEl, selectTab);
      break;
    case "Discovery":
      renderEmbeddedView("Discovery Workspace", "/discovery?v=20");
      break;
    case "Targets":
      renderTargetsView();
      break;
    case "Collection Jobs":
      renderEmbeddedView("Collection Jobs / Audit Runs", "/runs?v=22");
      break;
    default:
      renderDashboard();
  }
}

function selectTab(tab) {
  currentTab = tab;
  renderNav(navEl, currentTab, selectTab);
  renderView();
}

async function boot() {
  selectTab(currentTab);
  const { ok, error } = await checkHealth({ silent: true });
  if (currentTab === "Dashboard") {
    if (ok) {
      await renderDashboard();
    } else {
      viewEl.innerHTML = `<div class="card"><h2>Health Check Failed</h2><p>${esc(error?.message || "Unable to reach backend API.")}</p></div>`;
    }
  }
  clearInterval(healthPollTimer);
  healthPollTimer = setInterval(() => checkHealth(), HEALTH_POLL_INTERVAL_MS);
}

boot();
document.addEventListener("click", async (ev) => {
  const btn = ev.target.closest(".btn-group-rename");
  if (!btn) return;
  const oldId = btn.getAttribute("data-group-id");
  const input = prompt("New group name:", oldId);
  if (input === null) return;
  const next = input.trim();
  if (!next || next === oldId) return;
  try {
    const res = await fetch(`/api/discovery/groups/${encodeURIComponent(oldId)}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        new_group_id: next,
        name: next,
      }),
    });
    const payload = await res.json();
    if (!res.ok || payload?.success === false) {
      throw new Error(payload?.error?.message || payload?.error || `HTTP ${res.status}`);
    }
    const updatedId = payload?.data?.group_id || next;
    const updatedName = payload?.data?.name || next;
    const card = btn.closest(".card");
    if (card) {
      const h2 = card.querySelector("h2");
      if (h2) {
        h2.innerHTML = `${esc(updatedName)} <code style="font-size:0.85rem;">(${esc(updatedId)})</code>`;
      }
      card.querySelectorAll("[data-group-id]").forEach((el) => {
        el.setAttribute("data-group-id", updatedId);
      });
    }
    btn.setAttribute("data-group-id", updatedId);
    btn.setAttribute("data-group-name", updatedName);
  } catch (err) {
    alert(`Rename failed: ${err.message}`);
  }
});
