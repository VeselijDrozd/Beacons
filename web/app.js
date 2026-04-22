const map = L.map("map").setView([55.75, 37.62], 12);
L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
  attribution: "&copy; OpenStreetMap contributors",
}).addTo(map);

const fileInput = document.getElementById("fileInput");
const loadBtn = document.getElementById("loadBtn");
const saveBtn = document.getElementById("saveBtn");
const downloadBtn = document.getElementById("downloadBtn");
const statusEl = document.getElementById("status");

const activeNameEl = document.getElementById("activeName");
const azimuthEl = document.getElementById("azimuth");
const azimuthNumEl = document.getElementById("azimuthNum");
const forwardEl = document.getElementById("forward");
const backwardEl = document.getElementById("backward");
const sideEl = document.getElementById("side");
const colorEl = document.getElementById("color");
const pointListEl = document.getElementById("pointList");

let state = {
  projectId: null,
  points: [],
  azimuths: {},
  activePointId: null,
  zones: null,
  color: "3F0000FF",
};

const markerLayer = L.layerGroup().addTo(map);
let zoneLayer = null;

function setStatus(text) {
  statusEl.textContent = text;
}

function kmlToHex(kml) {
  if (!kml || kml.length !== 8) return "#ff0000";
  const c = kml.toUpperCase();
  return `#${c.slice(6, 8)}${c.slice(4, 6)}${c.slice(2, 4)}`;
}

function hexToKml(hex) {
  const value = hex.replace("#", "");
  const rr = value.slice(0, 2);
  const gg = value.slice(2, 4);
  const bb = value.slice(4, 6);
  return `3F${bb}${gg}${rr}`.toUpperCase();
}

function refreshPointList() {
  pointListEl.innerHTML = "";
  state.points.forEach((point) => {
    const item = document.createElement("div");
    item.className = `point-item ${point.id === state.activePointId ? "active" : ""}`;
    item.textContent = point.name;
    item.onclick = () => setActivePoint(point.id);
    pointListEl.appendChild(item);
  });
}

function refreshMarkers() {
  markerLayer.clearLayers();
  state.points.forEach((point) => {
    const isActive = point.id === state.activePointId;
    const marker = L.circleMarker([point.lat, point.lon], {
      radius: isActive ? 7 : 5,
      color: isActive ? "#0b5bd3" : "#4d6d9a",
      fillColor: isActive ? "#0b5bd3" : "#ffffff",
      fillOpacity: 1,
      weight: 2,
    });
    marker.on("click", () => setActivePoint(point.id));
    marker.bindTooltip(point.name);
    markerLayer.addLayer(marker);
  });
}

function refreshZones() {
  if (zoneLayer) {
    zoneLayer.remove();
  }
  zoneLayer = L.geoJSON(state.zones, {
    style: (feature) => ({
      color: feature.properties.id === state.activePointId ? "#cc3a3a" : "#7aa6e6",
      weight: feature.properties.id === state.activePointId ? 2 : 1,
      fillColor: kmlToHex(state.color),
      fillOpacity: feature.properties.id === state.activePointId ? 0.35 : 0.1,
    }),
  }).addTo(map);
}

function setActivePoint(pointId) {
  state.activePointId = pointId;
  const az = Number(state.azimuths[pointId] ?? 0);
  azimuthEl.value = az;
  azimuthNumEl.value = az;
  const point = state.points.find((p) => p.id === pointId);
  activeNameEl.textContent = point ? point.name : "-";
  refreshPointList();
  refreshMarkers();
  refreshZones();
}

async function loadProject() {
  const file = fileInput.files[0];
  if (!file) {
    setStatus("Выберите файл .kml");
    return;
  }
  const form = new FormData();
  form.append("file", file);
  setStatus("Загрузка...");
  const res = await fetch("/api/project/load", { method: "POST", body: form });
  if (!res.ok) {
    setStatus("Ошибка загрузки");
    return;
  }
  const data = await res.json();
  state.projectId = data.project_id;
  state.points = data.points;
  state.azimuths = data.azimuths;
  state.zones = data.zones;
  state.color = data.color;

  forwardEl.value = data.forward;
  backwardEl.value = data.backward;
  sideEl.value = data.side;
  colorEl.value = kmlToHex(data.color);

  if (state.points.length > 0) {
    setActivePoint(state.points[0].id);
    const bounds = L.latLngBounds(state.points.map((p) => [p.lat, p.lon]));
    map.fitBounds(bounds.pad(0.2));
  }
  saveBtn.disabled = false;
  downloadBtn.disabled = false;
  setStatus(`Загружено точек: ${state.points.length}`);
}

async function pushUpdate(payload) {
  if (!state.projectId) return;
  const body = { project_id: state.projectId, ...payload };
  const res = await fetch("/api/project/update", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) return;
  const data = await res.json();
  state.zones = data.zones;
  state.azimuths = data.azimuths;
  if (data.color) {
    state.color = data.color;
  }
  refreshZones();
  refreshMarkers();
}

loadBtn.onclick = loadProject;

azimuthEl.oninput = async () => {
  azimuthNumEl.value = azimuthEl.value;
  if (!state.activePointId) return;
  state.azimuths[state.activePointId] = Number(azimuthEl.value);
  await pushUpdate({ active_point_id: state.activePointId, azimuth: Number(azimuthEl.value) });
};

azimuthNumEl.onchange = async () => {
  const value = Math.max(0, Math.min(359, Number(azimuthNumEl.value)));
  azimuthNumEl.value = value;
  azimuthEl.value = value;
  if (!state.activePointId) return;
  state.azimuths[state.activePointId] = value;
  await pushUpdate({ active_point_id: state.activePointId, azimuth: value });
};

forwardEl.onchange = async () => pushUpdate({ forward: Number(forwardEl.value) });
backwardEl.onchange = async () => pushUpdate({ backward: Number(backwardEl.value) });
sideEl.onchange = async () => pushUpdate({ side: Number(sideEl.value) });
colorEl.onchange = async () => {
  state.color = hexToKml(colorEl.value);
  await pushUpdate({ color: state.color });
};

saveBtn.onclick = async () => {
  if (!state.projectId) return;
  setStatus("Сохранение...");
  const res = await fetch("/api/project/save", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ project_id: state.projectId }),
  });
  if (!res.ok) {
    setStatus("Ошибка сохранения");
    return;
  }
  const data = await res.json();
  setStatus(`Сохранено: ${data.filename}`);
};

downloadBtn.onclick = async () => {
  if (!state.projectId) return;
  window.open(`/api/project/download/${state.projectId}`, "_blank");
};
