// Each browser gets a random id; the server keeps its watches under it.
// No account, no email. The same id on another device shows the same watches.
const ID_RE = /^[A-Za-z0-9_-]{22,64}$/;
function ownerId() {
  let id = localStorage.getItem("so_uid");
  if (!id || !ID_RE.test(id)) {
    const b = new Uint8Array(18);
    crypto.getRandomValues(b);
    id = btoa(String.fromCharCode(...b)).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
    localStorage.setItem("so_uid", id);
  }
  return id;
}
const OWNER = ownerId();

function randomTopic() {
  const abc = "abcdefghijkmnpqrstuvwxyz23456789";
  const b = new Uint8Array(10);
  crypto.getRandomValues(b);
  return "shipsopen-" + Array.from(b, (x) => abc[x % abc.length]).join("");
}
let suggestedTopic = localStorage.getItem("so_topic_hint") || randomTopic();
localStorage.setItem("so_topic_hint", suggestedTopic);

const map = L.map("map", { zoomControl: false }).setView([25.76, -80.12], 5);
L.tileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}", {
  attribution: "Tiles © Esri",
  maxZoom: 19,
}).addTo(map);
L.tileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Boundaries_and_Places/MapServer/tile/{z}/{y}/{x}", {
  attribution: "",
  maxZoom: 19,
}).addTo(map);
L.control.zoom({ position: "topright" }).addTo(map);

const shipIcon = L.divIcon({
  className: "ship-dot",
  iconSize: [22, 22],
  iconAnchor: [11, 11],
});

const layers = {
  trail: L.polyline([], { color: "#8ee0a8", weight: 3, opacity: 0.85 }).addTo(map),
  pred: L.polyline([], { color: "#e0b23a", weight: 4, dashArray: "8 8" }).addTo(map),
  ship: L.marker([25.76, -80.12], { icon: shipIcon, zIndexOffset: 600 }),
  cross: L.circleMarker([0, 0], { radius: 7, color: "#8ee0a8", fillColor: "#1e4a32", fillOpacity: 1, weight: 2 }),
};

const els = {
  q: document.getElementById("q"),
  results: document.getElementById("results"),
  status: document.getElementById("status"),
  elig: document.getElementById("elig"),
  stats: document.getElementById("stats"),
  note: document.getElementById("note"),
  watches: document.getElementById("watches"),
  topic: document.getElementById("topic"),
  server: document.getElementById("server"),
  form: document.getElementById("watch-form"),
  watchBtn: document.getElementById("watch-btn"),
  test: document.getElementById("test"),
  ais: document.getElementById("ais"),
  banner: document.getElementById("map-banner"),
  sheet: document.getElementById("sheet"),
  handle: document.getElementById("sheet-handle"),
  trackBar: document.getElementById("track-bar"),
  trackLabel: document.getElementById("track-label"),
  pause: document.getElementById("pause"),
  ntfyLink: document.getElementById("ntfy-link"),
  device: document.getElementById("device"),
  nextPort: document.getElementById("next-port"),
  sheetBody: document.querySelector(".sheet-body"),
};

let mmsi = localStorage.getItem("cw_mmsi") || "";
let tracking = localStorage.getItem("cw_tracking") === "1";
let snapUntilFix = false;
let burstTimer = null;
let lastState = null;
let sheetFrac = parseFloat(localStorage.getItem("cw_sheet") || "0.5");
let shipName = localStorage.getItem("cw_name") || "";
// Bumps whenever the viewed ship or tracking intent changes so a slow
// Valiant response cannot overwrite a later cancel or Utopia selection.
let viewGen = 0;
let trackSeq = 0;
let searchGen = 0;
let pinNote = false;

async function j(url, opts = {}) {
  const headers = { ...(opts.headers || {}), "X-Ships-Open-Id": OWNER };
  const r = await fetch(url, { ...opts, headers });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.detail || r.statusText);
  return data;
}

function fmtMin(m) {
  if (m == null) return "—";
  if (m < 1) return "<1 min";
  if (m < 90) return `${Math.round(m)} min`;
  return `${(m / 60).toFixed(1)} h`;
}

function isMobile() {
  return window.matchMedia("(max-width: 640px)").matches;
}

function viewH() {
  return (window.visualViewport && window.visualViewport.height) || window.innerHeight;
}

