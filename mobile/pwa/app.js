/* VAVE mobile client. No frameworks: fetch + EventSource + localStorage. */
"use strict";

const store = {
  get host() { return (localStorage.getItem("vave_host") || "").replace(/\/+$/, ""); },
  get token() { return localStorage.getItem("vave_token") || ""; },
  get name() { return localStorage.getItem("vave_name") || ""; },
  save(host, token, name) {
    localStorage.setItem("vave_host", host);
    localStorage.setItem("vave_token", token);
    if (name) localStorage.setItem("vave_name", name);
  },
  clear() {
    localStorage.removeItem("vave_host");
    localStorage.removeItem("vave_token");
    localStorage.removeItem("vave_name");
  }
};

const $ = (id) => document.getElementById(id);

/* ---------------- offline queue ----------------
 * A goal typed with no signal used to be lost. Now it is kept on the phone
 * (localStorage only, never a token, never API data) and sent once the phone
 * is back online. One failed send stops the flush so order is preserved.
 */

const QUEUE_KEY = "vave_queue";
const QUEUE_LIMIT = 20;
const LAST_SYNC_KEY = "vave_last_sync";

function setSync(text) {
  const el = $("sync-line");
  if (el) el.textContent = text || "";
}

function showLastSync() {
  let at = "";
  try { at = localStorage.getItem(LAST_SYNC_KEY) || ""; } catch (e) { return; }
  if (!at) { setSync("Not synced yet"); return; }
  const when = new Date(at);
  setSync("Last sync " + (isNaN(when.getTime()) ? at : when.toLocaleTimeString()));
}

function markSynced() {
  try { localStorage.setItem(LAST_SYNC_KEY, new Date().toISOString()); }
  catch (e) { /* storage full: the time is not critical */ }
  showLastSync();
}

function loadQueue() {
  try {
    const items = JSON.parse(localStorage.getItem(QUEUE_KEY) || "[]");
    return Array.isArray(items) ? items : [];
  } catch (e) {
    return [];
  }
}

function saveQueue(items) {
  try { localStorage.setItem(QUEUE_KEY, JSON.stringify(items.slice(-QUEUE_LIMIT))); }
  catch (e) { /* storage full: the goal stays on screen, just not queued */ }
}

function queueGoal(goal) {
  const items = loadQueue();
  items.push({
    id: Date.now().toString(36) + Math.random().toString(36).slice(2, 6),
    goal: goal,
    at: new Date().toISOString()
  });
  saveQueue(items);
}

function renderQueue() {
  const wrap = $("offline-queue");
  if (!wrap) return;
  const items = loadQueue();
  // The Tasks tab badge counts goals still waiting to be sent.
  setBadge("badge-tasks", items.length);
  if (!items.length) {
    wrap.hidden = true; wrap.innerHTML = "";
    showLastSync();
    return;
  }
  wrap.hidden = false;
  setSync(items.length + " queued");
  wrap.innerHTML = `<div class="note">Queued on this phone - sent when it is back online:</div>` +
    items.map((item) => `<div class="card"><div class="task-head">
      <span class="task-goal">${esc(item.goal)}</span>
      <span class="pill pending">Queued</span></div></div>`).join("");
}

let flushing = false;

async function flushQueue() {
  // showApp() and the online event both call this; without the guard two
  // overlapping runs would POST the same goal twice.
  if (flushing) return;
  const items = loadQueue();
  if (!items.length || !store.host || !store.token || !navigator.onLine) return;

  flushing = true;
  const remaining = items.slice();
  let sent = 0;
  try {
    while (remaining.length) {
      const item = remaining[0];
      try {
        await api("/api/tasks", {
          method: "POST",
          body: JSON.stringify({ goal: item.goal, autoplan: true, run: true })
        });
      } catch (e) {
        break;  // keep it queued; try again on the next online event
      }
      remaining.shift();
      sent += 1;
      saveQueue(remaining);
    }
  } finally {
    flushing = false;
  }
  renderQueue();
  if (sent) {
    markSynced();
    refreshTasks().catch(() => {});
  }
}

