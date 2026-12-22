let map = null;
let facilityLayer = null;
let hotspotLayer = null;
let authToken = null;

// Escape anything from the server before it is written into markup.
function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, c => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;"
  }[c]));
}

// Every /api/v1 request carries the operator's bearer token. The token lives in memory only.
function authHeaders(extra) {
  const headers = Object.assign({}, extra || {});
  if (authToken) headers["Authorization"] = "Bearer " + authToken;
  return headers;
}

function setLoginStatus(message, isError) {
  const el = document.getElementById("login-status");
  el.textContent = message;
  el.className = isError ? "login-status error" : "login-status";
}

async function signIn(event) {
  event.preventDefault();
  const btn = document.getElementById("login-btn");
  btn.disabled = true;
  try {
    const username = document.getElementById("op-user").value.trim();
    const password = document.getElementById("op-pass").value;
    const res = await fetch("/auth/token", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ username: username, password: password })
    });
    if (res.status === 401) { setLoginStatus("Sign-in failed. Check the username and password.", true); return; }
    if (res.status === 429) { setLoginStatus("Too many failed attempts. Wait a minute and try again.", true); return; }
    if (!res.ok) { setLoginStatus("Sign-in unavailable (HTTP " + res.status + "). Try again shortly.", true); return; }
    const body = await res.json();
    authToken = body.access_token;
    const logoutBtn = document.getElementById("logout-btn");
    if (logoutBtn) logoutBtn.hidden = false;
    document.getElementById("op-pass").value = "";
    setLoginStatus("Signed in as " + username + ".", false);
    await refreshDashboard();
  } catch (err) {
    console.error(err);
    setLoginStatus("Network error while signing in.", true);
  } finally {
    btn.disabled = false;
  }
}

function renderApiError(containerId, res) {
  const message = res.status === 401
    ? "You are not signed in, or your session has expired. Sign in again to continue."
    : "Request failed with HTTP " + res.status + ". Check that the FlareGuard API is running.";
  document.getElementById(containerId).innerHTML = '<p class="error">' + esc(message) + '</p>';
}

function tickClock() {
  document.getElementById("clock").textContent = new Date().toISOString().slice(11, 19) + " UTC";
}

function initMap() {
  const statusEl = document.getElementById("map-status");
  if (typeof L === "undefined") {
    statusEl.textContent = "Map offline: Leaflet did not load";
    return;
  }
  map = L.map("map").setView([20.5937, 78.9629], 5);
  L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
    attribution: "&copy; OpenStreetMap contributors"
  }).addTo(map);
  facilityLayer = L.layerGroup().addTo(map);
  hotspotLayer = L.layerGroup().addTo(map);
  statusEl.textContent = "WGS84 · live";
}

function fillPreset(lat, lon, frp) {
  document.getElementById("lat").value = lat;
  document.getElementById("lon").value = lon;
  document.getElementById("frp").value = frp;
}

async function refreshDashboard() {
  if (!authToken) return;
  try {
    const statsRes = await fetch("/api/v1/stats", { headers: authHeaders() });
    if (statsRes.ok) {
      const s = await statsRes.json();
      document.getElementById("kpi-facilities").textContent = s.facilities_monitored;
      document.getElementById("kpi-events").textContent = s.total_events;
      document.getElementById("kpi-anomalies").textContent = s.confirmed_anomalies;
      document.getElementById("kpi-rate").textContent = s.suppression_rate_pct + "%";
      document.getElementById("kpi-suppressed-sub").textContent = s.suppressed_false_positives + " false alarms suppressed";
    }
  } catch (err) { console.error(err); }

  if (!map) return;
  try {
    const facRes = await fetch("/api/v1/facilities", { headers: authHeaders() });
    if (facRes.ok) {
      const geojson = await facRes.json();
      facilityLayer.clearLayers();
      L.geoJSON(geojson, {
        style: { color: "#f97316", weight: 1.2, fillOpacity: 0.08, dashArray: "4 3" },
        onEachFeature: (feature, layer) => {
          const p = feature.properties;
          layer.bindPopup(
            "<b>" + esc(p.name) + "</b><br/>ID: " + esc(p.id) +
            "<br/>Type: " + esc(p.facility_type) +
            "<br/>Expected flare: " + esc(p.expected_flare_frp_mw) + " MW"
          );
        }
      }).addTo(facilityLayer);
    }
  } catch (err) { console.error(err); }
}