function layoutSheet() {
  if (!els.sheet) return;
  if (!isMobile()) {
    els.sheet.style.height = "";
    return;
  }
  const h = viewH();
  els.sheet.style.height = `${Math.round(sheetFrac * h)}px`;
  map.invalidateSize();
}

function snapSheet(frac) {
  const snaps = [0.22, 0.5, 0.92];
  let best = snaps[0];
  for (const s of snaps) {
    if (Math.abs(s - frac) < Math.abs(best - frac)) best = s;
  }
  sheetFrac = best;
  localStorage.setItem("cw_sheet", String(best));
  layoutSheet();
}

let drag = null;
els.handle.addEventListener("pointerdown", (e) => {
  if (!isMobile()) return;
  drag = { y: e.clientY, start: sheetFrac, h: viewH() };
  els.handle.setPointerCapture(e.pointerId);
});
els.handle.addEventListener("pointermove", (e) => {
  if (!drag) return;
  const dy = drag.y - e.clientY;
  sheetFrac = Math.min(0.95, Math.max(0.18, drag.start + dy / drag.h));
  layoutSheet();
});
function endDrag() {
  if (!drag) return;
  drag = null;
  snapSheet(sheetFrac);
}
els.handle.addEventListener("pointerup", endDrag);
els.handle.addEventListener("pointercancel", endDrag);

function panelPad() {
  const panel = els.sheet;
  const r = panel.getBoundingClientRect();
  const w = window.visualViewport ? window.visualViewport.width : window.innerWidth;
  const h = viewH();
  const mobile = isMobile();
  let left = 20;
  let top = 20;
  let right = 20;
  let bottom = 20;
  if (mobile) {
    bottom = Math.ceil(r.height) + 8;
  } else {
    left = Math.ceil(r.width) + 24;
    right = 56;
  }
  if (left + right > w - 100) {
    left = 16;
    right = 16;
  }
  if (top + bottom > h - 100) {
    top = 16;
    bottom = Math.max(16, Math.min(bottom, h - 120));
  }
  return { paddingTopLeft: [left, top], paddingBottomRight: [right, bottom] };
}

function setBanner(text) {
  if (!els.banner) return;
  if (!text) {
    els.banner.hidden = true;
    els.banner.textContent = "";
    return;
  }
  els.banner.hidden = false;
  els.banner.textContent = text;
}

function flyToShip(s) {
  if (s.lat == null || s.lon == null) return;
  try {
    map.invalidateSize();
    const pts = [[s.lat, s.lon]];
    const path = s.path_predicted || [];
    if (s.eligibility !== "already_open" && path.length) {
      pts.push(...path);
      if (s.crossing) pts.push(s.crossing);
    }
    map.fitBounds(pts, { ...panelPad(), maxZoom: 12, animate: false });
  } catch (err) {
    map.setView([s.lat, s.lon], 10);
  }
}

function watchForFix() {
  if (burstTimer) clearInterval(burstTimer);
  let n = 0;
  burstTimer = setInterval(() => {
    n += 1;
    if (!snapUntilFix || n > 40) {
      clearInterval(burstTimer);
      burstTimer = null;
      return;
    }
    refresh().catch(() => {});
  }, 1000);
}

let searchTimer = null;
async function search() {
  const gen = ++searchGen;
  const q = els.q.value.trim();
  const rows = await j(`/api/ships?q=${encodeURIComponent(q)}`);
  if (gen !== searchGen) return;
  els.results.hidden = rows.length === 0;
  els.results.innerHTML = rows.slice(0, 40).map((s) =>
    `<li data-mmsi="${s.mmsi}"><strong>${s.name}</strong><br><span>${s.line} · ${s.mmsi}</span></li>`
  ).join("");
}

let lastPickAt = 0;
function chooseShip(ev) {
  const li = ev.target.closest("li");
  if (!li) return;
  if (Date.now() - lastPickAt < 400) return;
  lastPickAt = Date.now();
  if (ev.type === "pointerdown") {
    ev.preventDefault();
    ev.stopPropagation();
  }
  const name = li.querySelector("strong")?.textContent || "";
  pick(li.dataset.mmsi, name, { arm: userWantsWatch() }).catch(console.error);
}

els.q.addEventListener("input", () => {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(() => search().catch(console.error), 80);
});
els.q.addEventListener("focus", () => {
  search().catch(console.error);
  if (isMobile()) snapSheet(0.92);
});
els.q.addEventListener("keydown", (e) => {
  if (e.key !== "Enter") return;
  const first = els.results.querySelector("li");
  if (!first) return;
  e.preventDefault();
  pick(first.dataset.mmsi, first.querySelector("strong").textContent, { arm: userWantsWatch() }).catch(console.error);
});
els.results.addEventListener("pointerdown", chooseShip);
els.results.addEventListener("click", chooseShip);

