const STATUS_LABELS = {
  ok: "OK",
  missing: "Missing",
  tampered: "Tampered",
  hash_missing: "Hash Missing",
  skipped: "Skipped",
};

function shortDigest(digest) {
  if (!digest) return "—";
  return digest.length > 16 ? `${digest.slice(0, 12)}…${digest.slice(-4)}` : digest;
}

function createDigestCell(digest) {
  const td = document.createElement("td");
  if (!digest) {
    td.textContent = "—";
    return td;
  }
  const code = document.createElement("code");
  code.textContent = shortDigest(digest);
  code.title = digest;
  td.appendChild(code);
  return td;
}

export function renderVerificationReport(report, root = document) {
  const metaEl = root.querySelector("#verify-run-meta");
  const badgeEl = root.querySelector("#verify-status-badge");
  const alertEl = root.querySelector("#verify-alert");
  const tbody = root.querySelector("#verify-artifacts-tbody");

  alertEl.hidden = true;
  alertEl.textContent = "";

  metaEl.textContent = `Run ${report.run_id} · ${report.artifacts.length} target(s) checked`;

  const counts = report.counts || {};
  root.querySelector("#count-ok").textContent = String(counts.ok ?? 0);
  root.querySelector("#count-missing").textContent = String(counts.missing ?? 0);
  root.querySelector("#count-tampered").textContent = String(counts.tampered ?? 0);
  root.querySelector("#count-hash-missing").textContent = String(counts.hash_missing ?? 0);
  root.querySelector("#count-skipped").textContent = String(counts.skipped ?? 0);

  badgeEl.className = "verify-badge";
  if (report.verified) {
    badgeEl.classList.add("verify-badge--ok");
    badgeEl.textContent = "Verified";
  } else if ((counts.tampered ?? 0) > 0 || (counts.missing ?? 0) > 0) {
    badgeEl.classList.add("verify-badge--fail");
    badgeEl.textContent = "Integrity Failed";
  } else {
    badgeEl.classList.add("verify-badge--warn");
    badgeEl.textContent = "Warnings";
  }

  tbody.replaceChildren();
  if (!report.artifacts || report.artifacts.length === 0) {
    const tr = document.createElement("tr");
    const td = document.createElement("td");
    td.colSpan = 6;
    td.className = "verify-empty";
    td.textContent = "No artifacts recorded in this run manifest.";
    tr.appendChild(td);
    tbody.appendChild(tr);
    return;
  }

  for (const item of report.artifacts) {
    const tr = document.createElement("tr");
    tr.className = `verify-row--${item.status}`;

    const targetTd = document.createElement("td");
    targetTd.textContent = `${item.label} (${item.target_id})`;

    const artifactTd = document.createElement("td");
    if (item.artifact_filename && item.status !== "missing") {
      const link = document.createElement("a");
      link.href = `/api/runs/${encodeURIComponent(report.run_id)}/artifacts/${encodeURIComponent(item.artifact_filename)}`;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      link.textContent = item.artifact_filename;
      artifactTd.appendChild(link);
    } else {
      artifactTd.textContent = item.artifact_filename || "—";
    }

    const statusTd = document.createElement("td");
    const statusBadge = document.createElement("span");
    statusBadge.className = "verify-badge";
    if (item.status === "ok") statusBadge.classList.add("verify-badge--ok");
    else if (item.status === "tampered" || item.status === "missing") statusBadge.classList.add("verify-badge--fail");
    else if (item.status === "hash_missing") statusBadge.classList.add("verify-badge--warn");
    else if (item.status === "skipped") statusBadge.classList.add("verify-badge--skipped");
    else statusBadge.classList.add("verify-badge--idle");
    statusBadge.textContent = STATUS_LABELS[item.status] || item.status;
    statusTd.appendChild(statusBadge);

    const expectedTd = createDigestCell(item.expected_sha256);
    const actualTd = createDigestCell(item.actual_sha256);

    const detailTd = document.createElement("td");
    detailTd.textContent = item.detail || "—";

    tr.append(targetTd, artifactTd, statusTd, expectedTd, actualTd, detailTd);
    tbody.appendChild(tr);
  }
}

export async function verifyRunAndRender(runId, root = document) {
  const cleanId = (runId || "").trim();
  const alertEl = root.querySelector("#verify-alert");
  const badgeEl = root.querySelector("#verify-status-badge");
  const btn = root.querySelector("#verify-run-btn");

  if (!cleanId) {
    alertEl.hidden = false;
    alertEl.textContent = "Enter a valid run ID before verifying.";
    return;
  }

  btn.disabled = true;
  badgeEl.className = "verify-badge verify-badge--idle";
  badgeEl.textContent = "Checking…";

  try {
    const resp = await fetch(`/api/runs/${encodeURIComponent(cleanId)}/verify`);
    const payload = await resp.json();
    if (!resp.ok || !payload.success) {
      const msg = payload?.error?.message || `Verification request failed (${resp.status}).`;
      alertEl.hidden = false;
      alertEl.textContent = msg;
      badgeEl.className = "verify-badge verify-badge--fail";
      badgeEl.textContent = "Error";
      return;
    }
    renderVerificationReport(payload.data, root);
  } catch (err) {
    alertEl.hidden = false;
    alertEl.textContent = `Network error verifying run: ${err instanceof Error ? err.message : String(err)}`;
    badgeEl.className = "verify-badge verify-badge--fail";
    badgeEl.textContent = "Error";
  } finally {
    btn.disabled = false;
  }
}

export function initRunVerificationPanel(root = document) {
  const input = root.querySelector("#verify-run-id-input");
  const btn = root.querySelector("#verify-run-btn");
  if (!input || !btn) return;

  btn.addEventListener("click", () => verifyRunAndRender(input.value, root));
  input.addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      verifyRunAndRender(input.value, root);
    }
  });
}