function renderVerificationCard(data) {
  const container = document.getElementById("verify-card-container");
  const cls = data.classification;
  const tone = cls === "CONFIRMED_INDUSTRIAL_ANOMALY" ? "hazard" : cls === "BUFFER_ZONE_WATCH" ? "watch" : "clear";
  const status = data.alert_suppressed ? "Alert suppressed" : "Dispatch active";
  const boundary = data.distance_to_facility_m === null || data.distance_to_facility_m === undefined
    ? "Outside buffer"
    : data.distance_to_facility_m === 0 ? "Inside polygon" : Math.round(data.distance_to_facility_m) + " m";
  const persistence = Number(data.persistence_ratio);
  const z = Number(data.frp_zscore);

  document.getElementById("audit-ts").textContent = new Date().toISOString().slice(11, 19) + " UTC";
  container.innerHTML =
    '<div class="verdict ' + tone + '">' +
      '<div class="verdict-class">' + esc(cls.replace(/_/g, " ").toLowerCase()) + '</div>' +
      '<span class="verdict-status">' + esc(status) + '</span>' +
      '<div class="facts">' +
        '<div class="fact"><div class="fl">Facility</div><div class="fv">' + esc(data.facility_id || "none in zone") + '</div></div>' +
        '<div class="fact"><div class="fl">Boundary</div><div class="fv">' + esc(boundary) + '</div></div>' +
        '<div class="fact"><div class="fl">Persistence · z</div><div class="fv">' +
          (Number.isFinite(persistence) ? (persistence * 100).toFixed(1) + "%" : "n/a") + " · " +
          (Number.isFinite(z) ? z.toFixed(2) : "n/a") + '</div></div>' +
      '</div>' +
      '<p class="rationale">' + esc(data.rationale || "") + '</p>' +
      '<p class="rule-line">Rule ' + esc(data.rule_triggered) + '</p>' +
      '<details><summary>Raw telemetry</summary><pre>' + esc(JSON.stringify(data, null, 2)) + '</pre></details>' +
    '</div>';

  if (data.sop_copilot) renderSopCard(data.sop_copilot);
}

function renderSopCard(data) {
  const container = document.getElementById("sop-card-container");
  const citations = data.citations || [];
  const citationsHtml = citations.map(c =>
    '<div class="citation"><div class="cit-head">' + esc(c.doc_id) + ' · page ' + esc(c.page_number) + ' · ' + esc(c.section_title) + '</div><div class="cit-body">' + esc(c.excerpt) + '…</div></div>'
  ).join("");

  container.innerHTML =
    '<p class="sop-answer">' + esc(data.answer) + '</p>' +
    citationsHtml +
    '<div class="sop-foot">Engine ' + esc(data.model_used) + ' · ' + esc(data.latency_ms) + ' ms · ' + citations.length + ' citations</div>' +
    '<details><summary>Raw protocol JSON</summary><pre>' + esc(JSON.stringify(data, null, 2)) + '</pre></details>';
}

function showError(containerId, message) {
  document.getElementById(containerId).innerHTML = '<p class="error">' + esc(message) + '</p>';
}