function currentShipName() {
  return shipName || (lastState && lastState.name) || "";
}

// An empty box means "use the topic we made for you".
function topicValue() {
  return (els.topic.value || "").trim() || suggestedTopic;
}

function updateNtfyLink() {
  if (!els.ntfyLink) return;
  const t = topicValue();
  els.ntfyLink.href = `https://ntfy.sh/${encodeURIComponent(t)}`;
  els.ntfyLink.textContent = `ntfy.sh/${t}`;
}

function userWantsWatch() {
  return tracking || Boolean((els.topic.value || "").trim());
}

function updateTrackBar() {
  const on = tracking && mmsi;
  els.trackBar.hidden = !on;
  els.form.hidden = on;
  els.q.placeholder = on
    ? "Switch ship — search a name"
    : "Scarlet Lady, Valiant Lady, or MMSI";
  const name = currentShipName();
  els.watchBtn.textContent = name ? `Track ${name}` : "Keep tracking";
  if (on) els.trackLabel.textContent = `Tracking ${name || mmsi} until you cancel`;
}

function dropShipWatch(ship) {
  if (!ship) return Promise.resolve();
  return j(`/api/watches/ship/${encodeURIComponent(ship)}`, { method: "DELETE" });
}

async function startTracking() {
  const gen = viewGen;
  const ship = mmsi;
  const seq = ++trackSeq;
  const topic = topicValue();
  const server = els.server.value;
  if (!ship || !topic) return false;
  await j("/api/watches", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ mmsi: ship, topic, server }),
  });
  const stale = gen !== viewGen || mmsi !== ship;
  if (stale) {
    const superseded = seq !== trackSeq && mmsi === ship;
    const undo = superseded ? Promise.resolve() : dropShipWatch(ship).catch(() => {});
    // The server keeps one ship per topic, so the save may have replaced one.
    undo.then(() => loadWatches()).catch(() => {});
    return false;
  }
  tracking = true;
  localStorage.setItem("cw_tracking", "1");
  localStorage.setItem("cw_topic", topic);
  els.topic.value = topic;
  updateNtfyLink();
  localStorage.setItem("cw_server", server);
  updateTrackBar();
  loadWatches();
  return true;
}

async function pauseTracking() {
  const ship = mmsi;
  viewGen += 1;
  tracking = false;
  localStorage.setItem("cw_tracking", "0");
  updateTrackBar();
  pinNote = true;
  els.note.textContent = "Tracking cancelled. Nothing will ntfy until you keep tracking again.";
  if (ship) {
    try {
      await dropShipWatch(ship);
    } catch (err) {
      els.note.textContent = err.message;
    }
  }
  loadWatches();
}

els.pause.addEventListener("click", () => pauseTracking().catch((err) => {
  els.note.textContent = err.message;
}));

async function pick(next, name, opts = {}) {
  const prev = mmsi;
  const wasTracking = tracking;
  const keep = Boolean(opts.arm);
  const gen = ++viewGen;
  searchGen += 1;
  mmsi = next;
  if (name && name !== next) shipName = name;
  localStorage.setItem("cw_mmsi", mmsi);
  if (shipName) localStorage.setItem("cw_name", shipName);
  const sameShip = prev === next;
  const shown = shipName || name || next;
  els.results.hidden = true;
  if (!(sameShip && document.activeElement === els.q)) {
    els.q.value = shown;
  }
  els.q.blur();
  els.status.textContent = shown;
  els.status.className = "status";
  pinNote = false;
  els.note.textContent = `Loading ${shown}…`;
  els.nextPort.textContent = "";
  els.elig.hidden = true;
  if (els.sheetBody) els.sheetBody.scrollTop = 0;
  snapUntilFix = true;
  layers.pred.setLatLngs([]);
  layers.trail.setLatLngs([]);
  if (layers.ship._map) map.removeLayer(layers.ship);
  if (layers.cross._map) map.removeLayer(layers.cross);
  setBanner(`Locating ${name || shipName || "ship"}…`);
  if (isMobile()) snapSheet(0.5);
  if (keep && wasTracking && prev && prev !== mmsi) dropShipWatch(prev).catch(() => {});
  if (!keep) {
    tracking = false;
    localStorage.setItem("cw_tracking", "0");
  }
  updateTrackBar();
  watchForFix();
  try {
    await refresh();
    if (gen !== viewGen) return;
    if (keep && topicValue()) await startTracking();
  } catch (err) {
    if (gen !== viewGen) return;
    els.note.textContent = err.message || "Could not load that ship yet — retrying.";
  }
}

