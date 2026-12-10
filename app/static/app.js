// BotChay dashboard - plain JavaScript, no build step.
const $ = (id) => document.getElementById(id);
const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
// Battery bar range: 3S Li-ion pack, ~10.5 V empty to 12.6 V full. Adjust for your battery.
const BATT_MIN = 10.5, BATT_MAX = 12.6;

async function api(path, opts = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...opts,
    body: opts.body ? JSON.stringify(opts.body) : undefined,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const d = data.detail;
    throw new Error(Array.isArray(d) ? d.map((e) => e.msg).join("; ") : d || res.statusText);
  }
  return data;
}

const fmtTime = (iso) => iso ? new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" }) : "—";
const fmtDateTime = (iso) => iso ? new Date(iso).toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", second: "2-digit" }) : "—";
const fmtCountdown = (s) => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
function flash(el, text, ok = true) {
  el.textContent = text;
  el.className = "form-msg " + (ok ? "ok" : "err");
  if (ok) setTimeout(() => (el.textContent = ""), 2500);
}

// ---------------- tabs ----------------
$("tabs").addEventListener("click", (e) => {
  const tab = e.target.dataset.tab;
  if (!tab) return;
  document.querySelectorAll(".tabs button").forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));
  document.querySelectorAll(".tab").forEach((s) => s.classList.toggle("active", s.id === "tab-" + tab));
  refreshTab(tab);
});
const currentTab = () => document.querySelector(".tabs button.active").dataset.tab;

// ---------------- status ----------------
let currentZone = 0;
async function loadStatus() {
  try {
    const s = await api("/api/status");
    $("conn").className = "conn " + (s.connected ? "ok" : "bad");
    $("connText").textContent = s.connected
      ? (s.mode === "mock" ? "Mock rover" : "ESP32 connected")
      : "ESP32 not responding";

    $("state").textContent = s.state;
    $("state").className = "badge " + s.state;
    updateButtons(s.state);
    currentZone = s.zone;
    $("zone").textContent = s.zone ? `Zone ${s.zone}` : "Home";

    if (s.battery_v != null) {
      const pct = Math.max(0, Math.min(100, ((s.battery_v - BATT_MIN) / (BATT_MAX - BATT_MIN)) * 100));
      $("battery").textContent = `${s.battery_v.toFixed(1)} V`;
      $("batteryBar").style.width = pct + "%";
      $("batteryBar").classList.toggle("low", pct < 20);
    }
    if (s.tank_pct != null) {
      $("tank").textContent = `${s.tank_pct}%`;
      $("tankBar").style.width = s.tank_pct + "%";
      $("tankBar").classList.toggle("low", s.tank_pct < 15);
    }

    const sc = s.schedule;
    $("scheduleLine").textContent = !sc.enabled ? "Schedule off (manual only)"
      : sc.in_window ? `Scheduled patrol until ${sc.current_window.split("-")[1]}`
      : sc.next_start ? `Next patrol: ${new Date(sc.next_start).toLocaleString([], { weekday: "short", hour: "2-digit", minute: "2-digit" })}`
      : "No schedule set";
  } catch {
    $("conn").className = "conn bad";
    $("connText").textContent = "Server offline";
  }
}

// Buttons that lock while their action is already happening.
// PAUSED counts as patrolling: the rover is only stopped briefly to spray.
const BUTTON_LOCKS = {
  start: { busyStates: ["PATROL", "PAUSED"], busyLabel: "Patrolling…" },
  home:  { busyStates: ["HOMING"],           busyLabel: "Returning home…" },
};
document.querySelectorAll("[data-action]").forEach((b) => (b.dataset.label = b.textContent));

function updateButtons(state) {
  for (const [action, lock] of Object.entries(BUTTON_LOCKS)) {
    const btn = document.querySelector(`[data-action="${action}"]`);
    const busy = lock.busyStates.includes(state);
    btn.disabled = busy;
    btn.classList.toggle("busy", busy);
    btn.textContent = busy ? lock.busyLabel : btn.dataset.label;
  }
}

document.querySelectorAll("[data-action]").forEach((btn) =>
  btn.addEventListener("click", async () => {
    btn.disabled = true;
    try { await api("/api/control", { method: "POST", body: { action: btn.dataset.action } }); }
    catch (e) { alert(e.message); }
    btn.disabled = false;
    loadStatus();   // re-applies the locks from the new state right away
  })
);

// ---------------- live view ----------------
function refreshLive() {
  const img = $("live");
  const probe = new Image();
  probe.onload = () => { img.src = probe.src; img.style.display = "block"; $("liveEmpty").style.display = "none"; };
  probe.onerror = () => { img.style.display = "none"; $("liveEmpty").style.display = "flex"; };
  probe.src = "/api/live.jpg?t=" + Date.now();
}

