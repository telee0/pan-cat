import { apiDelete, apiGet, apiPost, apiPut } from "./api.js";

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function formatTimestamp(isoString) {
  if (!isoString) return "—";
  const date = new Date(isoString);
  if (Number.isNaN(date.getTime())) return String(isoString);
  const pad = (n) => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`;
}

export async function renderDevicesView(container, onNavigate = null) {
  container.innerHTML = `
    <div class="card">
      <h2>Device Inventory</h2>
      <p class="muted">
        Register a firewall by picking a <strong>Profile ID</strong> and a saved <strong>Credential Ref</strong> (encrypted at <code>config/credentials/&lt;ref_id&gt;.enc</code>).
      </p>
      <form id="device-form" class="form-grid">
        <label style="display:flex;flex-direction:column;gap:0.25rem;">
          <span class="muted" style="font-size:0.8rem;">Device ID (unique)</span>
          <input name="device_id" placeholder="e.g. PA-5580-121" required />
        </label>
        <label style="display:flex;flex-direction:column;gap:0.25rem;">
          <span class="muted" style="font-size:0.8rem;">Display Name</span>
          <input name="name" placeholder="e.g. PA-5580-121" required />
        </label>
        <label style="display:flex;flex-direction:column;gap:0.25rem;">
          <span class="muted" style="font-size:0.8rem;">IP / FQDN</span>
          <input name="management_address" placeholder="e.g. 192.0.2.10" required />
        </label>
        <label style="display:flex;flex-direction:column;gap:0.25rem;">
          <span class="muted" style="font-size:0.8rem;">Port</span>
          <input name="management_port" type="number" value="443" min="1" max="65535" required />
        </label>
        <label style="display:flex;flex-direction:column;gap:0.25rem;">
          <span class="muted" style="font-size:0.8rem;">Profile ID</span>
          <select name="profile_id" id="profile-select" required>
            <option value="panos-webui">panos-webui</option>
          </select>
        </label>
        <label style="display:flex;flex-direction:column;gap:0.25rem;">
          <span class="muted" style="font-size:0.8rem;">Credential Ref</span>
          <select name="credential_ref" id="cred-ref-select" required>
            <option value="" disabled selected>Select credential...</option>
          </select>
        </label>
        <div style="display:flex;flex-direction:column;gap:0.25rem;">
          <span style="font-size:0.8rem;visibility:hidden;">Action</span>
          <button type="submit" class="btn">Add Device</button>
        </div>
      </form>
      <div id="device-feedback" class="feedback"></div>
    </div>

    <div class="card card-spaced">
      <h3>Credential Manager</h3>
      <p class="muted">
        Create, update, or delete encrypted login files at <code>config/credentials/&lt;ref_id&gt;.enc</code>. Secrets are encrypted immediately and never sent back to the browser.
      </p>
      <form id="cred-form" class="form-grid">
        <label style="display:flex;flex-direction:column;gap:0.25rem;">
          <span class="muted" style="font-size:0.8rem;">Ref ID (basename)</span>
          <input name="ref_id" placeholder="e.g. pa-5580-121" required />
        </label>
        <label style="display:flex;flex-direction:column;gap:0.25rem;">
          <span class="muted" style="font-size:0.8rem;">Username</span>
          <input name="username" placeholder="e.g. admin" autocomplete="off" required />
        </label>
        <label style="display:flex;flex-direction:column;gap:0.25rem;">
          <span class="muted" style="font-size:0.8rem;">Password / Secret</span>
          <input name="secret" type="password" placeholder="Enter password" autocomplete="new-password" required />
        </label>
        <div style="display:flex;flex-direction:column;gap:0.25rem;">
          <span style="font-size:0.8rem;visibility:hidden;">Action</span>
          <button type="submit" class="btn">Save Credential</button>
        </div>
      </form>
      <div id="cred-feedback" class="feedback"></div>
      <div id="cred-list" style="margin-top:0.75rem;"></div>
    </div>

    <div class="card card-spaced">
      <table class="table">
        <thead>
          <tr>
            <th>ID</th><th>Name</th><th>Endpoint</th><th>Profile</th><th>Cred Ref</th><th>Status</th><th>Actions</th>
          </tr>
        </thead>
        <tbody id="device-rows"></tbody>
      </table>
    </div>
  `;

  const form = container.querySelector("#device-form");
  const credForm = container.querySelector("#cred-form");
  const profileSelect = container.querySelector("#profile-select");
  const credRefSelect = container.querySelector("#cred-ref-select");
  const credFeedback = container.querySelector("#cred-feedback");
  const credListEl = container.querySelector("#cred-list");
  const feedback = container.querySelector("#device-feedback");
  const tbody = container.querySelector("#device-rows");

  let savedCredRefs = [];
  let savedCredDetails = [];
  let editingCredDeviceId = null;

  const setMsg = (msg, isErr = false) => {
    feedback.textContent = msg;
    feedback.className = isErr ? "feedback err" : "feedback ok";
  };

  const setCredMsg = (msg, isErr = false) => {
    credFeedback.textContent = msg;
    credFeedback.className = isErr ? "feedback err" : "feedback ok";
  };

  const syncCredOptions = (preferredValue = null) => {
    const current = String(preferredValue ?? credRefSelect.value ?? "").trim();
    const available = [
      ...new Set(savedCredRefs.map((r) => String(r ?? "").trim()).filter(Boolean)),
    ].sort();
    if (!available.length) {
      credRefSelect.innerHTML = `<option value="" disabled selected>No credentials saved</option>`;
      return;
    }
    const hasCurrent = current && available.includes(current);
    credRefSelect.innerHTML = [
      `<option value="" disabled ${hasCurrent ? "" : "selected"}>Select credential...</option>`,
      ...available.map(
        (r) => `<option value="${escapeHtml(r)}" ${r === current ? "selected" : ""}>${escapeHtml(r)}</option>`
      ),
    ].join("");
  };

  const setPostAddMsg = (deviceId) => {
    feedback.className = "feedback ok";
    feedback.innerHTML = `
      <span>Registered <strong>${escapeHtml(deviceId)}</strong>.</span>
      ${
        typeof onNavigate === "function"
          ? `<button type="button" id="open-discovery-btn" class="btn-sm" style="margin-left:0.6rem;">Open Discovery →</button>`
          : ""
      }
    `;
    const openBtn = feedback.querySelector("#open-discovery-btn");
    if (openBtn && typeof onNavigate === "function") {
      openBtn.addEventListener("click", () => onNavigate("Discovery"));
    }
  };

  async function loadProfiles() {
    try {
      const profiles = await apiGet("/api/profiles");
      if (Array.isArray(profiles) && profiles.length) {
        profileSelect.innerHTML = profiles
          .map((p) => `<option value="${escapeHtml(p)}">${escapeHtml(p)}</option>`)
          .join("");
      }
    } catch {
      // Keep default panos-webui option if /api/profiles isn't added yet
    }
  }

  async function loadCredentials(preferredValue = null) {
    try {
      let details = [];
      try {
        const res = await apiGet("/api/credentials/details");
        if (Array.isArray(res)) details = res;
      } catch {
        const refs = await apiGet("/api/credentials");
        details = Array.isArray(refs)
          ? refs.map((r) => ({ ref_id: String(r ?? "").trim(), created_at: null, updated_at: null }))
          : [];
      }

      savedCredDetails = details
        .map((item) => ({
          ref_id: String(item?.ref_id ?? "").trim(),
          created_at: item?.created_at ?? null,
          updated_at: item?.updated_at ?? null,
        }))
        .filter((item) => item.ref_id);

      savedCredRefs = savedCredDetails.map((item) => item.ref_id);
      syncCredOptions(preferredValue);

      if (!savedCredDetails.length) {
        credListEl.innerHTML = `<span class="muted">No saved credential files yet.</span>`;
        return;
      }

      credListEl.innerHTML = `
        <table class="table">
          <thead>
            <tr>
              <th>Saved Credential Ref</th>
              <th>File</th>
              <th>Created</th>
              <th>Last Modified</th>
              <th>Actions</th>
            </tr>
          </thead>
          <tbody>
            ${savedCredDetails
              .map(
                (item) => `
              <tr>
                <td><code>${escapeHtml(item.ref_id)}</code></td>
                <td class="muted"><code>config/credentials/${escapeHtml(item.ref_id)}.enc</code></td>
                <td class="muted" style="white-space:nowrap;" title="${escapeHtml(item.created_at || "")}">${escapeHtml(formatTimestamp(item.created_at))}</td>
                <td class="muted" style="white-space:nowrap;" title="${escapeHtml(item.updated_at || "")}">${escapeHtml(formatTimestamp(item.updated_at))}</td>
                <td class="actions">
                  <button type="button" class="btn-sm danger" data-cred-action="delete" data-ref="${escapeHtml(item.ref_id)}">Delete</button>
                </td>
              </tr>
            `
              )
              .join("")}
          </tbody>
        </table>
      `;
    } catch {
      credListEl.innerHTML = `<span class="muted">Credential list endpoint (/api/credentials) not available yet.</span>`;
    }
  }

  async function refresh() {
    try {
      const devices = await apiGet("/api/devices");
      devices.sort((a, b) =>
        String(a.device_id ?? "").localeCompare(String(b.device_id ?? ""), undefined, {
          numeric: true,
          sensitivity: "base",
        })
      );
      syncCredOptions();

      tbody.innerHTML = devices.length
        ? devices
            .map((d) => {
              const statusPill = d.enabled
                ? `<span class="pill ${d.status === "online" ? "ok" : ""}">${escapeHtml(d.status)}</span>`
                : `<span class="pill">Disabled</span>`;

              const credRef = String(d.credential_ref ?? "").trim();
              const credExists = savedCredRefs.some(
                (r) => String(r ?? "").trim() === credRef
              );
              const credPill = credExists
                ? `<span class="pill ok" style="margin-left:0.35rem;font-size:0.72rem;" title="Found config/credentials/${escapeHtml(credRef)}.enc">Found</span>`
                : `<span class="pill err" style="margin-left:0.35rem;font-size:0.72rem;" title="Missing config/credentials/${escapeHtml(credRef)}.enc — click Edit to reassign">Missing</span>`;

              let credCell;
              if (editingCredDeviceId === d.device_id) {
                const available = [
                  ...new Set(savedCredRefs.map((r) => String(r ?? "").trim()).filter(Boolean)),
                ].sort();
                const hasCurrent = available.includes(credRef);
                credCell = `
                  <span style="display:inline-flex;align-items:center;gap:0.3rem;">
                    <select data-cred-select-for="${escapeHtml(d.device_id)}" style="font-size:0.85rem;padding:0.2rem 0.4rem;">
                      ${
                        !available.length
                          ? `<option value="" disabled selected>No credentials saved</option>`
                          : [
                              !hasCurrent
                                ? `<option value="" disabled selected>Select new credential...</option>`
                                : "",
                              ...available.map(
                                (r) =>
                                  `<option value="${escapeHtml(r)}" ${r === credRef ? "selected" : ""}>${escapeHtml(r)}</option>`
                              ),
                            ].join("")
                      }
                    </select>
                    <button type="button" class="btn-sm" data-action="save-cred" data-id="${escapeHtml(d.device_id)}" ${!available.length ? "disabled" : ""}>Save</button>
                    <button type="button" class="btn-sm" data-action="cancel-cred">Cancel</button>
                  </span>
                `;
              } else {
                credCell = `
                  <code>${escapeHtml(credRef)}</code>${credPill}
                  <button type="button" class="btn-sm" data-action="edit-cred" data-id="${escapeHtml(d.device_id)}" style="margin-left:0.4rem;font-size:0.72rem;padding:0.15rem 0.4rem;">Edit</button>
                `;
              }

              return `
            <tr>
              <td><code>${escapeHtml(d.device_id)}</code></td>
              <td>${escapeHtml(d.name)}</td>
              <td>${escapeHtml(d.management_address)}:${escapeHtml(d.management_port)}</td>
              <td>${escapeHtml(d.profile_id)}</td>
              <td style="white-space:nowrap;">${credCell}</td>
              <td>${statusPill}</td>
              <td class="actions">
                <button type="button" class="btn-sm" data-action="test" data-id="${escapeHtml(d.device_id)}">Test</button>
                <button type="button" class="btn-sm" data-action="toggle" data-id="${escapeHtml(d.device_id)}" data-enabled="${d.enabled}">
                  ${d.enabled ? "Disable" : "Enable"}
                </button>
                <button type="button" class="btn-sm danger" data-action="delete" data-id="${escapeHtml(d.device_id)}">Delete</button>
              </td>
            </tr>
          `;
            })
            .join("")
        : `<tr><td colspan="7" class="muted">No devices registered yet. Add one above to get started.</td></tr>`;
    } catch (err) {
      setMsg(err.message, true);
    }
  }

  credForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const submitBtn = credForm.querySelector('button[type="submit"]');
    const data = Object.fromEntries(new FormData(credForm).entries());
    if (submitBtn) {
      submitBtn.disabled = true;
      submitBtn.textContent = "Saving...";
    }
    try {
      const saved = await apiPost("/api/credentials", data);
      const savedId = String(saved?.ref_id || data.ref_id || "").trim();
      if (savedId && !savedCredRefs.includes(savedId)) {
        savedCredRefs.push(savedId);
      }
      credForm.reset();
      setCredMsg(`Saved encrypted credential "${savedId}" (config/credentials/${savedId}.enc).`);
      await loadCredentials(savedId);
      await refresh();
    } catch (err) {
      setCredMsg(err.message, true);
    } finally {
      if (submitBtn) {
        submitBtn.disabled = false;
        submitBtn.textContent = "Save Credential";
      }
    }
  });

  credListEl.addEventListener("click", async (e) => {
    const btn = e.target.closest("button[data-cred-action='delete']");
    if (!btn) return;
    const { ref } = btn.dataset;
    if (!window.confirm(`Delete encrypted credential "${ref}" (config/credentials/${ref}.enc)?`)) {
      return;
    }
    btn.disabled = true;
    btn.textContent = "Deleting...";
    try {
      await apiDelete(`/api/credentials/${encodeURIComponent(ref)}`);
      savedCredRefs = savedCredRefs.filter((r) => r !== String(ref ?? "").trim());
      setCredMsg(`Deleted credential "${ref}".`);
      await loadCredentials();
      await refresh();
    } catch (err) {
      setCredMsg(err.message, true);
      btn.disabled = false;
      btn.textContent = "Delete";
    }
  });

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const submitBtn = form.querySelector('button[type="submit"]');
    const data = Object.fromEntries(new FormData(form).entries());
    data.management_port = Number(data.management_port);
    if (submitBtn) {
      submitBtn.disabled = true;
      submitBtn.textContent = "Adding...";
    }
    try {
      await apiPost("/api/devices", data);
      form.reset();
      form.management_port.value = "443";
      syncCredOptions("");
      setPostAddMsg(data.device_id);
      await refresh();
    } catch (err) {
      setMsg(err.message, true);
    } finally {
      if (submitBtn) {
        submitBtn.disabled = false;
        submitBtn.textContent = "Add Device";
      }
    }
  });

  tbody.addEventListener("click", async (e) => {
    const btn = e.target.closest("button[data-action]");
    if (!btn) return;
    const { action, id, enabled } = btn.dataset;
    try {
      if (action === "edit-cred") {
        editingCredDeviceId = id;
        await refresh();
        return;
      } else if (action === "cancel-cred") {
        editingCredDeviceId = null;
        await refresh();
        return;
      } else if (action === "save-cred") {
        const select = tbody.querySelector(`select[data-cred-select-for="${CSS.escape(id)}"]`);
        const newRef = select ? select.value : "";
        if (!newRef) {
          setMsg("Please select a saved credential before saving.", true);
          return;
        }
        btn.disabled = true;
        btn.textContent = "Saving...";
        await apiPut(`/api/devices/${encodeURIComponent(id)}`, { credential_ref: newRef });
        editingCredDeviceId = null;
        setMsg(`Updated credential for ${id} to "${newRef}".`);
      } else if (action === "test") {
        btn.disabled = true;
        btn.textContent = "Testing...";
        try {
          const res = await apiPost(`/api/devices/${encodeURIComponent(id)}/test`, {});
          setMsg(`${id}: ${res.message} (${res.latency_ms ?? "-"} ms)`, !res.reachable);
        } finally {
          btn.disabled = false;
          btn.textContent = "Test";
        }
      } else if (action === "toggle") {
        await apiPut(`/api/devices/${encodeURIComponent(id)}`, { enabled: enabled !== "true" });
        setMsg(`Updated ${id}.`);
      } else if (action === "delete") {
        if (!window.confirm(`Delete device "${id}"? This cannot be undone.`)) {
          return;
        }
        await apiDelete(`/api/devices/${encodeURIComponent(id)}`);
        setMsg(`Removed ${id}.`);
      }
      await refresh();
    } catch (err) {
      setMsg(err.message, true);
    }
  });

  await Promise.all([loadProfiles(), loadCredentials()]);
  await refresh();
}