function setElig(s) {
  const reason = s.watch_reason || "";
  els.elig.hidden = !reason;
  els.elig.className = `elig ${s.eligibility || ""}`;
  els.elig.textContent = reason;
}

function setStats(s) {
    const pathLabel = s.status === "arriving" ? "To pier" : "Along path";
    let speed = s.sog == null ? "—" : `${s.sog.toFixed(1)} kt`;
    if (s.sog != null && s.assume_channel_kt != null && s.sog + 0.8 < s.assume_channel_kt) {
      speed += ` · projected toward ${Math.round(s.assume_channel_kt)} kt`;
      if (s.sea_nm > 0.1 && s.assume_sea_kt != null &&
          Math.abs(s.assume_sea_kt - s.assume_channel_kt) > 0.5) {
        speed += `, then ${Math.round(s.assume_sea_kt)} kt`;
      }
    }
    const tableMin = s.eta_min != null ? s.eta_min : s.eta_after_sailaway_min;
    const tableLabel = s.eta_min != null ? "Tables" : "Tables after sailaway";
    const tableVal = s.eta_local ? `${fmtMin(tableMin)} (${s.eta_local})` : fmtMin(tableMin);
    const rows = [
      ["AIS", s.fix_source === "ais" ? (s.nav_label || "live") : (s.lat == null ? "waiting" : (s.fix_source || "—"))],
      ["Speed", speed],
      ["From land", s.dist_to_land_nm == null ? "—" : `${s.dist_to_land_nm.toFixed(1)} nm`],
      [pathLabel, s.remaining_nm == null ? "—" : `${s.remaining_nm.toFixed(1)} nm`],
      ["Move ETA", s.move_eta_min == null ? (s.move_eta_label ? "window passed" : "—") : fmtMin(s.move_eta_min)],
      [tableLabel, tableVal],
    ];
  els.stats.innerHTML = rows.map(([k, v]) => `<div><dt>${k}</dt><dd>${v}</dd></div>`).join("");
}

async function refresh() {
  const gen = viewGen;
  const requested = mmsi;
  if (!requested) return;
  const s = await j(`/api/state/${encodeURIComponent(requested)}`);
  if (gen !== viewGen || mmsi !== requested) return;
  lastState = s;
  if (s.name && document.activeElement !== els.q && els.results.hidden) {
    shipName = s.name;
    localStorage.setItem("cw_name", s.name);
    els.q.value = s.name;
  }
  const label = s.status_label || "";
  els.status.textContent = s.name && !label.includes(s.name) ? `${s.name} — ${label}` : (label || s.name || "");
  els.status.className = `status ${s.status}`;
  if (!pinNote) {
    const bits = [s.note];
    if (s.move_eta_label && !(s.note || "").includes(s.move_eta_label)) bits.push(s.move_eta_label);
    els.note.textContent = bits.filter(Boolean).join(" ");
  }
  setElig(s);
  setStats(s);
  updateTrackBar();
  if (s.next_port || s.route_name) {
    const port = s.next_port ? `Next port: ${s.next_port}` : "";
    const path = s.route_name ? `Exit path: ${s.route_name}` : "";
    els.nextPort.textContent = [port, path].filter(Boolean).join(" · ");
  } else {
    els.nextPort.textContent = "";
  }

  layers.trail.setLatLngs(s.trail || []);
  layers.pred.setLatLngs(s.path_predicted || []);
  if (s.lat != null && s.lon != null) {
    layers.ship.setLatLng([s.lat, s.lon]);
    layers.ship.bindTooltip(s.name || mmsi, { direction: "top", offset: [0, -12] });
    if (!layers.ship._map) layers.ship.addTo(map);
    setBanner("");
    if (snapUntilFix) {
      requestAnimationFrame(() => flyToShip(s));
      snapUntilFix = false;
      if (burstTimer) {
        clearInterval(burstTimer);
        burstTimer = null;
      }
    }
  } else {
    if (layers.ship._map) map.removeLayer(layers.ship);
    if (snapUntilFix) {
      setBanner(`Locating ${s.name || "ship"}…`);
    }
  }
  if (s.crossing && s.eligibility !== "already_open" && s.lat != null) {
    layers.cross.setLatLng(s.crossing);
    if (!layers.cross._map) {
      layers.cross.addTo(map).bindTooltip(
        `${Number(s.threshold_nm || 3).toFixed(1)} nm / estimated opening`,
        { permanent: false }
      );
    }
  } else if (layers.cross._map) {
    map.removeLayer(layers.cross);
  }
}

