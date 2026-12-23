"use strict";
// Camera names and links come from outside sources: always set them as text, never as HTML.
const $ = id => document.getElementById(id);
const STATUSES = ["online", "stale", "offline", "unknown"];
const LABELS = { online: "Online", stale: "Stale", offline: "Offline", unknown: "Not reported" };
const COLOURS = { online: "#1b8a5a", stale: "#c98500", offline: "#b83a3a", unknown: "#64748b" };
const MAX_RESULTS = 50;
const METRES_PER_MILE = 1609.344;
const regions = new Intl.DisplayNames(["en"], { type: "region" });

const map = L.map("map", { preferCanvas: true, worldCopyJump: true, minZoom: 1, zoomSnap: 0.5 }).setView([30, 0], 2);
L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
  maxZoom: 19,
  attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
}).addTo(map);

const clusters = L.markerClusterGroup({
  chunkedLoading: true, showCoverageOnHover: false, maxClusterRadius: 55,
  iconCreateFunction(cluster) {
    const n = cluster.getChildCount();
    const size = n < 100 ? 32 : n < 1000 ? 40 : 48;
    return L.divIcon({ html: String(n), className: "cluster", iconSize: [size, size] });
  },
}).addTo(map);

let cameras = [];
let area = null; // { centre, metres, circle }
let picking = false;

function el(tag, text, className) {
  const node = document.createElement(tag);
  if (text != null) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function link(url, text) {
  const a = el("a", text);
  a.href = url; a.target = "_blank"; a.rel = "noopener";
  return a;
}

const statusOf = value => (STATUSES.includes(value) ? value : "unknown");
const countryName = code => { try { return regions.of(code); } catch { return code; } };

function popup(cam) {
  const box = el("div");
  box.append(el("h3", cam.name));
  const state = el("p", null, "state");
  state.append(el("span", null, `dot ${cam.status}`), LABELS[cam.status]);
  box.append(state);
  if (cam.location) box.append(el("p", cam.location));
  const more = el("p", "Loading details…");
  box.append(more);
  fetch(`/cameras/${encodeURIComponent(cam.id)}`)
    .then(r => (r.ok ? r.json() : Promise.reject(new Error(r.status))))
    .then(d => {
      const url = d.view_url || d.extra.official_agency_url || (d.source_name === cam.source && !d.source_url.includes("#") ? d.source_url : null);
      more.replaceChildren(url && url.startsWith("https://") ? link(url, "Open the agency's camera view") : "No public view link listed.");
      if (d.last_checked) more.after(el("p", `Status recorded ${new Date(d.last_checked).toLocaleString()}`));
      box.append(el("p", [d.source_name, d.extra.attribution].filter(Boolean).join(". "), "credit"));
      if (cam.marker.isPopupOpen()) cam.marker.getPopup().update();
    })
    .catch(() => { more.textContent = "Details could not be loaded. Close this and try again."; });
  return box;
}

function matches(cam, words, checked) {
  return (!$("source").value || cam.source === $("source").value)
    && (!$("country").value || cam.country === $("country").value)
    && (!$("category").value || cam.category === $("category").value)
    && checked.has(cam.status)
    && words.every(w => cam.text.includes(w));
}

function showCamera(cam) {
  clusters.zoomToShowLayer(cam.marker, () => cam.marker.openPopup());
}

function render() {
  const words = $("q").value.toLowerCase().split(/\s+/).filter(Boolean);
  const checked = new Set([...document.querySelectorAll("#statuses input:checked")].map(x => x.value));
  let shown = cameras.filter(cam => matches(cam, words, checked));
  if (area) {
    for (const cam of shown) cam.metres = area.centre.distanceTo(cam.marker.getLatLng());
    shown = shown.filter(cam => cam.metres <= area.metres).sort((a, b) => a.metres - b.metres);
  }
  clusters.clearLayers();
  clusters.addLayers(shown.map(cam => cam.marker));
  $("summary").textContent = cameras.length
    ? `Showing ${shown.length.toLocaleString()} of ${cameras.length.toLocaleString()} cameras`
    : "No cameras yet. The first discovery run takes a few minutes; reload this page after it finishes.";

  const list = area || words.length ? shown.slice(0, MAX_RESULTS) : [];
  $("results").replaceChildren(...list.map(cam => {
    const item = el("li"), button = el("button");
    button.type = "button";
    button.append(el("span", null, `dot ${cam.status}`), el("span", cam.name, "name"));
    if (area) button.append(el("span", `${(cam.metres / METRES_PER_MILE).toFixed(1)} mi`, "far"));
    button.addEventListener("click", () => showCamera(cam));
    item.append(button);
    return item;
  }));
  if (!picking) {
    $("hint").textContent = shown.length > MAX_RESULTS && list.length ? `Listing the first ${MAX_RESULTS}.` : "";
  }
}

function setPicking(on) {
  picking = on;
  $("map").classList.toggle("picking", on);
  $("near").setAttribute("aria-pressed", String(on));
  $("near").textContent = on ? "Cancel" : area ? "Clear area" : "Search an area";
  $("hint").textContent = on ? "Click the map to set the centre." : "";
}

function radiusMetres() {
  const miles = Number($("miles").value);
  return Math.min(12450, Math.max(1, Number.isFinite(miles) ? miles : 25)) * METRES_PER_MILE;
}

function setArea(centre) {
  if (area) area.circle.remove();
  area = null;
  if (centre) {
    const metres = radiusMetres();
    const circle = L.circle(centre, { radius: metres, color: "#0b5c74", weight: 2, fillOpacity: 0.06, interactive: false }).addTo(map);
    area = { centre, metres, circle };
    map.fitBounds(circle.getBounds(), { maxZoom: 14 });
  }
  setPicking(false);
  render();
}

$("near").addEventListener("click", () => {
  if (picking) setPicking(false);
  else if (area) setArea(null);
  else setPicking(true);
});
map.on("click", e => { if (picking) setArea(e.latlng.wrap()); });
$("miles").addEventListener("change", () => { if (area) setArea(area.centre); });
let timer;
$("q").addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(render, 250); });
for (const id of ["source", "country", "category"]) $(id).addEventListener("change", render);
$("toggle").addEventListener("click", () => {
  const closed = $("panel").classList.toggle("closed");
  $("toggle").textContent = closed ? "Show" : "Hide";
  $("toggle").setAttribute("aria-expanded", String(!closed));
  map.invalidateSize();
});

