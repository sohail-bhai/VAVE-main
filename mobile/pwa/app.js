/* VAVE mobile remote control client. */

const STORAGE = { host: "vave_host", token: "vave_token", name: "vave_name" };
const QUEUE_KEY = "vave_queue";
const $ = (id) => document.getElementById(id);

const store = {
  get host() { return localStorage.getItem(STORAGE.host) || ""; },
  get token() { return localStorage.getItem(STORAGE.token) || ""; },
  get name() { return localStorage.getItem(STORAGE.name) || "Phone"; },
  save(host, token, name) {
    localStorage.setItem(STORAGE.host, host.replace(/\/+$/, ""));
    localStorage.setItem(STORAGE.token, token);
    localStorage.setItem(STORAGE.name, name || "Phone");
  },
  clear() {
    localStorage.removeItem(STORAGE.token);
    localStorage.removeItem(STORAGE.name);
  }
};

const esc = (s) => String(s == null ? "" : s)
  .replace(/&/g, "&amp;").replace(/</g, "&lt;")
  .replace(/>/g, "&gt;").replace(/"/g, "&quot;");

function timeAgo(ts) {
  if (!ts) return "";
  const sec = Math.max(0, Math.floor(Date.now() / 1000 - ts));
  if (sec < 60) return "just now";
  if (sec < 3600) return Math.floor(sec / 60) + "m ago";
  if (sec < 86400) return Math.floor(sec / 3600) + "h ago";
  return Math.floor(sec / 86400) + "d ago";
}

function formatBytes(n) {
  const num = Number(n || 0);
  if (num < 1024) return num + " B";
  if (num < 1024 * 1024) return (num / 1024).toFixed(1) + " KB";
  return (num / (1024 * 1024)).toFixed(1) + " MB";
}

function setConn(on, text) {
  $("conn").classList.toggle("on", !!on);
  $("conn-text").textContent = text || (on ? "Connected" : "Offline");
}

function setBadge(id, count) {
  const el = $(id);
  if (count > 0) { el.textContent = count > 99 ? "99+" : count; el.hidden = false; }
  else { el.hidden = true; }
}

function showError(where, message) {
  const el = $(where);
  el.textContent = message;
  el.hidden = false;
}

function setSync(text) { $("sync-line").textContent = text; }
function markSynced() { setSync("Updated " + new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })); }

/* ---------------- offline queue ---------------- */

function loadQueue() {
  try {
    const raw = localStorage.getItem(QUEUE_KEY);
    return raw ? JSON.parse(raw) : [];
  } catch (e) { return []; }
}

function saveQueue(items) {
  try { localStorage.setItem(QUEUE_KEY, JSON.stringify(items)); } catch (e) {}
  renderQueue();
}

function renderQueue() {
  const items = loadQueue();
  const wrap = $("offline-queue");
  if (!items.length) { wrap.hidden = true; wrap.innerHTML = ""; return; }
  wrap.hidden = false;
  setSync(items.length + " queued");
  wrap.innerHTML = `<div class="hint" style="margin-bottom:6px">Drafts saved while offline</div>` +
    items.map((item) => `<div class="card"><div class="task-head">
      <span class="task-goal">${esc(item.goal)}</span>
      <button type="button" class="sm" data-review="${esc(item.id)}">Load</button></div></div>`).join("");
}

/* ---------------- API transport ---------------- */

async function api(path, options = {}) {
  const headers = { "Authorization": "Bearer " + store.token, ...(options.headers || {}) };
  if (!(options.body instanceof FormData) && !headers["Content-Type"]) {
    headers["Content-Type"] = "application/json";
  }
  const res = await fetch(store.host + path, { ...options, headers });
  if (res.status === 401 || res.status === 403) {
    logout();
    throw new Error("Session ended. Please sign in again.");
  }
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new Error(body.detail || ("Request failed (" + res.status + ")"));
  }
  return res.json();
}

async function apiBlob(path) {
  const res = await fetch(store.host + path, {
    headers: { "Authorization": "Bearer " + store.token }
  });
  if (res.status === 401 || res.status === 403) {
    logout();
    throw new Error("Session ended. Please sign in again.");
  }
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new Error(body.detail || ("Request failed (" + res.status + ")"));
  }
  return { blob: await res.blob(), contentType: res.headers.get("content-type") || "" };
}

/* ---------------- auth / login ---------------- */

function selectLoginTab(which) {
  const isPair = which === "pair";
  $("tab-pair").classList.toggle("active", isPair);
  $("tab-token").classList.toggle("active", !isPair);
  $("pane-pair").hidden = !isPair;
  $("pane-token").hidden = isPair;
}

function defaultHost() {
  return window.location && /^https?:$/i.test(window.location.protocol)
    ? window.location.origin
    : "";
}

function normalizeHost(raw) {
  const cleaned = String(raw || "").trim().replace(/\/+$/, "");
  if (!cleaned) return defaultHost();
  return /^https?:\/\//i.test(cleaned) ? cleaned : "http://" + cleaned;
}