async function api(path, options = {}) {
  const res = await fetch(store.host + path, {
    ...options,
    headers: { "Authorization": "Bearer " + store.token, "Content-Type": "application/json", ...(options.headers || {}) }
  });
  if (res.status === 401 || res.status === 403) {
    // Token died or was revoked on the desktop.
    logout();
    throw new Error("Session ended. Please sign in again.");
  }
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new Error(body.detail || ("Request failed (" + res.status + ")"));
  }
  return res.json();
}

const esc = (s) => String(s == null ? "" : s)
  .replace(/&/g, "&amp;").replace(/</g, "&lt;")
  .replace(/>/g, "&gt;").replace(/"/g, "&quot;");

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

/* ---------------- login ---------------- */

function showLogin() {
  $("view-login").hidden = false;
  $("view-app").hidden = true;
  setConn(false);
}

function showApp() {
  $("view-login").hidden = true;
  $("view-app").hidden = false;
  setConn(navigator.onLine !== false, navigator.onLine === false ? "Offline" : "Connected");
  renderQueue();
  showLastSync();
  refreshAll();
  // Anything queued while the phone was offline goes out now.
  flushQueue().catch(() => {});
}

function logout() {
  stopStream();
  store.clear();
  showLogin();
}

async function boot() {
  $("login-host").value = store.host;
  $("login-name").value = store.name || "My phone";
  if (store.host && store.token) {
    try {
      const status = await api("/api/status");
      $("device-line").textContent = store.name ? ("Signed in as " + store.name) : "";
      showApp();
      initPush();
      return;
    } catch (e) { /* fall through to login screen */ }
  }
  showLogin();
}

/* Web Push is optional: subscribe quietly and never block boot on it.
   Server-side the same quiet policy decides what may buzz the phone. */
async function subscribePush() {
  try {
    if (!("serviceWorker" in navigator) || !("PushManager" in window)) return;
    if (!("Notification" in window) ||
        Notification.permission !== "granted") return;
    const keyInfo = await api("/api/push/vapid-public-key");
    if (!keyInfo.publicKey) return;
    const reg = await navigator.serviceWorker.ready;
    let sub = await reg.pushManager.getSubscription();
    if (!sub) {
      const raw = keyInfo.publicKey.replace(/-/g, "+").replace(/_/g, "/");
      const padded = raw + "=".repeat((4 - (raw.length % 4)) % 4);
      const bytes = Uint8Array.from(atob(padded), (c) => c.charCodeAt(0));
      sub = await reg.pushManager.subscribe({
        userVisibleOnly: true,
        applicationServerKey: bytes
      });
    }
    await api("/api/push/subscribe", {
      method: "POST",
      body: JSON.stringify(sub.toJSON())
    });
  } catch (e) {
    /* Push is a convenience, not a dependency. */
  }
}

async function initPush() {
  /* Boot only subscribes when the answer is already yes. A permission prompt
     belongs to a tap the user made (see the Approvals tab), not to a page
     load they never connected to notifications. */
  await subscribePush();
}

/* ---------------- tasks ---------------- */

const STATUS_LABEL = {
  pending: "Pending", running: "Running", active: "Running",
  waiting_approval: "Waiting", completed: "Done", done: "Done",
  failed: "Failed", cancelled: "Cancelled", skipped: "Skipped"
};

function pill(status) {
  const s = String(status || "pending").toLowerCase();
  const cls = ["pending", "running", "active", "waiting_approval",
               "completed", "done", "failed", "cancelled", "skipped"].includes(s) ? s : "pending";
  return `<span class="pill ${cls}">${esc(STATUS_LABEL[s] || s)}</span>`;
}

function stepMark(step) {
  const s = String(step.status || "pending").toLowerCase();
  if (s === "done" || s === "completed") return "&#10003;";
  if (s === "failed" || s === "cancelled") return "&#10005;";
  if (s === "active" || s === "running") return "&#9654;";
  return "&#9675;";
}

function renderTask(task) {
  const steps = task.steps || [];
  const done = steps.filter((s) => ["done", "completed", "failed", "cancelled", "skipped"].includes(String(s.status || "").toLowerCase())).length;
  const pct = steps.length ? Math.round((done / steps.length) * 100) : 0;
  const rows = steps.map((s) =>
    `<div class="step ${esc(String(s.status || "").toLowerCase())}">
       <span class="mark">${stepMark(s)}</span>
       <div><div>${esc(s.label || s.title || "Step")}</div>
       ${s.error ? `<div class="note">${esc(s.error)}</div>` : ""}</div>
     </div>`).join("");
  return `<div class="card">
    <div class="task-head"><span class="task-goal">${esc(task.goal)}</span>${pill(task.status)}</div>
    ${task.output ? `<p class="muted">${esc(task.output)}</p>` : ""}
    ${rows}
    ${steps.length ? `<div class="progress"><div style="width:${pct}%"></div></div>` : ""}
  </div>`;
}

let openTaskId = null;

async function refreshTasks() {
  const tasks = await api("/api/tasks?limit=20");
  renderQueue();
  const queued = loadQueue().length;
  const list = $("task-list");
  if (!tasks.length) {
    list.innerHTML = queued
      ? `<div class="empty">Your queued goal is waiting to be sent.</div>`
      : `<div class="empty">Nothing yet. Send your first goal above.</div>`;
    return;
  }
  list.innerHTML = tasks.map(renderTask).join("");
}

async function submitGoal(ev) {
  ev.preventDefault();
  const input = $("goal-input");
  const goal = input.value.trim();
  if (!goal) return;
  input.value = "";
  input.disabled = true;

  if (navigator.onLine === false) {
    // No signal: keep the goal instead of losing it.
    queueGoal(goal);
    renderQueue();
    input.disabled = false;
    input.focus();
    return;
  }

  try {
    const task = await api("/api/tasks", {
      method: "POST",
      body: JSON.stringify({ goal, autoplan: true, run: true })
    });
    openTaskId = task.id;
    markSynced();
    await refreshTasks();
  } catch (e) {
    if (e instanceof TypeError) {
      // fetch itself failed: the network went away mid-send.
      queueGoal(goal);
      renderQueue();
    } else {
      showError("login-error", ""); // reuse nothing; surface simply
      alert("Could not send: " + e.message);
    }
  } finally {
    input.disabled = false;
    input.focus();
  }
}

/* ---------------- approvals ---------------- */

function renderApproval(a) {
  const decided = a.status && !["pending", "open", "waiting"].includes(String(a.status).toLowerCase());
  return `<div class="card" data-approval="${esc(a.id)}">
    <div class="approval-title">${esc(a.title || a.summary || "Approval needed")}</div>
    <div class="approval-desc">${esc(a.description || a.detail || "")}</div>
    <div class="approval-meta">Capability: ${esc(a.capability || "—")}${a.task_id ? " · task " + esc(a.task_id) : ""}</div>
    ${decided
      ? `<div class="approval-meta">Decided: ${esc(a.status)}</div>`
      : `<div class="approval-btns">
           <button class="deny" data-decide="false">Deny</button>
           <button class="approve" data-decide="true" data-needs-confirm="1">Approve</button>
         </div>`}
  </div>`;
}

function canNotify() {
  return "Notification" in window && Notification.permission === "granted";
}

/* One fetch keeps the badge, the tab title and both approval views honest,
   whether the Approvals tab is open or only polled in the background. */
async function loadApprovals() {
  const rows = await api("/api/approvals?pending_only=true");
  const approvals = Array.isArray(rows) ? rows : [];
  setBadge("badge-approvals", approvals.length);
  document.title = approvals.length ? `(${approvals.length}) VAVE` : "VAVE";
  return approvals;
}

async function refreshApprovals() {
  const approvals = await loadApprovals();
  const list = $("approval-list");
  list.innerHTML = approvals.length
    ? approvals.map(renderApproval).join("")
    : `<div class="empty">Nothing waiting. Consequential actions will ask here first.</div>`;
}

/* Background count so the badge and the tab title stay honest even when the
   Approvals tab is not open. The service worker caches the shell only; a
   notification here shows while the app is open, not after it is closed
   (that needs real push, which this build does not set up). */
let lastApprovalCount = 0;

async function refreshApprovalsQuiet() {
  try {
    const count = (await loadApprovals()).length;
    if (count > lastApprovalCount && document.hidden && canNotify()) {
      new Notification("VAVE needs you", {
        body: count === 1 ? "One approval is waiting" : `${count} approvals are waiting`,
        tag: "vave-approvals",
      });
    }
    lastApprovalCount = count;
  } catch (e) { /* offline: the next activity event retries */ }
}

async function decideApproval(id, approved, btn) {
  if (approved && btn.dataset.needsConfirm === "1") {
    // Second tap confirms a potentially destructive choice.
    btn.dataset.needsConfirm = "2";
    btn.textContent = "Tap again to confirm";
    return;
  }
  btn.disabled = true;
  try {
    await api("/api/approvals/" + encodeURIComponent(id), {
      method: "POST",
      body: JSON.stringify({ approved })
    });
    await refreshApprovals();
  } catch (e) {
    alert("Could not decide: " + e.message);
    btn.disabled = false;
  }
}

/* ---------------- notifications ---------------- */

function timeAgo(ts) {
  if (!ts) return "";
  const sec = Math.max(0, Math.floor(Date.now() / 1000 - ts));
  if (sec < 60) return "just now";
  if (sec < 3600) return Math.floor(sec / 60) + "m ago";
  if (sec < 86400) return Math.floor(sec / 3600) + "h ago";
  return Math.floor(sec / 86400) + "d ago";
}

function renderAlert(n) {
  const ts = n.created_at || n.ts || n.time || 0;
  return `<div class="card alert ${n.unread === false || n.read ? "" : "unread"}" data-alert="${esc(n.id)}">
    <div class="alert-title">${esc(n.title || n.kind || "VAVE")}</div>
    <div class="alert-body">${esc(n.message || n.body || n.text || "")}</div>
    <div class="alert-time">${esc(timeAgo(ts))}${n.unread === false || n.read ? "" : " · unread"}</div>
  </div>`;
}

let unreadCount = 0;

async function refreshAlerts() {
  const items = await api("/api/notifications?limit=30");
  const list = Array.isArray(items) ? items : (items.notifications || items.items || []);
  unreadCount = list.filter((n) => !(n.unread === false || n.read)).length;
  setBadge("badge-alerts", unreadCount);
  $("alert-list").innerHTML = list.length
    ? list.map(renderAlert).join("")
    : `<div class="empty">Quiet for now.</div>`;
}

async function markAllRead() {
  const cards = document.querySelectorAll("#alert-list .card.alert.unread");
  for (const card of cards) {
    try {
      await api("/api/notifications/" + encodeURIComponent(card.dataset.alert) + "/read", { method: "POST" });
    } catch (e) { break; }
  }
  await refreshAlerts();
}

/* ---------------- live stream ---------------- */

let eventSource = null;
let streamFails = 0;

function stopStream() {
  if (eventSource) { eventSource.close(); eventSource = null; }
}

async function startStream() {
  stopStream();
  if (!store.host || !store.token) return;
  // EventSource cannot send an Authorization header, and a device token in a
  // URL ends up in browser history, proxy logs and Referer headers. Ask for a
  // single-use ticket instead: 30 seconds, one connection. A reconnect mints
  // a fresh one, so a ticket never has to survive a retry.
  let ticket;
  try {
    const minted = await api("/api/events/ticket", { method: "POST" });
    ticket = minted.ticket;
  } catch (e) {
    setConn(false, "Reconnecting…");
    streamFails += 1;
    setTimeout(startStream, Math.min(30000, 2000 * Math.pow(2, Math.min(streamFails, 4))));
    return;
  }
  const url = store.host + "/api/events/stream?ticket=" + encodeURIComponent(ticket);
  eventSource = new EventSource(url);
  eventSource.onopen = () => { streamFails = 0; setConn(true); };
  eventSource.onerror = () => {
    eventSource.close(); eventSource = null;
    setConn(false, "Reconnecting…");
    streamFails += 1;
    // Reconnect with backoff, capped at 30s. EventSource would retry
    // forever on its own; explicit backoff is kinder to the server.
    setTimeout(startStream, Math.min(30000, 2000 * Math.pow(2, Math.min(streamFails, 4))));
  };
  const refresh = () => { refreshVisible(); refreshApprovalsQuiet(); };
  eventSource.addEventListener("activity", refresh);
  eventSource.addEventListener("connected", () => setConn(true));
}

function refreshVisible() {
  if ($("view-app").hidden) return;
  if (!$("tab-tasks").hidden) refreshTasks().catch(() => {});
  if (!$("tab-approvals").hidden) refreshApprovals().catch(() => {});
  if (!$("tab-alerts").hidden) refreshAlerts().catch(() => {});
}

let pollTimer = null;

function refreshAll() {
  refreshTasks().catch(() => {});
  refreshApprovals().catch(() => {});
  refreshAlerts().catch(() => {});
  startStream();
  if (pollTimer) clearInterval(pollTimer);
  // SSE is the live path; polling is the safety net while the app is open.
  pollTimer = setInterval(refreshVisible, 15000);
}

/* ---------------- wiring ---------------- */

function switchTab(name) {
  document.querySelectorAll(".tabs .tab").forEach((t) => t.classList.toggle("active", t.dataset.tab === name));
  $("tab-tasks").hidden = name !== "tasks";
  $("tab-approvals").hidden = name !== "approvals";
  $("tab-alerts").hidden = name !== "alerts";
  refreshVisible();
}

document.addEventListener("DOMContentLoaded", () => {
  window.addEventListener("online", () => { setConn(true); flushQueue().catch(() => {}); });
  window.addEventListener("offline", () => setConn(false, "Offline"));

  $("tab-token").addEventListener("click", () => {
    $("tab-token").classList.add("active"); $("tab-pair").classList.remove("active");
    $("pane-token").hidden = false; $("pane-pair").hidden = true;
  });
  $("tab-pair").addEventListener("click", () => {
    $("tab-pair").classList.add("active"); $("tab-token").classList.remove("active");
    $("pane-pair").hidden = false; $("pane-token").hidden = true;
  });

  $("btn-token").addEventListener("click", async () => {
    const host = $("login-host").value.trim().replace(/\/+$/, "");
    const token = $("login-token").value.trim();
    if (!host || !token) { showError("login-error", "Host and token are both needed."); return; }
    store.save(host, token, $("login-name").value.trim() || "My phone");
    try {
      await api("/api/status");
      $("device-line").textContent = "Signed in as " + store.name;
      $("login-error").hidden = true;
      showApp();
    } catch (e) { showError("login-error", "Could not connect: " + e.message); }
  });

  $("btn-pair").addEventListener("click", async () => {
    const host = $("login-host").value.trim().replace(/\/+$/, "");
    const code = $("login-code").value.trim();
    const name = $("login-name").value.trim() || "My phone";
    if (!host || !code) { showError("login-error", "Host and pairing code are both needed."); return; }
    try {
      const res = await fetch(host + "/api/pair", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ code, name, kind: "phone" })
      });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(body.detail || "Pairing failed.");
      store.save(host, body.token, name);
      $("device-line").textContent = "Signed in as " + store.name;
      $("login-error").hidden = true;
      showApp();
    } catch (e) { showError("login-error", "Could not pair: " + e.message); }
  });

  document.querySelectorAll(".tabs .tab").forEach((t) =>
    t.addEventListener("click", () => {
      // Asking here means the browser prompt follows a real tap on Approvals,
      // not a page load the user never connected to notifications. Subscribe
      // only after they have answered - waiting for the answer is the point.
      if (t.dataset.tab === "approvals" && "Notification" in window &&
          Notification.permission === "default") {
        Notification.requestPermission()
          .then((answer) => { if (answer === "granted") subscribePush(); })
          .catch(() => {});
      } else if (t.dataset.tab === "approvals" && "Notification" in window &&
                 Notification.permission === "granted") {
        subscribePush();
      }
      switchTab(t.dataset.tab);
    }));

  $("goal-form").addEventListener("submit", submitGoal);

  $("approval-list").addEventListener("click", (ev) => {
    const btn = ev.target.closest("button[data-decide]");
    if (!btn) return;
    const card = ev.target.closest("[data-approval]");
    if (!card) return;
    decideApproval(card.dataset.approval, btn.dataset.decide === "true", btn);
  });

  $("btn-read-all").addEventListener("click", markAllRead);
  $("btn-logout").addEventListener("click", logout);

  boot();

  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("sw.js").catch(() => {});
  }
});