function fillSelect(id, values, label = x => x) {
  const options = [...new Set(values.filter(Boolean))].map(v => [label(v), v]).sort((a, b) => a[0].localeCompare(b[0]));
  for (const [text, value] of options) $(id).add(new Option(text, value));
}

async function getJson(url) {
  const r = await fetch(url);
  if (!r.ok) throw new Error(`${url}: ${r.status}`);
  return r.json();
}

async function start() {
  const [geo, sources] = await Promise.all([getJson("/map/cameras"), getJson("/sources")]);
  cameras = geo.features.map(f => {
    const [lon, lat] = f.geometry.coordinates;
    const cam = { id: f.id, ...f.properties, status: statusOf(f.properties.status) };
    cam.text = `${cam.name} ${cam.location || ""}`.toLowerCase();
    cam.marker = L.circleMarker([lat, lon], { radius: 7, weight: 2, color: "#fff", fillColor: COLOURS[cam.status], fillOpacity: 1 });
    cam.marker.bindPopup(() => popup(cam), { minWidth: 220, maxWidth: 300 });
    return cam;
  });
  fillSelect("source", cameras.map(c => c.source));
  fillSelect("country", cameras.map(c => c.country), countryName);
  fillSelect("category", cameras.map(c => c.category), c => c[0].toUpperCase() + c.slice(1));
  for (const s of STATUSES) {
    const row = el("label"), box = el("input");
    box.type = "checkbox"; box.value = s; box.checked = true;
    box.addEventListener("change", render);
    row.append(box, el("span", null, `dot ${s}`), LABELS[s],
      el("span", cameras.filter(c => c.status === s).length.toLocaleString()));
    $("statuses").append(row);
  }
  $("credits").replaceChildren(...sources.map(s => {
    const item = el("li");
    item.append(s.credit_url ? link(s.credit_url, s.name) : s.name, ` (${s.cameras.toLocaleString()})`);
    return item;
  }));
  render();
  if (cameras.length) map.fitBounds(L.latLngBounds(cameras.map(c => c.marker.getLatLng())), { padding: [30, 30] });
}

start().catch(err => {
  console.error(err);
  $("summary").textContent = "The camera list could not be loaded. Check that the app is running, then reload.";
});
