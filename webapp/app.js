/* Mekong Sand Watch – web app. Data comes from data/data.js (window.SW_DATA),
   produced by pipeline/p07_hotspots.py. No Planet imagery is used here. */
(function () {
  "use strict";
  const D = window.SW_DATA;
  if (!D) { document.body.innerHTML = "<p style='padding:20px'>No data found. Run the pipeline to create webapp/data/data.js.</p>"; return; }

  const $ = (s, el = document) => el.querySelector(s);
  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const fmtDate = (d) => { const [y, m, dd] = d.split("-"); return `${+dd} ${MONTHS[+m - 1]} ${y}`; };
  const fmtShort = (d) => { const [, m, dd] = d.split("-"); return `${+dd} ${MONTHS[+m - 1]}`; };
  const monthKey = (d) => d.slice(0, 7);
  const monthLabel = (k) => { const [y, m] = k.split("-"); return `${MONTHS[+m - 1]} ${y}`; };
  const pct = (x) => `${Math.round(x * 100)}%`;
  const css = (v) => getComputedStyle(document.documentElement).getPropertyValue(v).trim();

  const hotspots = D.hotspots.features.map((f) => ({ ...f.properties, lon: f.geometry.coordinates[0], lat: f.geometry.coordinates[1] }));
  const byId = Object.fromEntries(hotspots.map((h) => [h.id, h]));
  const dates = D.dates;

  const state = { period: "all", reach: "all", hideFixed: false, showDets: false, selected: null };

  /* ---------- period helpers ---------- */
  function periodDates() {
    if (state.period === "all") return dates;
    if (state.period.startsWith("m:")) return dates.filter((d) => monthKey(d) === state.period.slice(2));
    return dates.filter((d) => d === state.period.slice(2));
  }
  function filteredHotspots() {
    const pd = new Set(periodDates());
    return hotspots.filter((h) =>
      (state.reach === "all" || h.reach === state.reach) &&
      !(state.hideFixed && h.possible_fixed_structure) &&
      h.dates_seen.some((d) => pd.has(d)));
  }
  function filteredDetections() {
    const pd = new Set(periodDates());
    const reachOk = (d) => state.reach === "all" || !d.hotspot || (byId[d.hotspot] && byId[d.hotspot].reach === state.reach);
    return D.detections.filter((d) => pd.has(d.date) && reachOk(d));
  }
  const pClass = (p) => (p >= 0.999 ? "p3" : p >= 0.8 ? "p2" : "p1");
  const boatsPerDate = (h) => `${Math.max(1, Math.round(h.mean_boats))} boat${Math.round(h.mean_boats) > 1 ? "s" : ""} a date`;

  // The fixed-structure filter and legend entry only make sense when such places exist
  if (!hotspots.some((h) => h.possible_fixed_structure)) {
    $("#f-fixed-wrap").hidden = true;
    $("#lg-fixed").hidden = true;
  }

  /* ---------- filters ---------- */
  const periodSel = $("#f-period");
  (function buildPeriod() {
    const months = [...new Set(dates.map(monthKey))];
    let html = `<option value="all">Whole dry season (${dates.length} dates)</option><optgroup label="Month">`;
    months.forEach((m) => { html += `<option value="m:${m}">${monthLabel(m)}</option>`; });
    html += `</optgroup><optgroup label="Single image date">`;
    dates.forEach((d) => { html += `<option value="d:${d}">${fmtDate(d)}</option>`; });
    periodSel.innerHTML = html + "</optgroup>";
  })();
  (D.reaches || [...new Set(hotspots.map((h) => h.reach))].sort()).forEach((r) => { $("#f-reach").insertAdjacentHTML("beforeend", `<option value="${esc(r)}">${esc(r)}</option>`); });
  periodSel.addEventListener("change", () => { state.period = periodSel.value; render(); });
  $("#f-reach").addEventListener("change", (e) => { state.reach = e.target.value; render(); });
  $("#f-fixed").addEventListener("change", (e) => { state.hideFixed = e.target.checked; render(); });
  $("#f-dets").addEventListener("change", (e) => { state.showDets = e.target.checked; renderMap(); });

  /* ---------- map ---------- */
  const map = L.map("map", { zoomControl: true, preferCanvas: true });
  const bases = {
    light: L.tileLayer(
      window.matchMedia("(prefers-color-scheme: dark)").matches
        ? "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Base/MapServer/tile/{z}/{y}/{x}"
        : "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Base/MapServer/tile/{z}/{y}/{x}",
      { maxNativeZoom: 16, maxZoom: 19, attribution: "Basemap &copy; Esri, HERE, Garmin, &copy; OpenStreetMap contributors" }),
    satellite: L.tileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}", {
      maxZoom: 19, attribution: "Imagery &copy; Esri, Maxar, Earthstar Geographics (basemap only, not our data)" }),
  };
  let currentBase = "light";
  bases.light.addTo(map);
  const BaseSwitch = L.Control.extend({
    options: { position: "topright" },
    onAdd() {
      const div = L.DomUtil.create("div", "basemap-switch");
      div.innerHTML = `<button data-b="light" class="on">Map</button><button data-b="satellite">Satellite</button>`;
      L.DomEvent.disableClickPropagation(div);
      div.addEventListener("click", (e) => {
        const b = e.target.dataset.b; if (!b || b === currentBase) return;
        map.removeLayer(bases[currentBase]); bases[b].addTo(map); bases[b].bringToBack(); currentBase = b;
        div.querySelectorAll("button").forEach((x) => x.classList.toggle("on", x.dataset.b === b));
      });
      return div;
    },
  });
  map.addControl(new BaseSwitch());

  const river = L.geoJSON(D.river, { style: { color: css("--accent"), weight: 1.5, opacity: 0.6, fill: false, dashArray: "4 4" } }).addTo(map);
  map.fitBounds(river.getBounds(), { padding: [20, 20] });
  const detLayer = L.layerGroup().addTo(map);
  const hsLayer = L.layerGroup().addTo(map);
  const labelLayer = L.layerGroup().addTo(map);
  const markers = {};
  map.attributionControl.setPrefix('<a href="https://leafletjs.com">Leaflet</a>');

  function radius(h) { return 6 + Math.min(10, Math.sqrt(h.mean_boats) * 3); }

  function renderMap() {
    detLayer.clearLayers(); hsLayer.clearLayers();
    if (state.showDets) {
      filteredDetections().forEach((d) => {
        L.circleMarker([d.lat, d.lon], { radius: 2.5, weight: 0, fillColor: css("--det"), fillOpacity: 0.75 })
          .bindTooltip(`<b>Detection, ${fmtDate(d.date)}</b>about ${Math.round(d.length_m)} m long${d.at_bank ? ", at the bank" : ""}${d.hotspot ? `<br>part of ${d.hotspot}` : ""}`, { className: "map-tip" })
          .addTo(detLayer);
      });
    }
    const hs = filteredHotspots();
    // zone outlines first, so the circles sit on top
    hs.forEach((h) => {
      if (!h.zone) return;
      L.geoJSON(h.zone, {
        interactive: false,
        style: { color: css("--" + pClass(h.persistence)), weight: state.selected === h.id ? 2.5 : 1, opacity: state.selected === h.id ? 1 : 0.55, fillOpacity: state.selected === h.id ? 0.22 : 0.06 },
      }).addTo(hsLayer);
    });
    hs.slice().reverse().forEach((h) => {
      const fill = css("--" + pClass(h.persistence));
      const m = L.circleMarker([h.lat, h.lon], {
        radius: radius(h),
        color: h.possible_fixed_structure ? fill : css("--surface-1"),
        weight: 2,
        fillColor: fill,
        fillOpacity: h.possible_fixed_structure ? 0.08 : 0.9,
      });
      m.bindTooltip(`<b>#${h.rank} ${h.id}</b>seen on ${h.n_seen} of ${h.n_clear} clear dates · ${boatsPerDate(h)}`, { className: "map-tip" });
      m.on("click", () => select(h.id));
      m.addTo(hsLayer);
      markers[h.id] = m;
    });
    placeLabels();
  }

  // Rank labels for the top 10, placed in rank order; a label that would
  // overlap one already placed is skipped at this zoom (the list still has it).
  function placeLabels() {
    labelLayer.clearLayers();
    const placed = [];
    filteredHotspots().slice(0, 10).forEach((h) => {
      const r = radius(h);
      const p = map.latLngToContainerPoint([h.lat, h.lon]);
      const box = { x: p.x + r + 3, y: p.y - 9, w: 8 + 7 * String(h.rank).length, h: 18 };
      const hits = placed.some((b) => box.x < b.x + b.w + 2 && box.x + box.w + 2 > b.x && box.y < b.y + b.h && box.y + box.h > b.y);
      if (hits) return;
      placed.push(box);
      L.marker([h.lat, h.lon], {
        interactive: false, keyboard: false,
        icon: L.divIcon({ className: "rank-label", html: String(h.rank), iconSize: null, iconAnchor: [-(r + 3), 9] }),
      }).addTo(labelLayer);
    });
  }
  map.on("zoomend", placeLabels);

  /* ---------- tiles ---------- */
  function renderSummary() {
    const hs = filteredHotspots();
    const dets = filteredDetections();
    const pd = periodDates();
    const n = (v) => `<b>${v.toLocaleString()}</b>`;
    $("#summary").innerHTML =
      `${n(hs.length)} hotspot${hs.length === 1 ? "" : "s"} from ${n(dets.length)} mid-river boat sightings ` +
      `on ${n(pd.length)} image date${pd.length === 1 ? "" : "s"}, across ${n(D.channel_km2)} km² of river.`;
  }

  /* ---------- chart: boats per date (single series, one axis) ---------- */
  const tip = $("#chart-tip");
  const DATE_NOTES = { "2026-02-20": "3 days after Tết (Lunar New Year): fewer boats out" };
  function renderChart() {
    const pd = new Set(periodDates());
    const counts = dates.map((d) => ({
      d, n: D.detections.filter((x) => x.date === d && (state.reach === "all" || (x.hotspot && byId[x.hotspot] && byId[x.hotspot].reach === state.reach))).length,
      clear: (D.per_date[d] || {}).clear_pct,
    }));
    const W = 372, H = 150, ml = 30, mr = 6, mt = 14, mb = 22;
    const max = Math.max(1, ...counts.map((c) => c.n));
    const step = niceStep(max);
    const top = Math.ceil(max / step) * step;
    const iw = W - ml - mr, ih = H - mt - mb;
    const bw = Math.min(26, (iw / counts.length) * 0.6);
    const x = (i) => ml + (iw / counts.length) * (i + 0.5);
    const y = (v) => mt + ih - (v / top) * ih;
    let g = `<g class="grid">`;
    for (let v = 0; v <= top; v += step) g += `<line x1="${ml}" x2="${W - mr}" y1="${y(v)}" y2="${y(v)}"/>`;
    g += `</g><g class="axis">`;
    for (let v = 0; v <= top; v += step) g += `<text x="${ml - 5}" y="${y(v) + 3}" text-anchor="end">${v}</text>`;
    counts.forEach((c, i) => { g += `<text x="${x(i)}" y="${H - 6}" text-anchor="middle">${fmtShort(c.d)}</text>`; });
    g += `</g>`;
    const maxI = counts.reduce((a, c, i) => (c.n > counts[a].n ? i : a), 0);
    counts.forEach((c, i) => {
      const h = Math.max(0, y(0) - y(c.n)), r = Math.min(4, h / 2, bw / 2);
      const x0 = x(i) - bw / 2, y0 = y(c.n);
      const path = h > 0
        ? `M${x0},${y(0)} V${y0 + r} Q${x0},${y0} ${x0 + r},${y0} H${x0 + bw - r} Q${x0 + bw},${y0} ${x0 + bw},${y0 + r} V${y(0)} Z`
        : "";
      g += `<path class="bar${pd.has(c.d) ? "" : " dim"}" d="${path}"/>`;
      if (i === maxI || state.period === "d:" + c.d) g += `<text class="val" x="${x(i)}" y="${y0 - 4}" text-anchor="middle">${c.n}</text>`;
      g += `<rect class="hit" data-i="${i}" x="${ml + (iw / counts.length) * i}" y="${mt}" width="${iw / counts.length}" height="${ih}"/>`;
    });
    const el = $("#chart");
    el.innerHTML = `<svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="xMidYMid meet">${g}</svg>`;
    el.querySelectorAll(".hit").forEach((r) => {
      const c = counts[+r.dataset.i];
      r.addEventListener("mouseenter", () => {
        const pdI = (D.per_date[c.d] || {});
        tip.innerHTML = `<b>${fmtDate(c.d)}</b>${c.n} boats mid-river<br>${pdI.detections != null ? pdI.detections - pdI.mid_river : "–"} more at the bank (not counted)<br>river clear: ${c.clear ?? "–"}%${DATE_NOTES[c.d] ? `<br><i>${DATE_NOTES[c.d]}</i>` : ""}`;
        tip.hidden = false;
        const box = el.getBoundingClientRect(), rb = r.getBoundingClientRect(), card = el.parentElement.getBoundingClientRect();
        tip.style.left = Math.min(card.width - 150, rb.left - card.left + rb.width / 2 - 70) + "px";
        tip.style.top = box.top - card.top - 6 + "px";
      });
      r.addEventListener("mouseleave", () => { tip.hidden = true; });
      r.addEventListener("click", () => { state.period = "d:" + c.d; periodSel.value = state.period; render(); });
    });
    $("#chart-table").innerHTML = `<tr><th>Date</th><th>Boats mid-river</th><th>At bank (not counted)</th><th>River clear</th></tr>` +
      counts.map((c) => { const p = D.per_date[c.d] || {}; return `<tr><td>${fmtDate(c.d)}</td><td>${c.n}</td><td>${p.detections != null ? p.detections - p.mid_river : "–"}</td><td>${c.clear ?? "–"}%</td></tr>`; }).join("");
  }
  function niceStep(max) {
    const raw = max / 4, p = Math.pow(10, Math.floor(Math.log10(raw))), n = raw / p;
    return (n <= 1 ? 1 : n <= 2 ? 2 : n <= 5 ? 5 : 10) * p;
  }
  $("#chart-table-toggle").addEventListener("click", (e) => {
    const t = $("#chart-table"); t.hidden = !t.hidden; e.target.setAttribute("aria-expanded", String(!t.hidden));
    e.target.textContent = t.hidden ? "Table" : "Hide table";
  });

  /* ---------- list ---------- */
  function renderList() {
    const hs = filteredHotspots();
    const pd = new Set(periodDates());
    $("#list-count").textContent = `${hs.length} of ${hotspots.length}`;
    if (!hs.length) { $("#list").innerHTML = `<li class="empty">No hotspots match these filters.</li>`; return; }
    $("#list").innerHTML = hs.map((h) => {
      const inPeriod = h.dates_seen.filter((d) => pd.has(d)).length;
      const sub = state.period === "all"
        ? `${h.reach} · seen ${h.n_seen} of ${h.n_clear} clear dates`
        : `${h.reach} · seen on ${inPeriod} date${inPeriod === 1 ? "" : "s"} in this period`;
      return `<li><button class="hs-item${state.selected === h.id ? " active" : ""}" data-id="${h.id}">
        <span class="rank"><i class="sw ${h.possible_fixed_structure ? "ring" : pClass(h.persistence)}"></i>${h.rank}</span>
        <span class="hs-main"><span class="t">${h.id}${h.possible_fixed_structure ? " · possible fixed structure" : ""}</span><span class="s">${esc(sub)}</span></span>
        <span class="hs-right"><span>${boatsPerDate(h)}</span><span class="pbar" title="Seen on ${pct(h.persistence)} of clear dates"><i style="width:${pct(h.persistence)}"></i></span></span>
      </button></li>`;
    }).join("");
    $("#list").querySelectorAll(".hs-item").forEach((b) => b.addEventListener("click", () => select(b.dataset.id)));
  }

  /* ---------- detail ---------- */
  function select(id) {
    state.selected = id;
    renderMap();
    const h = byId[id];
    const m = markers[id];
    map.flyTo([h.lat, h.lon], Math.max(map.getZoom(), 15), { duration: 0.6 });
    if (m) m.openTooltip();
    renderDetail(h);
    renderList();
  }
  function renderDetail(h) {
    const seen = new Set(h.dates_seen), clear = new Set(h.dates_clear);
    const tl = dates.map((d) => {
      const cls = seen.has(d) ? "seen" : clear.has(d) ? "none" : "cloudy";
      const n = seen.has(d) ? h.boats_per_date[d] : "";
      const label = seen.has(d) ? `${n} boat${n === 1 ? "" : "s"}` : clear.has(d) ? "clear, no boats" : "cloud or no image";
      return `<div class="tl" title="${fmtDate(d)}: ${label}"><span class="dot ${cls}">${n}</span>${fmtShort(d)}</div>`;
    }).join("");
    const gmaps = `https://www.google.com/maps/@${h.lat},${h.lon},500m/data=!3m1!1e3`;
    const cop = `https://browser.dataspace.copernicus.eu/?zoom=15&lat=${h.lat}&lng=${h.lon}`;
    const el = $("#detail");
    el.innerHTML = `
      <button class="btn back" id="back"><svg viewBox="0 0 16 16" aria-hidden="true"><path d="M10 3 5 8l5 5" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>All hotspots</button>
      <div><span class="muted">Rank ${h.rank} of ${hotspots.length} · ${h.reach}</span><h2>${h.id}</h2></div>
      <div class="card"><h3>Why it was flagged</h3><p class="why">${esc(h.why)}</p>
        <div class="badges"><span class="badge">score ${h.score}</span><span class="badge">${h.density_x}× average boat density</span>${(h.near || []).length ? '<span class="badge">near the Vinh Xuong border checkpoint</span>' : ""}${h.possible_fixed_structure ? '<span class="badge">possible fixed structure</span>' : ""}</div></div>
      <div class="card"><h3>Every image date</h3><div class="timeline">${tl}</div>
        <div class="tl-legend"><span><i style="background:var(--p2)"></i>boats seen (number)</span><span><i style="border:2px solid var(--line)"></i>clear, no boats</span><span><i style="background:repeating-linear-gradient(45deg,var(--cloud) 0 3px,transparent 3px 6px);border:1px solid var(--cloud)"></i>cloud / no image</span></div></div>
      <div class="card"><h3>Facts</h3><dl class="facts">
        <dt>Location</dt><dd>${h.lat.toFixed(5)}, ${h.lon.toFixed(5)}</dd>
        <dt>Seen</dt><dd>${h.n_seen} of ${h.n_clear} clear dates (${pct(h.persistence)})</dd>
        <dt>Boats per date</dt><dd>${h.mean_boats} on average, up to ${h.max_boats}</dd>
        <dt>Typical object</dt><dd>${h.median_length_m} m long, ${h.median_area_m2.toLocaleString()} m²</dd>
        <dt>Zone size</dt><dd>${h.zone_km2} km² (${h.cells} cell${h.cells === 1 ? "" : "s"} of ${P.cell_m} × ${P.cell_m} m)</dd>
        <dt>Boat density</dt><dd>${h.density_x}× the average for this river</dd></dl></div>
      <div class="card"><h3>Look for yourself</h3><div class="links">
        <a class="btn" href="${gmaps}" target="_blank" rel="noopener">Google Maps satellite</a>
        <a class="btn" href="${cop}" target="_blank" rel="noopener">Copernicus Browser (Sentinel-2)</a></div>
        <p class="note">Our detections come from 3 m PlanetScope images. Those images can't be published under Planet's licence, so the links above open free public imagery of the same spot (taken on other dates).</p></div>
      <p class="note">A hotspot shows where boats keep gathering. It does not prove mining or measure sand volumes.</p>`;
    el.hidden = false;
    el.scrollTop = 0;
    $(".side").classList.add("detail-open");   // on small screens the detail replaces the list
    if (window.matchMedia("(max-width: 860px)").matches) el.scrollIntoView({ block: "start" });
    $("#back").addEventListener("click", () => {
      el.hidden = true; state.selected = null;
      $(".side").classList.remove("detail-open");
      renderList(); renderMap();
    });
    $("#back").focus({ preventScroll: true });
  }

  /* ---------- data tab ---------- */
  function download(name, text, type) {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([text], { type }));
    a.download = name; document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  }
  const csvCell = (v) => { const s = Array.isArray(v) ? v.join(";") : String(v ?? ""); return /[",\n;]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s; };
  const hsCols = ["id", "rank", "lat", "lon", "reach", "cells", "zone_km2", "n_seen", "n_clear", "persistence", "mean_boats", "max_boats", "density_x", "median_length_m", "median_area_m2", "possible_fixed_structure", "score", "dates_seen", "why"];
  $("#dl-geojson").addEventListener("click", () => download("mekong_sandwatch_hotspots.geojson", JSON.stringify(D.hotspots, null, 1), "application/geo+json"));
  $("#dl-csv").addEventListener("click", () => download("mekong_sandwatch_hotspots.csv",
    [hsCols.join(",")].concat(hotspots.map((h) => hsCols.map((c) => csvCell(h[c])).join(","))).join("\n"), "text/csv"));
  $("#dl-dets").addEventListener("click", () => {
    const cols = ["id", "date", "lat", "lon", "length_m", "area_m2", "at_bank", "hotspot"];
    download("mekong_sandwatch_detections.csv", [cols.join(",")].concat(D.detections.map((d) => cols.map((c) => csvCell(d[c])).join(","))).join("\n"), "text/csv");
  });
  $("#dates-table").innerHTML = `<tr><th>Date</th><th>River clear</th><th>Boats mid-river</th><th>At bank (not counted)</th></tr>` +
    dates.map((d) => { const p = D.per_date[d] || {}; return `<tr><td>${fmtDate(d)}</td><td>${p.clear_pct ?? "–"}%</td><td>${p.mid_river ?? "–"}</td><td>${p.detections != null ? p.detections - p.mid_river : "–"}</td></tr>`; }).join("");
  $("#hs-table").innerHTML = `<tr><th>Rank</th><th>ID</th><th>River</th><th>Seen</th><th>Boats/visit</th><th>Density</th><th>Zone</th><th>Lat, lon</th><th>Note</th></tr>` +
    hotspots.map((h) => `<tr><td>${h.rank}</td><td>${h.id}</td><td>${h.reach}</td><td>${h.n_seen}/${h.n_clear}</td><td>${h.mean_boats}</td><td>${h.density_x}×</td><td>${h.zone_km2} km²</td><td>${h.lat.toFixed(4)}, ${h.lon.toFixed(4)}</td><td>${[h.possible_fixed_structure ? "possible fixed structure" : "", (h.near || []).length ? "near border checkpoint" : ""].filter(Boolean).join("; ")}</td></tr>`).join("");

  /* ---------- about tab ---------- */
  const P = D.params;
  const rv = D.review;
  $("#about").innerHTML = `
    <h2>How this map is made</h2>
    <p>Sand mining in the Mekong is linked to riverbank collapse and a sinking delta, and it is hard to watch from the ground. Barges and dredgers that keep returning to the same place are a visible sign of it. This map shows where that happens on the Tien and Hau rivers around Tan Chau (An Giang, Vietnam), from satellite images.</p>
    <h3>Steps</h3>
    <ol>
      <li><b>River area.</b> River outline from OpenStreetMap plus a 75 m margin for boats moored at the bank (${D.channel_km2} km² of channel watched).</li>
      <li><b>Images.</b> ${dates.length} clear dry-season dates (${fmtDate(dates[0])} to ${fmtDate(dates[dates.length - 1])}) of 3 m PlanetScope surface reflectance, harmonized to Sentinel-2.</li>
      <li><b>Clean-up.</b> Cloud, haze and shadow removed with Planet's UDM2 mask; all dates put on one 3 m grid and lined up with each other. An extra check removes small white clouds the mask missed, and the strip where their shadows fall (worked out from the sun's direction).</li>
      <li><b>Water.</b> Water index NDWI = (green − near-infrared) / (green + near-infrared). Pixels that are water on most dates form the river channel.</li>
      <li><b>Boats.</b> Inside the channel, each pixel is compared with the open water around it (within about 150 m, leaving other boats out of that average). A patch of at least 90 m² that is much brighter than that water, or has a much lower water index (NDWI), counts as a detection. The outer 12 m of the river is skipped, and objects within 30 m of the bank are left out of the counts, because there moored boats and bank edges look alike at 3 m.</li>
      <li><b>Hotspots.</b> The river is split into ${P.cell_m} × ${P.cell_m} m cells. A cell is a hotspot cell if boats were in it on at least ${Math.round(P.min_persistence * 100)}% of the dates it was cloud-free (and at least ${P.min_dates} dates), with on average at least ${P.density_x} times as many boats as a typical cell of this river (${P.background_per_cell} boats per date). The density rule keeps busy shipping lanes, where boats only pass through, from counting. Touching hotspot cells form a zone; large zones are split at their busiest points. Zones are ranked by how often boats are there and how many.</li>
    </ol>
    ${rv ? `<h3>How accurate is it?</h3><p>${esc(rv.summary)}</p>` : ""}
    <h3>Limits</h3>
    <ul>
      <li>A hotspot shows where boats keep gathering. It does not prove mining, measure sand volumes, or show that boats caused erosion.</li>
      <li>The map is not live. Planet images reach us about 30 days after they are taken, and only cloud-free days are usable.</li>
      <li>${dates.length} dates show where boats keep coming back. Any visit between two image dates is missed.</li>
      <li>Ferries, fishing boats and houseboats also count as boats. Places with the same size and position every time are flagged as possible fixed structures.</li>
      <li>Very small boats (under ~15 m) are hard to see at 3 m pixels. Boats moored within 30 m of the bank are not counted, so busy waterfronts and loading berths are under-represented. Dark-hulled boats that look darker than the water are also missed, because at 3 m they look like cloud shadows and current lines.</li>
      <li>20 Feb 2026 was three days after Tết (Lunar New Year), and far fewer boats were out than on the other dates.</li>
      <li>Not every gathering is mining. ${hotspots.filter((h) => (h.near || []).length).length} of the ${hotspots.length} hotspots are within 3.5 km of the Vinh Xuong river border checkpoint (Cambodian border), where cargo boats wait for clearance and a car ferry crosses. Those hotspots carry a note. The Hau River near Chau Doc also has floating fish-farm villages.</li>
      <li>The study area covers the Tien River from the Cambodian border reach down to Tan Chau town, and the Hau River north of Chau Doc. The wide Tien reach east of Tan Chau (towards Hong Ngu) is not included yet.</li>
    </ul>
    <h3>Data and licence</h3>
    <p>Imagery: PlanetScope © Planet Labs PBC, used under the Education and Research programme. Raw images are not published; only derived positions and counts are. River outline: © OpenStreetMap contributors (ODbL). Basemaps: Esri gray canvas and Esri World Imagery.</p>
    <p class="muted">Data generated ${esc(D.generated)}. Global Software Engineering 2026, Team B.</p>`;

  /* ---------- tabs ---------- */
  document.querySelectorAll(".tabs button").forEach((b) => b.addEventListener("click", () => {
    document.querySelectorAll(".tabs button").forEach((x) => x.setAttribute("aria-selected", String(x === b)));
    document.querySelectorAll(".tab-panel").forEach((p) => { p.hidden = p.id !== "tab-" + b.dataset.tab; });
    if (b.dataset.tab === "map") setTimeout(() => map.invalidateSize(), 0);
  }));

  function render() { renderSummary(); renderChart(); renderList(); renderMap(); }
  render();
})();