// ---------------- today + zones ----------------
async function loadToday() {
  const t = await api("/api/detections/summary");
  $("tTotal").textContent = t.total;
  $("tSprayed").textContent = t.sprayed;
  $("tCooldown").textContent = t.cooldown_skips;
  $("tConf").textContent = t.avg_conf ?? "—";
}

async function loadZones() {
  const [zones, settings] = await Promise.all([api("/api/zones"), api("/api/settings")]);
  $("cooldownNote").textContent = `· ${settings.cooldown_minutes}-min cooldown after each spray`;
  $("zones").innerHTML = zones.map((z) => {
    const cool = z.cooldown_remaining_s > 0;
    return `<div class="zone ${cool ? "cool" : ""} ${z.zone === currentZone ? "here" : ""}">
      <b>Zone ${z.zone}</b>${z.zone === currentZone ? " 🤖" : ""}
      <div class="z-status">${cool ? `⏳ Cooldown ${fmtCountdown(z.cooldown_remaining_s)}` : "✅ Ready"}</div>
      <small>Last spray: ${z.last_spray ? fmtTime(z.last_spray) : "never"}</small>
      <small>${z.detections_today} detection(s) today</small>
    </div>`;
  }).join("");
}

// ---------------- detections ----------------
const REASONS = { cooldown: "Skipped · cooldown", low_confidence: "Ignored · low conf.", auto_spray_off: "Logged · auto-spray off", busy_spraying: "Skipped · busy" };
async function loadDetections() {
  const rows = await api("/api/detections?limit=100");
  if (!rows.length) return;
  $("detBody").innerHTML = rows.map((d) => {
    const pill = d.sprayed ? `<span class="pill spray">💧 Sprayed</span>`
      : `<span class="pill ${d.skip_reason === "low_confidence" ? "low" : "skip"}">${REASONS[d.skip_reason] || d.skip_reason}</span>`;
    const img = d.image_url ? `<img src="${d.image_url}" alt="detection ${d.id}" loading="lazy">` : `<div class="noimg">no image</div>`;
    return `<tr><td>${img}</td><td>${fmtDateTime(d.ts)}</td><td>${d.zone ?? "—"}</td>
      <td>${(d.confidence * 100).toFixed(0)}%</td><td>${pill}</td></tr>`;
  }).join("");
}
$("detBody").addEventListener("click", (e) => {
  if (e.target.tagName !== "IMG") return;
  const m = document.createElement("div");
  m.className = "modal";
  m.innerHTML = `<img src="${e.target.src}">`;
  m.onclick = () => m.remove();
  document.body.appendChild(m);
});

// ---------------- schedule ----------------
$("dayPicker").innerHTML = DAYS.map((d, i) =>
  `<label><input type="checkbox" value="${i}" ${i < 5 ? "checked" : ""}><span>${d}</span></label>`).join("");

async function loadSchedules() {
  const [list, settings] = await Promise.all([api("/api/schedules"), api("/api/settings")]);
  $("schedEnabled").checked = settings.schedule_enabled;
  if (!list.length) {
    $("schedList").innerHTML = `<p class="muted">No patrol windows yet. Add one below.</p>`;
    return;
  }
  $("schedList").innerHTML = list.map((s) => `
    <div class="sched ${s.enabled ? "" : "off"}">
      <div>
        <div class="when">${s.start_time} – ${s.end_time}${s.end_time < s.start_time ? " <small>(next day)</small>" : ""}</div>
        <div class="daytags">${DAYS.map((d, i) => `<span class="daytag ${s.days.includes(i) ? "on" : ""}">${d}</span>`).join("")}</div>
      </div>
      <div class="sched-actions">
        <label class="switch"><input type="checkbox" data-toggle="${s.id}" ${s.enabled ? "checked" : ""}><span></span></label>
        <button class="btn small ghost" data-del="${s.id}">Delete</button>
      </div>
    </div>`).join("");
  $("schedList").dataset.json = JSON.stringify(list);
}

$("schedList").addEventListener("change", async (e) => {
  const id = e.target.dataset.toggle;
  if (!id) return;
  const s = JSON.parse($("schedList").dataset.json).find((x) => x.id == id);
  await api(`/api/schedules/${id}`, { method: "PUT", body: { ...s, enabled: e.target.checked } });
  loadSchedules();
});
$("schedList").addEventListener("click", async (e) => {
  const id = e.target.dataset.del;
  if (!id) return;
  const s = JSON.parse($("schedList").dataset.json).find((x) => x.id == id);
  const days = s.days.length === 7 ? "Every day" : s.days.map((d) => DAYS[d]).join(", ");
  const ok = await confirmDialog({
    title: "Delete patrol window?",
    body: `<div class="dlg-sched"><b>${s.start_time} – ${s.end_time}</b><span>${days}</span></div>
           <p>BotChay will no longer patrol automatically during this time. This can't be undone.</p>`,
    confirmLabel: "Delete",
    danger: true,
  });
  if (!ok) return;
  await api(`/api/schedules/${id}`, { method: "DELETE" });
  loadSchedules();
  loadStatus();
});