async function loadWatches() {
  const rows = await j("/api/watches");
  els.watches.innerHTML = rows.map((w) =>
    `<li data-id="${w.id}" data-mmsi="${w.mmsi}"><span>${w.ship.name}<br><small>${w.topic}</small></span><button class="ghost" type="button">drop</button></li>`
  ).join("") || "<li>None yet.</li>";
}

els.watches.addEventListener("click", async (e) => {
  const btn = e.target.closest("button");
  const li = e.target.closest("li");
  if (!li) return;
  if (btn && li.dataset.id) {
    if (li.dataset.mmsi === mmsi) {
      viewGen += 1;
      tracking = false;
      localStorage.setItem("cw_tracking", "0");
      updateTrackBar();
      pinNote = true;
      els.note.textContent = "Tracking cancelled. Nothing will ntfy until you keep tracking again.";
    }
    await j(`/api/watches/${li.dataset.id}`, { method: "DELETE" });
    loadWatches();
    return;
  }
  if (li.dataset.mmsi) {
    const name = (li.querySelector("span")?.childNodes[0]?.textContent || "").trim();
    pick(li.dataset.mmsi, name, { arm: userWantsWatch() }).catch(console.error);
  }
});

els.form.addEventListener("submit", async (e) => {
  e.preventDefault();
  pinNote = false;
  if (!mmsi) { els.note.textContent = "Pick a ship first."; return; }
  try {
    const saved = await startTracking();
    if (saved) els.note.textContent = "Tracking saved. ntfy when they leave the next pier, even if you close this tab.";
  } catch (err) {
    els.note.textContent = err.message;
  }
});

els.test.addEventListener("click", async () => {
  try {
    await j("/api/ntfy-test", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ topic: topicValue(), server: els.server.value }),
    });
    els.note.textContent = "Test ping sent.";
  } catch (err) {
    els.note.textContent = err.message;
  }
});

async function health() {
  try {
    const h = await j("/health");
    if (!h.has_key) {
      els.ais.textContent = "Live AIS is off (server key missing).";
    } else if (h.ais === "waiting_for_ships") {
      els.ais.textContent = "AIS live — pick a ship to follow.";
    } else if (h.ais === "live") {
      const n = h.cached || 0;
      els.ais.textContent = n
        ? `AIS live — ${n} ships cached.`
        : "AIS live — warming cache.";
    } else {
      els.ais.textContent = `AIS ${h.ais}${h.ais_error ? " — " + h.ais_error : ""}`;
    }
  } catch {
    els.ais.textContent = "";
  }
}

map.whenReady(() => {
  map.invalidateSize();
  layoutSheet();
});
window.addEventListener("resize", () => {
  layoutSheet();
  map.invalidateSize();
});
if (window.visualViewport) {
  window.visualViewport.addEventListener("resize", layoutSheet);
}

els.topic.value = localStorage.getItem("cw_topic") || "";
els.topic.placeholder = suggestedTopic;
els.topic.addEventListener("input", updateNtfyLink);
updateNtfyLink();
if (els.device) {
  els.device.addEventListener("click", async () => {
    const link = `${location.origin}/#id=${OWNER}`;
    try {
      await navigator.clipboard.writeText(link);
      els.note.textContent = "Link copied. Open it on your other phone or computer. Anyone with it can see and change your alerts.";
    } catch {
      els.note.textContent = `Open this on your other device: ${link}`;
    }
  });
}
els.server.value = localStorage.getItem("cw_server") || els.server.value;
if (shipName) els.q.value = shipName;
layoutSheet();
updateTrackBar();
search()
  .then(() => loadWatches())
  .then(() => health())
  .then(async () => {
    if (mmsi) await pick(mmsi, shipName || "", { arm: tracking });
    updateTrackBar();
  })
  .catch(console.error);

setInterval(() => {
  if (mmsi) refresh().catch(() => {});
  loadWatches().catch(() => {});
  health().catch(() => {});
}, 5000);