async function submitHotspot() {
  const btn = document.getElementById("verify-btn");
  if (!authToken) { renderApiError("verify-card-container", { status: 401 }); return; }
  btn.disabled = true;
  btn.textContent = "Running verification…";
  try {
    const lat = parseFloat(document.getElementById("lat").value);
    const lon = parseFloat(document.getElementById("lon").value);
    const frp = parseFloat(document.getElementById("frp").value);
    const res = await fetch("/api/v1/verify?include_sop=true", {
      method: "POST",
      headers: authHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify({ latitude: lat, longitude: lon, frp_mw: frp, brightness_k: 365.0, confidence: 92, satellite: "VIIRS_SNPP", acquired_at: new Date().toISOString() })
    });
    if (!res.ok) { renderApiError("verify-card-container", res); return; }
    const data = await res.json();
    renderVerificationCard(data);

    const color = data.classification === "CONFIRMED_INDUSTRIAL_ANOMALY" ? "#dc2626" : data.classification === "BUFFER_ZONE_WATCH" ? "#f97316" : "#c9c7bd";
    if (map && hotspotLayer) {
      hotspotLayer.clearLayers();
      L.circleMarker([lat, lon], { radius: 9, color: color, fillColor: color, fillOpacity: 0.85, weight: 2 })
        .addTo(hotspotLayer)
        .bindPopup("<b>" + esc(data.classification) + "</b><br/>Rule: " + esc(data.rule_triggered))
        .openPopup();
      map.setView([lat, lon], 12);
    }
    await refreshDashboard();
  } catch (err) {
    console.error(err);
    showError("verify-card-container", err.message || "Verification failed. Check your connection and try again.");
  } finally {
    btn.disabled = false;
    btn.textContent = "Run verification";
  }
}

async function askSop() {
  const btn = document.getElementById("sop-btn");
  const query = document.getElementById("sop-query").value.trim();
  if (!query) { showError("sop-card-container", "Enter a question about a protocol first."); return; }
  if (!authToken) { renderApiError("sop-card-container", { status: 401 }); return; }
  btn.disabled = true;
  btn.textContent = "Retrieving…";
  try {
    const res = await fetch("/api/v1/sop/query", {
      method: "POST",
      headers: authHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify({ query: query, top_k: 2 })
    });
    if (!res.ok) { renderApiError("sop-card-container", res); return; }
    renderSopCard(await res.json());
  } catch (err) {
    console.error(err);
showError("sop-card-container", err.message || "Protocol lookup failed. Try again.");
} finally {
btn.disabled = false;
btn.textContent = "Ask";
}
}
document.addEventListener("DOMContentLoaded", async () => {
const loginForm = document.getElementById("login-form");
if (loginForm) loginForm.addEventListener("submit", signIn);
document.querySelectorAll(".preset-btn").forEach(btn => {
btn.addEventListener("click", () => {
fillPreset(
parseFloat(btn.dataset.lat),
parseFloat(btn.dataset.lon),
parseFloat(btn.dataset.frp)
);
});
});
const verifyBtn = document.getElementById("verify-btn");
if (verifyBtn) verifyBtn.addEventListener("click", submitHotspot);
const sopBtn = document.getElementById("sop-btn");
if (sopBtn) sopBtn.addEventListener("click", askSop);
document.getElementById("sop-query").value = "What is the evacuation perimeter and foam protocol for a chemical fire?";
tickClock();
setInterval(tickClock, 1000);
initMap();
await refreshDashboard();
});

async function signOut() {
  if (authToken) {
    try {
      await fetch("/auth/logout", { method: "POST", headers: authHeaders() });
    } catch (err) { console.error(err); }
  }
  authToken = null;
  const logoutBtn = document.getElementById("logout-btn");
  if (logoutBtn) logoutBtn.hidden = true;
  setLoginStatus("Signed out. Session token revoked.", false);
}

document.addEventListener("DOMContentLoaded", async () => {
  const loginForm = document.getElementById("login-form");
  if (loginForm) loginForm.addEventListener("submit", signIn);

  const logoutBtn = document.getElementById("logout-btn");
  if (logoutBtn) logoutBtn.addEventListener("click", signOut);

  document.querySelectorAll(".preset-btn").forEach(btn => {
    btn.addEventListener("click", () => {
      fillPreset(
        parseFloat(btn.dataset.lat),
        parseFloat(btn.dataset.lon),
        parseFloat(btn.dataset.frp)
      );
    });
  });

  const verifyBtn = document.getElementById("verify-btn");
  if (verifyBtn) verifyBtn.addEventListener("click", submitHotspot);

  const sopBtn = document.getElementById("sop-btn");
  if (sopBtn) sopBtn.addEventListener("click", askSop);

  document.getElementById("sop-query").value = "What is the evacuation perimeter and foam protocol for a chemical fire?";
  tickClock();
  setInterval(tickClock, 1000);
  initMap();
  await refreshDashboard();
});