// Reusable confirmation modal. Resolves true (confirm) or false (cancel / Esc / backdrop).
function confirmDialog({ title, body, confirmLabel = "Confirm", cancelLabel = "Cancel", danger = false }) {
  return new Promise((resolve) => {
    const wrap = document.createElement("div");
    wrap.className = "dlg-backdrop";
    wrap.innerHTML = `
      <div class="dlg" role="dialog" aria-modal="true" aria-labelledby="dlgTitle">
        <div class="dlg-icon ${danger ? "danger" : ""}">${danger ? "🗑" : "?"}</div>
        <h3 id="dlgTitle">${title}</h3>
        <div class="dlg-body">${body}</div>
        <div class="dlg-actions">
          <button class="btn" data-r="0">${cancelLabel}</button>
          <button class="btn ${danger ? "danger" : "primary"}" data-r="1">${confirmLabel}</button>
        </div>
      </div>`;
    const close = (result) => {
      document.removeEventListener("keydown", onKey);
      wrap.classList.remove("show");
      setTimeout(() => wrap.remove(), 150);
      resolve(result);
    };
    const onKey = (e) => { if (e.key === "Escape") close(false); };
    wrap.addEventListener("click", (e) => {
      if (e.target === wrap) close(false);
      if (e.target.dataset.r) close(e.target.dataset.r === "1");
    });
    document.addEventListener("keydown", onKey);
    document.body.appendChild(wrap);
    requestAnimationFrame(() => wrap.classList.add("show"));
    wrap.querySelector('[data-r="0"]').focus();   // safe default: Enter = Cancel
  });
}
$("schedEnabled").addEventListener("change", async (e) => {
  await api("/api/settings", { method: "PUT", body: { schedule_enabled: e.target.checked } });
  loadStatus();
});
$("schedForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const days = [...document.querySelectorAll("#dayPicker input:checked")].map((c) => +c.value);
  try {
    await api("/api/schedules", { method: "POST", body: { days, start_time: $("sStart").value, end_time: $("sEnd").value } });
    flash($("schedMsg"), "Added ✓");
    loadSchedules();
    loadStatus();
  } catch (err) { flash($("schedMsg"), err.message, false); }
});

// ---------------- settings ----------------
async function loadSettings() {
  const s = await api("/api/settings");
  const f = $("settingsForm");
  for (const [k, v] of Object.entries(s)) {
    const input = f.elements[k];
    if (!input) continue;
    if (input.type === "checkbox") input.checked = v; else input.value = v;
  }
}
$("settingsForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = e.target;
  const body = {
    cooldown_minutes: +f.cooldown_minutes.value,
    spray_duration_ms: +f.spray_duration_ms.value,
    confidence_threshold: +f.confidence_threshold.value,
    num_zones: +f.num_zones.value,
    auto_spray: f.auto_spray.checked,
  };
  try { await api("/api/settings", { method: "PUT", body }); flash($("settingsMsg"), "Saved ✓"); }
  catch (err) { flash($("settingsMsg"), err.message, false); }
});

// ---------------- activity ----------------
async function loadEvents() {
  const ev = await api("/api/events?limit=100");
  $("events").innerHTML = ev.length ? ev.map((e) =>
    `<li><time>${fmtDateTime(e.ts)}</time><span class="kind ${e.kind}">${e.kind.replace("_", " ")}</span><span>${e.message || ""}</span></li>`
  ).join("") : `<li class="muted">Nothing yet.</li>`;
}

// ---------------- refresh loop ----------------
function refreshTab(tab) {
  const safe = (fn) => fn().catch(() => {});
  if (tab === "home") { safe(loadToday); safe(loadZones); }
  if (tab === "detections") safe(loadDetections);
  if (tab === "schedule") safe(loadSchedules);
  if (tab === "settings") safe(loadSettings);
  if (tab === "activity") safe(loadEvents);
}

loadStatus();
refreshTab("home");
setInterval(loadStatus, 2000);
setInterval(() => { if (currentTab() === "home") refreshLive(); }, 1000);
setInterval(() => {
  const t = currentTab();
  if (t === "home" || t === "detections" || t === "activity") refreshTab(t); // don't reset forms while editing
}, 4000);