function readPairingHash() {
  const hash = window.location.hash || "";
  const match = hash.match(/(?:^|[#&])pair=([A-Za-z0-9-]+)/);
  if (!match) return "";
  if (window.history && window.history.replaceState) {
    window.history.replaceState(null, "", window.location.pathname + window.location.search);
  }
  return match[1];
}

let pollTimer = null;
let screenObjectUrl = "";

function revokeScreenUrl() {
  if (screenObjectUrl) {
    URL.revokeObjectURL(screenObjectUrl);
    screenObjectUrl = "";
  }
}

function showLogin() {
  stopStream();
  revokeScreenUrl();
  if (pollTimer) { clearInterval(pollTimer); pollTimer = null; }
  $("view-login").hidden = false;
  $("view-app").hidden = true;
  $("login-host").value = store.host || defaultHost();
  $("login-name").value = localStorage.getItem(STORAGE.name) || "My phone";
  const pairCode = readPairingHash();
  if (pairCode) $("login-code").value = pairCode;
  selectLoginTab("pair");
}

function showApp() {
  $("view-login").hidden = true;
  $("view-app").hidden = false;
  $("device-line").textContent = "Signed in as " + store.name;
  renderQueue();
  refreshAll();
  updatePushStatus();
}

function logout() {
  store.clear();
  showLogin();
}

async function boot() {
  if (!store.host || !store.token) { showLogin(); return; }
  try {
    await api("/api/status");
    setConn(true);
    showApp();
  } catch (e) {
    if (!store.token) return;
    setConn(false, "Offline");
    showApp();
  }
}

/* ---------------- Run / Tasks ---------------- */

let openTaskId = null;
let reviewed = null;
let draftId = null;

function stepMark(status) {
  return { completed: "✓", failed: "!", running: "▸", cancelled: "–" }[status] || "○";
}

function renderTask(t) {
  const open = t.id === openTaskId;
  const active = ["pending", "queued", "running", "waiting", "waiting_approval"].includes(String(t.status).toLowerCase());
  const steps = (t.steps || []).map((s) => `<div class="step ${esc(s.status)}">
    <span class="step-mark">${stepMark(s.status)}</span>
    <div>
      <div>${esc(s.label)}</div>
      ${s.detail ? `<div class="step-detail">${esc(s.detail)}</div>` : ""}
    </div>
  </div>`).join("");
  const foot = `<div class="task-foot">
    <span>${esc(timeAgo(t.created_at))}${t.steps && t.steps.length ? " · " + t.steps.length + " step" + (t.steps.length > 1 ? "s" : "") : ""}</span>
    <span class="row-gap">
      ${active ? `<button type="button" class="ghost sm" data-cancel="${esc(t.id)}">Cancel</button>` : ""}
    </span>
  </div>`;

  return `<div class="card" data-task="${esc(t.id)}">
    <div class="task-head">
      <div class="task-goal">${esc(t.goal)}</div>
      <span class="status ${esc(t.status)}">${esc(String(t.status).replace(/_/g, " "))}</span>
    </div>
    ${t.summary ? `<div class="task-summary">${esc(t.summary)}</div>` : ""}
    ${open && steps ? `<div class="steps">${steps}</div>` : ""}
    ${foot}
  </div>`;
}

async function refreshTasks() {
  const tasks = await api("/api/tasks?limit=25");
  const list = $("task-list");
  list.innerHTML = tasks.length
    ? tasks.map(renderTask).join("")
    : `<div class="empty">No tasks yet. Type what you want VAVE to handle above.</div>`;
  list.querySelectorAll(".card").forEach((el) => {
    el.addEventListener("click", (ev) => {
      if (ev.target.closest("button")) return;
      const id = el.dataset.task;
      openTaskId = openTaskId === id ? null : id;
      refreshTasks().catch(() => {});
    });
  });
  const interrupted = tasks.some((t) => ["paused", "waiting"].includes(String(t.status).toLowerCase()));
  $("btn-resume-tasks").hidden = !interrupted;
  markSynced();
}

function clearPreview() {
  reviewed = null;
  $("goal-preview").hidden = true;
  $("goal-steps").innerHTML = "";
}

function showPreview(goal, steps, pendingDraft) {
  reviewed = { goal, steps, draftId: pendingDraft };
  $("goal-steps").innerHTML = steps.map((s) => `<li>${esc(s.label || s)}</li>`).join("");
  $("goal-preview").hidden = false;
}

async function submitDirectRun(event) {
  event.preventDefault();
  const input = $("goal-input");
  const goal = input.value.trim();
  if (!goal) return;
  const runBtn = $("run-now");
  const previewBtn = $("preview-goal");
  runBtn.disabled = true;
  previewBtn.disabled = true;
  $("goal-message").textContent = "Starting task on PC...";
  try {
    const task = await api("/api/tasks", {
      method: "POST",
      body: JSON.stringify({ goal, autoplan: true, run: true })
    });
    openTaskId = task.id;
    input.value = "";
    clearPreview();
    if (draftId) {
      saveQueue(loadQueue().filter((item) => item.id !== draftId));
      draftId = null;
    }
    $("goal-message").textContent = "Task started.";
    await refreshTasks();
    refreshApprovalsQuiet().catch(() => {});
  } catch (e) {
    if (e instanceof TypeError) {
      const queue = loadQueue();
      queue.push({ id: String(Date.now()), goal });
      saveQueue(queue);
      input.value = "";
      $("goal-message").textContent = "Offline — saved draft until PC reconnects.";
    } else {
      $("goal-message").textContent = e.message;
    }
  } finally {
    runBtn.disabled = false;
    previewBtn.disabled = false;
  }
}

async function previewGoal() {
  const input = $("goal-input");
  const goal = input.value.trim();
  if (!goal) return;
  const previewBtn = $("preview-goal");
  const runBtn = $("run-now");
  previewBtn.disabled = true;
  runBtn.disabled = true;
  $("goal-message").textContent = "Planning steps...";
  try {
    const plan = await api("/api/tasks/plan", {
      method: "POST",
      body: JSON.stringify({ goal })
    });
    $("goal-message").textContent = "";
    showPreview(plan.goal || goal, plan.steps || [], draftId);
  } catch (e) {
    $("goal-message").textContent = e instanceof TypeError
      ? "Offline — connect before planning steps."
      : e.message;
  } finally {
    previewBtn.disabled = false;
    runBtn.disabled = false;
  }
}

async function runPreview() {
  if (!reviewed) return;
  const button = $("run-plan");
  button.disabled = true;
  $("edit-plan").disabled = true;
  $("goal-input").disabled = true;
  $("preview-goal").disabled = true;
  $("run-now").disabled = true;
  try {
    const task = await api("/api/tasks", {
      method: "POST",
      body: JSON.stringify({ goal: reviewed.goal, plan: reviewed.steps, run: true })
    });
    openTaskId = task.id;
    if (reviewed.draftId) saveQueue(loadQueue().filter((item) => item.id !== reviewed.draftId));
    draftId = null;
    $("goal-input").value = "";
    clearPreview();
    $("goal-message").textContent = "Task started.";
    await refreshTasks();
    refreshApprovalsQuiet().catch(() => {});
  } catch (e) {
    clearPreview();
    $("goal-message").textContent = "Could not start the task: " + e.message;
  } finally {
    button.disabled = false;
    $("edit-plan").disabled = false;
    $("goal-input").disabled = false;
    $("preview-goal").disabled = false;
    $("run-now").disabled = false;
  }
}

/* ---------------- Shortcuts & Frequent Prompts ---------------- */

async function refreshCommands() {
  try {
    const [freqData, scData] = await Promise.all([
      api("/api/commands/frequent?limit=6").catch(() => ({ commands: [] })),
      api("/api/commands/shortcuts").catch(() => ({ shortcuts: [] })),
    ]);
    const shortcuts = scData.shortcuts || [];
    const frequent = freqData.commands || [];

    $("shortcut-chips").innerHTML = shortcuts.map((s) =>
      `<button type="button" class="chip active" data-fill="${esc(s.expansion)}" title="${esc(s.expansion)}">/${esc(s.trigger)}</button>`
    ).join("");

    $("frequent-chips").innerHTML = frequent.map((c) => {
      const cmd = typeof c === "string" ? c : (c.pattern || c.command || c.goal || "");
      return cmd ? `<button type="button" class="chip" data-fill="${esc(cmd)}">${esc(cmd)}</button>` : "";
    }).join("");

    $("shortcut-manage-list").innerHTML = shortcuts.length
      ? shortcuts.map((s) => `<div class="manage-item">
          <div><strong>/${esc(s.trigger)}</strong> — <span class="hint">${esc(s.expansion)}</span></div>
          <button type="button" class="ghost sm" data-del-shortcut="${esc(s.trigger)}">Delete</button>
        </div>`).join("")
      : `<div class="hint">No personal shortcuts saved yet.</div>`;
  } catch (e) {}
}

/* ---------------- PC Remote / Overview / Safety / Workspace / Home / Devices ---------------- */

function renderPcOverview(data) {
  const mem = data.memory ? `${data.memory.used_gb} / ${data.memory.total_gb} GB (${data.memory.percent}%)` : "—";
  const bat = data.battery ? `${data.battery.percent}%${data.battery.plugged ? " · charging" : ""}` : "AC / unknown";
  const disk = data.disk ? `${data.disk.free_gb} GB free (${data.disk.drive})` : "—";
  const ollama = data.ollama || {};
  const loaded = (ollama.loaded_models || []).join(", ");
  const modelText = ollama.online
    ? (loaded ? `Warm: ${loaded}` : `${(ollama.models || []).length} models ready`)
    : "Offline";
  const ts = data.tailscale || {};
  const tsText = ts.connected
    ? `${ts.ip}${ts.dns_name ? " (" + ts.dns_name + ")" : ""}`
    : (ts.installed ? "Installed (sign in on PC)" : "Not installed");
  const focus = data.focus || {};
  const focusRem = focus.active ? Math.max(1, Math.ceil((focus.remaining_seconds || 0) / 60)) + "m left" : "Off";

  $("top-stop-pill").hidden = !data.stopped;
  $("btn-estop").hidden = !!data.stopped;
  $("btn-resume").hidden = !data.stopped;
  $("btn-focus").classList.toggle("active", !!focus.active);
  $("focus-sub").textContent = focus.active ? `Active · ${focusRem}` : "25 min DND";

  if (focus.active) {
    $("top-host-pill").textContent = `Focus ${focusRem}`;
    $("top-host-pill").hidden = false;
  } else {
    $("top-host-pill").hidden = true;
  }

  const tsPort = (window.location && window.location.port) ? ":" + window.location.port : ":8765";
  const remoteUrl = ts.ip ? `${window.location.protocol || "http:"}//${ts.ip}${tsPort}/m` : "";
  const addressesHtml = (data.addresses || []).slice(0, 4).map((addr) => {
    const url = `${window.location.protocol || "http:"}//${addr}${tsPort}/m`;
    return `<div class="addr-row"><span class="mono">${esc(url)}</span>
      <button type="button" class="ghost sm" data-copy="${esc(url)}">Copy</button></div>`;
  }).join("");

  $("pc-overview").innerHTML = `
    <div class="kv-grid">
      <div class="kv-item"><div class="kv-k">Host</div><div class="kv-v">${esc(data.hostname || "PC")}</div></div>
      <div class="kv-item"><div class="kv-k">CPU</div><div class="kv-v">${data.cpu_percent != null ? esc(data.cpu_percent + "%") : "—"}</div></div>
      <div class="kv-item"><div class="kv-k">RAM</div><div class="kv-v">${esc(mem)}</div></div>
      <div class="kv-item"><div class="kv-k">Battery</div><div class="kv-v">${esc(bat)}</div></div>
      <div class="kv-item"><div class="kv-k">Disk</div><div class="kv-v">${esc(disk)}</div></div>
      <div class="kv-item"><div class="kv-k">Ollama</div><div class="kv-v">${esc(modelText)}</div></div>
      <div class="kv-item"><div class="kv-k">Focus</div><div class="kv-v">${esc(focus.active ? "Focus active (" + focusRem + ")" : "Off")}</div></div>
      <div class="kv-item"><div class="kv-k">Telegram</div><div class="kv-v">${data.telegram && data.telegram.configured ? "Active" : "Off"}</div></div>
    </div>
    <div class="divider"></div>
    <div class="kv-item">
      <div class="kv-k">Tailscale Anywhere Address</div>
      <div class="kv-v mono">${esc(tsText)}</div>
    </div>
    ${remoteUrl ? `<div class="addr-row" style="margin-top:6px"><span class="mono">${esc(remoteUrl)}</span><button id="copy-tailscale-url" type="button" class="ghost sm" data-copy="${esc(remoteUrl)}">Copy URL</button></div>` : ""}
    ${addressesHtml ? `<div class="divider"></div><div class="kv-k" style="margin-bottom:4px">All phone URLs</div>${addressesHtml}` : ""}
  `;
}

let lastOverview = null;

async function refreshPc() {
  const overview = await api("/api/system/overview");
  lastOverview = overview;
  renderPcOverview(overview);
  markSynced();
  return overview;
}

async function captureRemoteScreen() {
  const btn = $("btn-screen");
  const errEl = $("screen-error");
  errEl.hidden = true;
  btn.disabled = true;
  btn.textContent = "Capturing...";
  try {
    const { blob } = await apiBlob("/api/system/screenshot");
    revokeScreenUrl();
    screenObjectUrl = URL.createObjectURL(blob);
    const img = $("screen-img");
    img.src = screenObjectUrl;
    img.hidden = false;
    $("screen-frame").hidden = false;
    $("screen-meta").textContent = "Captured at " + new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
  } catch (e) {
    showError("screen-error", e.message);
  } finally {
    btn.disabled = false;
    btn.textContent = "Refresh screen";
  }
}

async function toggleFocus() {
  $("btn-focus").disabled = true;
  try {
    await api("/api/system/focus", { method: "POST", body: JSON.stringify({ minutes: 25 }) });
    await refreshPc();
  } catch (e) {
    showError("screen-error", e.message);
  } finally {
    $("btn-focus").disabled = false;
  }
}

async function triggerEmergencyStop() {
  $("btn-estop").disabled = true;
  try {
    await api("/api/emergency-stop", { method: "POST" });
    await refreshPc();
  } finally {
    $("btn-estop").disabled = false;
  }
}

async function triggerResume() {
  $("btn-resume").disabled = true;
  try {
    await api("/api/resume", { method: "POST" });
    await refreshPc();
  } finally {
    $("btn-resume").disabled = false;
  }
}

async function refreshWorkspace() {
  const box = $("workspace-box");
  try {
    const status = await api("/api/google/status");
    if (!status.connected) {
      box.innerHTML = `<div class="hint">Google Workspace is not signed in on this PC. Say "connect Google" on the desktop to enable Gmail, Calendar, and Drive views.</div>`;
      return;
    }
    const [gmail, cal, drive] = await Promise.all([
      api("/api/google/gmail?limit=5").catch(() => ({})),
      api("/api/google/calendar?limit=5").catch(() => ({})),
      api("/api/google/drive?limit=5").catch(() => ({})),
    ]);
    const msgs = gmail.messages || gmail.items || [];
    const events = cal.events || cal.items || [];
    const files = drive.files || drive.items || [];
    box.innerHTML = `
      <div><strong>Unread Gmail (${msgs.length})</strong></div>
      ${msgs.length ? msgs.map((m) => `<div class="list-item">${esc(m.subject || m.snippet || "Email")} <span class="hint">· ${esc(m.from || "")}</span></div>`).join("") : `<div class="hint">Inbox clear.</div>`}
      <div class="divider"></div>
      <div><strong>Upcoming Calendar (${events.length})</strong></div>
      ${events.length ? events.map((ev) => `<div class="list-item">${esc(ev.summary || ev.title || "Event")} <span class="hint">· ${esc(ev.start || "")}</span></div>`).join("") : `<div class="hint">No upcoming events.</div>`}
      <div class="divider"></div>
      <div><strong>Recent Drive (${files.length})</strong></div>
      ${files.length ? files.map((f) => `<div class="list-item">${esc(f.name || "File")}</div>`).join("") : `<div class="hint">No recent Drive items.</div>`}
    `;
  } catch (e) {
    box.innerHTML = `<div class="hint">${esc(e.message)}</div>`;
  }
}

async function refreshHome() {
  const box = $("home-box");
  if (lastOverview && lastOverview.integrations && !lastOverview.integrations.home_assistant) {
    box.innerHTML = `<div class="hint">Smart home is not configured on this PC (set <code>home_assistant_url</code> to enable).</div>`;
    return;
  }
  try {
    const res = await api("/api/home/devices");
    const devices = res.devices || [];
    if (!devices.length) {
      box.innerHTML = `<div class="hint">No smart home devices found.</div>`;
      return;
    }
    box.innerHTML = devices.map((d) => `<div class="list-item row-between">
      <div><strong>${esc(d.friendly_name)}</strong> <span class="hint">(${esc(d.state)})</span></div>
      <div class="row-gap">
        <button type="button" class="ghost sm" data-home-entity="${esc(d.entity_id)}" data-home-action="${d.state === "on" ? "turn_off" : "turn_on"}">${d.state === "on" ? "Turn off" : "Turn on"}</button>
      </div>
    </div>`).join("");
  } catch (e) {
    box.innerHTML = `<div class="hint">${esc(e.message)}</div>`;
  }
}

async function refreshSecurityAndAgents() {
  try {
    const [devices, agents] = await Promise.all([
      api("/api/devices").catch(() => []),
      api("/api/agents").catch(() => []),
    ]);
    const devArr = Array.isArray(devices) ? devices : [];
    $("devices-box").innerHTML = devArr.length
      ? devArr.map((d) => `<div class="list-item row-between">
          <div>
            <strong>${esc(d.name)}</strong> <span class="badge-soft">${esc(d.kind)}</span>
            <div class="hint">${d.revoked ? "Revoked" : "Active · seen " + esc(timeAgo(d.last_seen))}</div>
          </div>
          ${!d.revoked && d.kind !== "computer" ? `<button type="button" class="ghost sm" data-unpair="${esc(d.id)}">Revoke</button>` : ""}
        </div>`).join("")
      : `<div class="hint">No paired devices.</div>`;

    const agArr = Array.isArray(agents) ? agents : [];
    $("agents-box").innerHTML = agArr.length
      ? agArr.map((a) => `<div class="list-item row-between">
          <div><strong>${esc(a.name)}</strong> <span class="badge-soft">${esc(a.framework)}</span></div>
          <span class="status ${esc(a.status)}">${esc(a.status)}</span>
        </div>`).join("")
      : `<div class="hint">No external helpers registered.</div>`;
  } catch (e) {}
}

/* ---------------- Files ---------------- */

let currentFolder = "";
let previewBlobUrl = "";

async function refreshFiles(path = currentFolder) {
  const feedback = $("files-feedback");
  feedback.hidden = true;
  let targetPath = path || "";
  try {
    const sharesRaw = await api("/api/files/shares").catch(() => []);
    const shares = Array.isArray(sharesRaw) ? sharesRaw : [];
    if (!targetPath && shares.length === 1) {
      targetPath = shares[0].name || shares[0].path || "";
    }
    currentFolder = targetPath;
    const listing = await api("/api/files?path=" + encodeURIComponent(currentFolder));

    $("share-chips").innerHTML = shares.map((s) =>
      `<button type="button" class="chip ${currentFolder === s.name || currentFolder.startsWith(s.name + "/") ? "active" : ""}" data-open-dir="${esc(s.name)}">${esc(s.name)}</button>`
    ).join("");

    const parts = currentFolder ? currentFolder.split("/").filter(Boolean) : [];
    let acc = "";
    const crumbs = [`<button type="button" class="ghost crumb" data-open-dir="">Shares</button>`];
    for (const part of parts) {
      acc = acc ? acc + "/" + part : part;
      crumbs.push(`<span>/</span><button type="button" class="ghost crumb" data-open-dir="${esc(acc)}">${esc(part)}</button>`);
    }
    $("file-breadcrumbs").innerHTML = crumbs.join("");
    renderFileEntries(listing.entries || []);
    markSynced();
  } catch (e) {
    $("file-list").innerHTML = `<div class="empty">${esc(e.message)}</div>`;
  }
}

function renderFileEntries(entries) {
  if (!entries.length) {
    $("file-list").innerHTML = `<div class="empty">This folder is empty.</div>`;
    return;
  }
  $("file-list").innerHTML = entries.map((item) => `<div class="file-row">
    <div class="file-meta">
      <div class="file-name">${esc(item.name)}</div>
      <div class="file-sub">${item.is_dir ? "Folder" : esc(formatBytes(item.size))} · ${esc(timeAgo(item.modified))}</div>
    </div>
    <div class="row-gap">
      ${item.is_dir
        ? `<button type="button" class="ghost sm" data-open-dir="${esc(item.relative || item.path)}">Open</button>`
        : `<button type="button" class="ghost sm" data-preview-file="${esc(item.relative || item.path)}" data-file-name="${esc(item.name)}" data-file-kind="${esc(item.kind || "")}">View</button>
           <button type="button" class="primary sm" data-download-file="${esc(item.relative || item.path)}" data-file-name="${esc(item.name)}">Save</button>`}
    </div>
  </div>`).join("");
}

async function searchFilesRemote(query) {
  const q = query.trim();
  if (!q) { return refreshFiles(currentFolder); }
  try {
    const hits = await api("/api/files/search?query=" + encodeURIComponent(q) + "&path=" + encodeURIComponent(currentFolder));
    renderFileEntries(Array.isArray(hits) ? hits : []);
  } catch (e) {
    showError("files-feedback", e.message);
  }
}

async function downloadFileSecure(path, name) {
  const { blob } = await apiBlob("/api/files/download?path=" + encodeURIComponent(path));
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = name || "download";
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 5000);
}

async function previewFileSecure(path, name, kind) {
  if (previewBlobUrl) { URL.revokeObjectURL(previewBlobUrl); previewBlobUrl = ""; }
  const { blob, contentType } = await apiBlob("/api/files/download?path=" + encodeURIComponent(path));
  $("file-preview-name").textContent = name;
  const saveBtn = $("btn-preview-save");
  saveBtn.onclick = () => downloadFileSecure(path, name);
  const body = $("file-preview-body");
  if ((contentType || kind || "").startsWith("image/")) {
    previewBlobUrl = URL.createObjectURL(blob);
    body.innerHTML = `<img src="${previewBlobUrl}" alt="${esc(name)}">`;
  } else if (blob.size <= 250000) {
    const text = await blob.text();
    body.innerHTML = `<pre>${esc(text)}</pre>`;
  } else {
    body.innerHTML = `<div class="hint">Preview limited to images and text files under 250 KB. Tap Download to save.</div>`;
  }
  $("file-preview").hidden = false;
}

/* ---------------- Approvals + Live Confirmations ---------------- */

function renderApproval(a) {
  const decided = a.status && !["pending", "open", "waiting"].includes(String(a.status).toLowerCase());
  return `<div class="card" data-approval="${esc(a.id)}">
    <div class="approval-title">${esc(a.action || a.title || a.summary || "Approval needed")}</div>
    <div class="approval-desc">${esc(a.question || a.description || a.detail || "")}</div>
    <div class="approval-meta">Capability: ${esc(a.capability || "—")}${a.task_id ? " · task " + esc(a.task_id) : ""}</div>
    ${decided
      ? `<div class="approval-meta">Decided: ${esc(a.status)}</div>`
      : `<div class="approval-btns">
           <button class="deny" data-decide="false">Deny</button>
           <button class="approve" data-decide="true" data-needs-confirm="1">Approve</button>
         </div>`}
  </div>`;
}

function renderConfirmation(reqId) {
  return `<div class="card" data-confirmation="${esc(reqId)}">
    <div class="approval-title">Desktop confirmation waiting</div>
    <div class="approval-desc">An active assistant action on your PC is paused waiting for your confirmation (${esc(reqId)}).</div>
    <div class="approval-btns">
      <button class="deny" data-confirm-decide="false">Deny</button>
      <button class="approve" data-confirm-decide="true" data-needs-confirm="1">Approve</button>
    </div>
  </div>`;
}

function canNotify() { return "Notification" in window && Notification.permission === "granted"; }

async function loadApprovals() {
  const [approvalsRaw, confRaw] = await Promise.all([
    api("/api/approvals?pending_only=true"),
    api("/api/confirmations").catch(() => ({ pending_ids: [] })),
  ]);
  const approvals = Array.isArray(approvalsRaw) ? approvalsRaw : [];
  const confirmations = (confRaw && Array.isArray(confRaw.pending_ids)) ? confRaw.pending_ids : [];
  const total = approvals.length + confirmations.length;
  setBadge("badge-approvals", total);
  document.title = total ? `(${total}) VAVE` : "VAVE Mobile";
  return { approvals, confirmations, total };
}

async function refreshApprovals() {
  const { approvals, confirmations } = await loadApprovals();
  const list = $("approval-list");
  if (!approvals.length && !confirmations.length) {
    list.innerHTML = `<div class="empty">Nothing waiting. Risky or consequential actions ask here first.</div>`;
    return;
  }
  list.innerHTML = confirmations.map(renderConfirmation).join("") + approvals.map(renderApproval).join("");
}

let lastApprovalCount = 0;

async function refreshApprovalsQuiet() {
  try {
    const count = (await loadApprovals()).total;
    if (count > lastApprovalCount && document.hidden && canNotify()) {
      new Notification("VAVE needs you", {
        body: count === 1 ? "One approval is waiting" : `${count} approvals are waiting`,
        tag: "vave-approvals",
      });
    }
    lastApprovalCount = count;
  } catch (e) {}
}

async function decideApproval(id, approved, btn, isConfirmation = false) {
  if (approved && btn.dataset.needsConfirm === "1") {
    btn.dataset.needsConfirm = "2";
    btn.textContent = "Tap again to confirm";
    return;
  }
  btn.disabled = true;
  try {
    const endpoint = isConfirmation
      ? "/api/confirmations/" + encodeURIComponent(id)
      : "/api/approvals/" + encodeURIComponent(id);
    await api(endpoint, { method: "POST", body: JSON.stringify({ approved }) });
    await refreshApprovals();
  } catch (e) {
    btn.disabled = false;
  }
}

/* ---------------- Notifications + Push + Live Activity Timeline ---------------- */

function renderAlert(n) {
  const ts = n.created_at || n.ts || n.time || 0;
  return `<div class="card alert ${n.unread === false || n.read ? "" : "unread"}" data-alert="${esc(n.id)}">
    <div class="alert-title">${esc(n.title || n.kind || "VAVE")}</div>
    <div class="alert-body">${esc(n.message || n.body || n.text || "")}</div>
    <div class="alert-time">${esc(timeAgo(ts))}${n.unread === false || n.read ? "" : " · unread"}</div>
  </div>`;
}

async function refreshAlertsAndActivity() {
  const [notifRaw, activityRaw] = await Promise.all([
    api("/api/notifications?limit=30"),
    api("/api/activity?limit=40").catch(() => []),
  ]);
  const list = Array.isArray(notifRaw) ? notifRaw : (notifRaw.notifications || notifRaw.items || []);
  const unreadCount = list.filter((n) => !(n.unread === false || n.read)).length;
  setBadge("badge-alerts", unreadCount);
  $("alert-list").innerHTML = list.length
    ? list.map(renderAlert).join("")
    : `<div class="empty">No alerts yet.</div>`;

  const events = Array.isArray(activityRaw) ? activityRaw : [];
  $("activity-list").innerHTML = events.length
    ? `<div class="panel compact">` + events.map((ev) => `<div class="timeline-item">
        <span>${esc(ev.summary || ev.message || ev.type || "Event")}</span>
        <span class="hint" style="white-space:nowrap">${esc(timeAgo(ev.created_at || ev.ts || 0))}</span>
      </div>`).join("") + `</div>`
    : `<div class="empty">No recent timeline events.</div>`;
}

async function markAllRead() {
  const cards = document.querySelectorAll("#alert-list .card.alert.unread");
  for (const card of cards) {
    try {
      await api("/api/notifications/" + encodeURIComponent(card.dataset.alert) + "/read", { method: "POST" });
    } catch (e) { break; }
  }
  await refreshAlertsAndActivity();
}

function urlBase64ToBytes(text) {
  const padded = text + "=".repeat((4 - text.length % 4) % 4);
  const bin = atob(padded.replace(/-/g, "+").replace(/_/g, "/"));
  return Uint8Array.from(bin, (c) => c.charCodeAt(0));
}

async function subscribePush() {
  if (!("serviceWorker" in navigator) || !("PushManager" in window)) return false;
  if (!canNotify()) return false;
  try {
    const keyResp = await api("/api/push/vapid-public-key");
    if (!keyResp.publicKey) return false;
    const reg = await navigator.serviceWorker.ready;
    const sub = await reg.pushManager.subscribe({
      userVisibleOnly: true,
      applicationServerKey: urlBase64ToBytes(keyResp.publicKey),
    });
    await api("/api/push/subscribe", { method: "POST", body: JSON.stringify(sub.toJSON()) });
    updatePushStatus();
    return true;
  } catch (e) { return false; }
}

function updatePushStatus() {
  const textEl = $("push-status-text");
  const btnEl = $("btn-enable-push");
  if (!textEl || !btnEl) return;
  if (!("Notification" in window) || !("PushManager" in window)) {
    textEl.textContent = "Browser notifications unavailable here (use Telegram for alerts).";
    btnEl.hidden = true;
    return;
  }
  if (Notification.permission === "granted") {
    textEl.textContent = "Browser notifications allowed.";
    btnEl.hidden = true;
  } else if (Notification.permission === "denied") {
    textEl.textContent = "Blocked in browser settings — use Telegram or allow notifications.";
    btnEl.hidden = true;
  } else {
    textEl.textContent = "Tap Enable to receive push alerts when approvals wait.";
    btnEl.hidden = false;
  }
}

/* ---------------- live SSE stream ---------------- */

let eventSource = null;
let streamFails = 0;

function stopStream() {
  if (eventSource) { eventSource.close(); eventSource = null; }
}

async function startStream() {
  stopStream();
  if (!store.host || !store.token) return;
  let ticket;
  try {
    const minted = await api("/api/events/ticket", { method: "POST" });
    ticket = minted.ticket;
  } catch (e) {
    setConn(false, "Reconnecting");
    streamFails += 1;
    setTimeout(startStream, Math.min(30000, 2000 * Math.pow(2, Math.min(streamFails, 4))));
    return;
  }
  const url = store.host + "/api/events/stream?ticket=" + encodeURIComponent(ticket);
  eventSource = new EventSource(url);
  eventSource.onopen = () => { streamFails = 0; setConn(true); };
  eventSource.onerror = () => {
    eventSource.close(); eventSource = null;
    setConn(false, "Reconnecting");
    streamFails += 1;
    setTimeout(startStream, Math.min(30000, 2000 * Math.pow(2, Math.min(streamFails, 4))));
  };
  const refresh = () => { refreshVisible(); refreshApprovalsQuiet(); };
  eventSource.addEventListener("activity", refresh);
  eventSource.addEventListener("connected", () => setConn(true));
}

function refreshVisible(tabActivated = false) {
  if ($("view-app").hidden) return;
  if (!$("tab-tasks").hidden) { refreshTasks().catch(() => {}); refreshCommands().catch(() => {}); }
  if (!$("tab-control").hidden) {
    refreshPc().then(() => {
      if (tabActivated) {
        refreshWorkspace().catch(() => {});
        refreshHome().catch(() => {});
        refreshSecurityAndAgents().catch(() => {});
      }
    }).catch(() => {});
  }
  if (!$("tab-files").hidden && tabActivated) refreshFiles().catch(() => {});
  if (!$("tab-approvals").hidden) refreshApprovals().catch(() => {});
  if (!$("tab-alerts").hidden) refreshAlertsAndActivity().catch(() => {});
}

function refreshAll() {
  refreshTasks().catch(() => {});
  refreshCommands().catch(() => {});
  refreshPc().catch(() => {});
  refreshApprovals().catch(() => {});
  refreshAlertsAndActivity().catch(() => {});
  startStream();
  if (pollTimer) clearInterval(pollTimer);
  pollTimer = setInterval(() => refreshVisible(false), 15000);
}

function switchTab(name) {
  document.querySelectorAll(".tabs .tab").forEach((t) => t.classList.toggle("active", t.dataset.tab === name));
  $("tab-tasks").hidden = name !== "tasks";
  $("tab-control").hidden = name !== "control";
  $("tab-files").hidden = name !== "files";
  $("tab-approvals").hidden = name !== "approvals";
  $("tab-alerts").hidden = name !== "alerts";
  refreshVisible(true);
}

/* ---------------- DOM wiring ---------------- */

document.addEventListener("DOMContentLoaded", () => {
  window.addEventListener("online", () => { setConn(true); refreshVisible(true); });
  window.addEventListener("offline", () => setConn(false, "Offline"));

  $("tab-token").addEventListener("click", () => selectLoginTab("token"));
  $("tab-pair").addEventListener("click", () => selectLoginTab("pair"));

  $("btn-token").addEventListener("click", async () => {
    const host = normalizeHost($("login-host").value);
    const token = $("login-token").value.trim();
    if (!host || !token) { showError("login-error", "Host and token are both needed."); return; }
    $("login-host").value = host;
    store.save(host, token, $("login-name").value.trim() || "My phone");
    try {
      await api("/api/status");
      $("login-error").hidden = true;
      showApp();
    } catch (e) { showError("login-error", "Could not connect: " + e.message); }
  });

  $("btn-pair").addEventListener("click", async () => {
    const host = normalizeHost($("login-host").value);
    const code = $("login-code").value.trim();
    const name = $("login-name").value.trim() || "My phone";
    if (!host || !code) { showError("login-error", "Host and pairing code are both needed."); return; }
    $("login-host").value = host;
    try {
      const res = await fetch(host + "/api/pair", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ code, name, kind: "phone" })
      });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(body.detail || "Pairing failed.");
      store.save(host, body.token, name);
      $("login-error").hidden = true;
      showApp();
    } catch (e) { showError("login-error", "Could not pair: " + e.message); }
  });

  document.querySelectorAll(".tabs .tab").forEach((t) =>
    t.addEventListener("click", () => {
      if (t.dataset.tab === "approvals" && "Notification" in window && Notification.permission === "default") {
        Notification.requestPermission()
          .then((ans) => { if (ans === "granted") subscribePush(); updatePushStatus(); })
          .catch(() => {});
      } else if (t.dataset.tab === "approvals" && canNotify()) {
        subscribePush();
      }
      switchTab(t.dataset.tab);
    }));

  // Run / Tasks listeners
  $("goal-form").addEventListener("submit", submitDirectRun);
  $("goal-input").addEventListener("input", clearPreview);
  $("preview-goal").addEventListener("click", previewGoal);
  $("run-plan").addEventListener("click", runPreview);
  $("edit-plan").addEventListener("click", () => {
    clearPreview();
    $("goal-message").textContent = "";
    $("goal-input").focus();
  });

  $("offline-queue").addEventListener("click", (event) => {
    const button = event.target.closest("[data-review]");
    if (!button || $("goal-input").disabled) return;
    const item = loadQueue().find((candidate) => candidate.id === button.dataset.review);
    if (item) {
      clearPreview();
      draftId = item.id;
      $("goal-input").value = item.goal;
      $("goal-input").focus();
    }
  });

  $("task-list").addEventListener("click", async (ev) => {
    const cancelBtn = ev.target.closest("[data-cancel]");
    if (!cancelBtn) return;
    cancelBtn.disabled = true;
    try {
      await api("/api/tasks/" + encodeURIComponent(cancelBtn.dataset.cancel) + "/cancel", { method: "POST" });
      await refreshTasks();
    } catch (e) { cancelBtn.disabled = false; }
  });

  $("btn-resume-tasks").addEventListener("click", async () => {
    try {
      await api("/api/tasks/resume", { method: "POST" });
      await refreshTasks();
    } catch (e) {}
  });

  // Voice dictation (when Web Speech API supported in phone browser)
  const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (SpeechRec) {
    const voiceBtn = $("btn-voice");
    voiceBtn.hidden = false;
    let rec = null;
    voiceBtn.addEventListener("click", () => {
      if (rec) { rec.stop(); return; }
      rec = new SpeechRec();
      rec.lang = "en-US";
      rec.interimResults = false;
      voiceBtn.querySelector("span").textContent = "Listening...";
      rec.onresult = (ev) => {
        const text = ev.results && ev.results[0] && ev.results[0][0] ? ev.results[0][0].transcript : "";
        if (text) {
          $("goal-input").value = ($("goal-input").value ? $("goal-input").value + " " : "") + text;
        }
      };
      rec.onend = rec.onerror = () => {
        rec = null;
        voiceBtn.querySelector("span").textContent = "Voice";
      };
      rec.start();
    });
  }

  // Shortcut chips + drawer
  const handleFillChip = (ev) => {
    const chip = ev.target.closest("[data-fill]");
    if (!chip) return;
    $("goal-input").value = chip.dataset.fill;
    $("goal-input").focus();
  };
  $("shortcut-chips").addEventListener("click", handleFillChip);
  $("frequent-chips").addEventListener("click", handleFillChip);

  $("toggle-shortcuts").addEventListener("click", () => {
    const drawer = $("shortcuts-drawer");
    drawer.hidden = !drawer.hidden;
  });

  $("btn-add-shortcut").addEventListener("click", async () => {
    const trigger = $("shortcut-trigger").value.trim().toLowerCase();
    const expansion = $("shortcut-expansion").value.trim();
    if (!trigger || !expansion) return;
    try {
      await api("/api/commands/shortcuts", {
        method: "POST",
        body: JSON.stringify({ trigger, expansion })
      });
      $("shortcut-trigger").value = "";
      $("shortcut-expansion").value = "";
      await refreshCommands();
    } catch (e) {
      $("goal-message").textContent = e.message;
    }
  });

  $("shortcut-manage-list").addEventListener("click", async (ev) => {
    const del = ev.target.closest("[data-del-shortcut]");
    if (!del) return;
    try {
      await api("/api/commands/shortcuts/" + encodeURIComponent(del.dataset.delShortcut), { method: "DELETE" });
      await refreshCommands();
    } catch (e) {}
  });

  // PC Remote listeners
  $("btn-screen").addEventListener("click", captureRemoteScreen);
  $("btn-screen-zoom").addEventListener("click", () => $("screen-frame").classList.toggle("zoomed"));
  $("btn-screen-clear").addEventListener("click", () => {
    $("screen-frame").hidden = true;
    $("screen-img").hidden = true;
    revokeScreenUrl();
  });
  $("btn-refresh-pc").addEventListener("click", () => refreshPc().catch(() => {}));
  $("btn-focus").addEventListener("click", toggleFocus);
  $("btn-estop").addEventListener("click", triggerEmergencyStop);
  $("btn-resume").addEventListener("click", triggerResume);
  $("top-stop-pill").addEventListener("click", triggerResume);
  $("btn-refresh-workspace").addEventListener("click", () => refreshWorkspace().catch(() => {}));

  $("pc-overview").addEventListener("click", async (ev) => {
    const copyBtn = ev.target.closest("[data-copy]");
    if (!copyBtn) return;
    try {
      await navigator.clipboard.writeText(copyBtn.dataset.copy);
      copyBtn.textContent = "Copied";
      setTimeout(() => { copyBtn.textContent = "Copy"; }, 1600);
    } catch (e) {}
  });

  $("home-box").addEventListener("click", async (ev) => {
    const btn = ev.target.closest("[data-home-entity]");
    if (!btn) return;
    btn.disabled = true;
    try {
      const res = await api("/api/home/control", {
        method: "POST",
        body: JSON.stringify({ entity_id: btn.dataset.homeEntity, action: btn.dataset.homeAction })
      });
      if (res.status === "waiting_approval") {
        refreshApprovalsQuiet().catch(() => {});
        btn.textContent = "Check Approve";
      } else {
        await refreshHome();
      }
    } catch (e) { btn.disabled = false; }
  });

  $("btn-rotate-token").addEventListener("click", async () => {
    const fb = $("security-feedback");
    fb.hidden = false;
    fb.textContent = "Rotating device token...";
    try {
      const rotated = await api("/api/auth/rotate", { method: "POST" });
      store.save(store.host, rotated.token, store.name);
      startStream();
      fb.textContent = "Token rotated and saved on this phone.";
    } catch (e) { fb.textContent = e.message; }
  });

  $("devices-box").addEventListener("click", async (ev) => {
    const btn = ev.target.closest("[data-unpair]");
    if (!btn) return;
    btn.disabled = true;
    try {
      await api("/api/devices/" + encodeURIComponent(btn.dataset.unpair) + "/token", { method: "DELETE" });
      await refreshSecurityAndAgents();
    } catch (e) { btn.disabled = false; }
  });

  // Files listeners
  const handleDirNav = (ev) => {
    const btn = ev.target.closest("[data-open-dir]");
    if (btn) refreshFiles(btn.dataset.openDir);
  };
  $("share-chips").addEventListener("click", handleDirNav);
  $("file-breadcrumbs").addEventListener("click", handleDirNav);
  $("file-list").addEventListener("click", (ev) => {
    const openBtn = ev.target.closest("[data-open-dir]");
    if (openBtn) { refreshFiles(openBtn.dataset.openDir); return; }
    const dlBtn = ev.target.closest("[data-download-file]");
    if (dlBtn) { downloadFileSecure(dlBtn.dataset.downloadFile, dlBtn.dataset.fileName).catch(() => {}); return; }
    const pvBtn = ev.target.closest("[data-preview-file]");
    if (pvBtn) { previewFileSecure(pvBtn.dataset.previewFile, pvBtn.dataset.fileName, pvBtn.dataset.fileKind).catch(() => {}); }
  });

  let searchTimer = null;
  $("file-search").addEventListener("input", (ev) => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => searchFilesRemote(ev.target.value), 250);
  });

  $("btn-upload-trigger").addEventListener("click", () => $("file-upload").click());
  $("file-upload").addEventListener("change", async (ev) => {
    const file = ev.target.files && ev.target.files[0];
    if (!file) return;
    const fb = $("files-feedback");
    fb.hidden = false;
    fb.textContent = `Uploading ${file.name}...`;
    try {
      const form = new FormData();
      form.append("file", file);
      form.append("folder", currentFolder);
      await api("/api/files/upload", { method: "POST", body: form });
      fb.textContent = `Uploaded ${file.name}.`;
      ev.target.value = "";
      await refreshFiles(currentFolder);
    } catch (e) {
      fb.textContent = e.message;
    }
  });

  $("btn-new-folder").addEventListener("click", () => {
    $("new-folder-bar").hidden = false;
    $("new-folder-name").focus();
  });
  $("btn-cancel-folder").addEventListener("click", () => {
    $("new-folder-bar").hidden = true;
    $("new-folder-name").value = "";
  });
  $("btn-create-folder").addEventListener("click", async () => {
    const name = $("new-folder-name").value.trim().replace(/[\\/]/g, "");
    if (!name) return;
    const target = currentFolder ? currentFolder + "/" + name : name;
    try {
      await api("/api/files/folder", { method: "POST", body: JSON.stringify({ path: target }) });
      $("new-folder-name").value = "";
      $("new-folder-bar").hidden = true;
      await refreshFiles(currentFolder);
    } catch (e) { showError("files-feedback", e.message); }
  });
  $("btn-preview-close").addEventListener("click", () => { $("file-preview").hidden = true; });

  // Approvals & Notifications listeners
  $("approval-list").addEventListener("click", (ev) => {
    const btn = ev.target.closest("button[data-decide]");
    if (btn) {
      const card = ev.target.closest("[data-approval]");
      if (card) decideApproval(card.dataset.approval, btn.dataset.decide === "true", btn, false);
      return;
    }
    const cbtn = ev.target.closest("button[data-confirm-decide]");
    if (cbtn) {
      const card = ev.target.closest("[data-confirmation]");
      if (card) decideApproval(card.dataset.confirmation, cbtn.dataset.confirmDecide === "true", cbtn, true);
    }
  });

  $("btn-enable-push").addEventListener("click", () => {
    Notification.requestPermission()
      .then((ans) => { if (ans === "granted") subscribePush(); updatePushStatus(); })
      .catch(() => {});
  });
  $("btn-read-all").addEventListener("click", markAllRead);
  $("btn-logout").addEventListener("click", logout);

  boot();

  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("sw.js").catch(() => {});
  }
});
