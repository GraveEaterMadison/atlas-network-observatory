import { probeStatusId, probeStatusName, probeCsvRecord } from "./probe-utils.js";
import { drawCensus } from "./census.js";

const numberFormat = new Intl.NumberFormat();
const PAGE_SIZE = 50;
const byId = (id) => document.getElementById(id);

function escapeHtml(value) {
  const replacements = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
  return String(value ?? "—").replace(/[&<>"']/g, (character) => replacements[character]);
}

const when = (value) => typeof value === "number" ? formatDate(value * 1000) : value;

function formatDate(value) {
  if (!value) return "Unknown timestamp";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "Unknown timestamp";
  return new Intl.DateTimeFormat(undefined, {
    year: "numeric", month: "short", day: "2-digit",
    hour: "2-digit", minute: "2-digit", timeZone: "UTC", timeZoneName: "short"
  }).format(date);
}

async function loadJson(path) {
  const response = await fetch(path, { cache: "no-store" });
  if (!response.ok) throw new Error(path + " returned HTTP " + response.status);
  return response.json();
}

function validateShape(snapshot) {
  if (!snapshot || typeof snapshot !== "object" ||
      snapshot.schema_version !== "1.0.0" ||
      !Array.isArray(snapshot.asns) || !snapshot.summary ||
      !Array.isArray(snapshot.summary.countries)) {
    throw new Error("Unsupported or malformed observation schema.");
  }
  if (!snapshot.generated_at || !Number.isFinite(new Date(snapshot.generated_at).getTime())) {
    throw new Error("Snapshot timestamp is missing or invalid.");
  }
  const summary = snapshot.summary;
  for (const key of ["probe_count", "country_count", "anchor_count"]) {
    if (!Number.isSafeInteger(summary[key]) || summary[key] < 0) {
      throw new Error("Snapshot summary contains an invalid " + key + ".");
    }
  }
  if (!Number.isSafeInteger(summary.probe_count) || summary.probe_count < 1) {
    throw new Error("Summary probe total is missing or invalid.");
  }
  const quality = snapshot.quality || {};
  const legacyQuality = quality.pagination_complete === undefined &&
    quality.is_complete_probe_census === true;
  if (quality.public_records_only !== true ||
      quality.coordinates_are_source_obfuscated !== true ||
      (!legacyQuality && (quality.pagination_complete !== true ||
        quality.census_is_snapshot_consistent !== false))) {
    throw new Error("Snapshot provenance or collection-quality flags are missing.");
  }
  return legacyQuality;
}

function pickCountry(code) {
  byId("probe-country").value = code;
  applyProbeFilters();
  loadProbeRecords().then(applyProbeFilters);
  byId("probe-register").scrollIntoView();
}

function renderBlindSpots(summary) {
  const all = summary.countries || [];
  const few = all.filter((c) => c.probes <= 3).sort((a, b) => a.probes - b.probes || a.code.localeCompare(b.code));
  const top = all.slice(0, 5).reduce((sum, c) => sum + c.probes, 0);
  const names = new Intl.DisplayNames(["en"], { type: "region" });
  const name = (code) => { try { return code === "UK" ? "UK (non-standard code in source)" : names.of(code); } catch (_) { return code; } };
  byId("blind-summary").textContent = few.length + " of " + all.length + " countries and territories have three probes or fewer. " +
    "Meanwhile just five countries hold " + Math.round((top / summary.probe_count) * 100) + "% of all connected probes.";
  byId("blind-list").innerHTML = few.map((c) => "<li>" + escapeHtml(name(c.code)) + " <b>" + c.probes + "</b></li>").join("");
}

function renderCountries(summary) {
  const countries = (summary.countries || []).slice(0, 15);
  const maximum = Math.max(1, ...countries.map((item) => Number(item.probes) || 0));
  const markup = countries.map((item, index) => {
    const count = Number(item.probes) || 0;
    const width = Math.max(0.5, (count / maximum) * 100);
    return '<div class="country-row">' +
      '<span class="country-rank">' + (index + 1) + '</span>' +
      '<span class="country-code">' + escapeHtml(item.code) + '</span>' +
      '<span class="country-meter"><span style="width:' + width.toFixed(2) + '%"></span></span>' +
      '<span class="country-value">' + numberFormat.format(count) + '</span></div>';
  }).join("");
  byId("country-bars").innerHTML = markup || '<p class="loading">No country records in this snapshot.</p>';
}

let networkRecords = [];
function renderNetworks(records) {
  const target = byId("asn-rows");
  byId("network-count").textContent = numberFormat.format(records.length) + " records";
  if (!records.length) {
    target.innerHTML = '<tr><td colspan="5" class="loading">No networks match that search.</td></tr>';
    return;
  }
  target.innerHTML = records.map((item) => {
    const announced = item.announced === true ? "Yes" : item.announced === false ? "No" : "Unknown";
    const href = /^https:\/\/(stat\.ripe\.net|atlas\.ripe\.net)\//.test(item.source_url || "")
      ? item.source_url : "https://stat.ripe.net/AS" + encodeURIComponent(item.asn);
    return "<tr><td>AS" + escapeHtml(item.asn) + "</td><td>" + escapeHtml(item.holder) +
      "</td><td>" + numberFormat.format(item.probes || 0) + "</td><td>" + announced +
      '</td><td><a target="_blank" rel="noopener noreferrer" href="' + escapeHtml(href) + '">RIPEstat</a></td></tr>';
  }).join("");
}

let probeRecords = [];
let filteredProbeRecords = [];
let probePage = 0;
let probeLoadPromise = null;
let currentSnapshotHash = null;

function renderProbePage() {
  const totalPages = Math.max(1, Math.ceil(filteredProbeRecords.length / PAGE_SIZE));
  probePage = Math.min(probePage, totalPages - 1);
  const start = probePage * PAGE_SIZE;
  const visible = filteredProbeRecords.slice(start, start + PAGE_SIZE);
  byId("probe-count").textContent = numberFormat.format(filteredProbeRecords.length) + " matching probes";
  byId("probe-page-label").textContent = "Page " + (probePage + 1) + " / " + totalPages;
  byId("probe-prev").disabled = probePage === 0;
  byId("probe-next").disabled = probePage >= totalPages - 1;
  byId("probe-rows").innerHTML = visible.map((probe) => {
    const source = "https://atlas.ripe.net/probes/" + encodeURIComponent(probe.id) + "/";
    return '<tr><td><button class="probe-record-link" type="button" data-probe-id="' + escapeHtml(probe.id) + '">#' + escapeHtml(probe.id) + '</button></td><td>' + escapeHtml(probe.country || "—") +
      "</td><td>" + escapeHtml(probeStatusName(probe.status)) +
      "</td><td>" + (probe.asn_v4 ? "AS" + escapeHtml(probe.asn_v4) : "—") +
      "</td><td>" + (probe.is_anchor === true ? "Yes" : "No") +
      "</td><td>" + escapeHtml(when(probe.last_connected) || "—") +
      '</td><td><a target="_blank" rel="noopener noreferrer" href="' + source + '">Atlas record</a></td></tr>';
  }).join("") || '<tr><td colspan="7" class="loading">No public probes match those filters.</td></tr>';
}

function applyProbeFilters() {
  const query = byId("probe-search").value.trim().toLowerCase();
  const country = byId("probe-country").value;
  const status = byId("probe-status").value;
  const anchor = byId("probe-anchor").value;
  const family = byId("probe-family").value;
  filteredProbeRecords = probeRecords.filter((probe) => {
    const matchesCountry = !country || probe.country === country;
    const matchesStatus = !status || String(probeStatusId(probe.status)) === status;
    const matchesAnchor = !anchor || (anchor === "yes" ? probe.is_anchor === true : probe.is_anchor !== true);
    const has4 = Boolean(probe.asn_v4), has6 = Boolean(probe.asn_v6);
    const matchesFamily = !family || (family === "4" ? has4 : family === "6" ? has6 : has4 && has6);
    const matchesQuery = !query ||
      String(probe.id).includes(query) ||
      String(probe.asn_v4 || "").toLowerCase().includes(query) ||
      String(probe.asn_v6 || "").toLowerCase().includes(query) ||
      String(probe.firmware_version || "").toLowerCase().includes(query);
    return matchesCountry && matchesStatus && matchesAnchor && matchesFamily && matchesQuery;
  });
  probePage = 0;
  renderProbePage();
  updateProbeUrl();
}

function exportProbeCsv() {
  const columns = ["id", "country", "asn_v4", "asn_v6", "status", "status_id", "is_anchor", "last_connected", "source_url"];
  const cell = (value) => '"' + String(value ?? "").replace(/"/g, '""') + '"';
  const lines = [columns.join(",")];
  for (const probe of filteredProbeRecords) { const record = probeCsvRecord(probe); lines.push(columns.map((key) => cell(record[key])).join(",")); }
  const blob = new Blob(["\uFEFF" + lines.join("\r\n")], { type: "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = "atlas-public-probes.csv";
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}

function updateProbeUrl() {
  const params = new URLSearchParams();
  const fields = [["q", "probe-search"], ["country", "probe-country"], ["status", "probe-status"], ["anchor", "probe-anchor"], ["family", "probe-family"]];
  for (const [key, id] of fields) {
    const value = byId(id).value;
    if (value) params.set(key, value);
  }
  const next = location.pathname + (params.size ? "?" + params.toString() : "") + "#probe-register";
  history.replaceState(null, "", next);
}

function restoreProbeUrl() {
  const params = new URLSearchParams(location.search);
  const fields = [["q", "probe-search"], ["country", "probe-country"], ["status", "probe-status"], ["anchor", "probe-anchor"], ["family", "probe-family"]];
  for (const [key, id] of fields) {
    const value = params.get(key);
    if (value !== null && byId(id)) byId(id).value = value;
  }
}

function showProbeDetails(id) {
  const probe = probeRecords.find((item) => String(item.id) === String(id));
  if (!probe) return;
  const rows = [
    ["Probe ID", probe.id], ["Country", probe.country], ["Status", probeStatusName(probe.status)],
    ["Status ID", probeStatusId(probe.status)], ["Status since", probe.status && typeof probe.status === "object" ? probe.status.since : null],
    ["Anchor", probe.is_anchor === true ? "Yes" : "No"], ["IPv4 ASN", probe.asn_v4 ? "AS" + probe.asn_v4 : null],
    ["IPv6 ASN", probe.asn_v6 ? "AS" + probe.asn_v6 : null], ["Firmware", probe.firmware_version],
    ["First connected", when(probe.first_connected)], ["Last connected", when(probe.last_connected)]
  ];
  byId("probe-detail-content").innerHTML = rows.map(([label, value]) =>
    '<div class="probe-detail-row"><span>' + escapeHtml(label) + '</span><strong>' + escapeHtml(value ?? "Not supplied by source") + '</strong></div>'
  ).join("") + '<p class="probe-detail-note">Coordinates are intentionally not displayed. The source provides obfuscated locations; ATLAS does not attempt to refine them.</p>' +
  '<a class="probe-source-link" target="_blank" rel="noopener noreferrer" href="https://atlas.ripe.net/probes/' + encodeURIComponent(probe.id) + '/">Open source record</a>';
  const dialog = byId("probe-detail");
  if (typeof dialog.showModal === "function") dialog.showModal();
  else dialog.setAttribute("open", "");
}

function exportProbeJson() {
  const blob = new Blob([JSON.stringify({schema_version:"1.0.0", exported_at:new Date().toISOString(), filters:{
    query:byId("probe-search").value,country:byId("probe-country").value,status:byId("probe-status").value,
    anchor:byId("probe-anchor").value,family:byId("probe-family").value
  }, records:filteredProbeRecords}, null, 2)], {type:"application/json"});
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url; link.download = "atlas-public-probes.json";
  document.body.appendChild(link); link.click(); link.remove(); URL.revokeObjectURL(url);
}

async function loadProbeRecords() {
  if (probeLoadPromise) return probeLoadPromise;
  probeLoadPromise = (async () => {
    byId("probe-count").textContent = "Loading probe records…";
    try {
      const payload = await loadJson("data/probes.json");
      if (payload.schema_version !== "1.0.0" ||
          payload.snapshot_sha256 !== currentSnapshotHash ||
          !Array.isArray(payload.probes)) {
        throw new Error("Probe file does not match the published summary snapshot.");
      }
      probeRecords = payload.probes;
      filteredProbeRecords = probeRecords;
      applyProbeFilters();
    } catch (error) {
      byId("probe-count").textContent = "Probe data unavailable";
      byId("probe-rows").innerHTML = '<tr><td colspan="7" class="loading">' +
        escapeHtml(error.message) + '</td></tr>';
      byId("probe-export").disabled = true;
      byId("probe-export-json").disabled = true;
    }
  })();
  return probeLoadPromise;
}

function observeProbeSection() {
  const section = byId("probe-register");
  if (!section) return;
  if (typeof IntersectionObserver === "undefined") {
    loadProbeRecords();
    return;
  }
  const observer = new IntersectionObserver((entries) => {
    if (entries.some((entry) => entry.isIntersecting)) {
      observer.disconnect();
      loadProbeRecords();
    }
  }, { rootMargin: "350px 0px" });
  observer.observe(section);
}

function attachControls(snapshot) {
  byId("network-search").addEventListener("input", (event) => {
    const query = event.target.value.trim().toLowerCase();
    renderNetworks(networkRecords.filter((item) =>
      String(item.asn).includes(query) || String(item.holder || "").toLowerCase().includes(query)
    ));
  });
  const countrySelect = byId("probe-country");
  for (const item of snapshot.summary.countries || []) {
    const option = document.createElement("option");
    option.value = item.code;
    option.textContent = item.code + " (" + numberFormat.format(item.probes) + ")";
    countrySelect.appendChild(option);
  }
  restoreProbeUrl();
  for (const id of ["probe-search", "probe-country", "probe-status", "probe-anchor", "probe-family"]) {
    byId(id).addEventListener(id === "probe-search" ? "input" : "change", applyProbeFilters);
  }
  byId("probe-reset").addEventListener("click", () => {
    for (const id of ["probe-search", "probe-country", "probe-status", "probe-anchor", "probe-family"]) byId(id).value = "";
    applyProbeFilters();
  });
  byId("probe-share").addEventListener("click", async () => {
    updateProbeUrl();
    const url = location.href;
    try { await navigator.clipboard.writeText(url); byId("probe-share").textContent = "Link copied"; }
    catch (_) { byId("probe-share").textContent = "Copy blocked"; }
  });
  byId("probe-export-json").addEventListener("click", exportProbeJson);
  byId("probe-rows").addEventListener("click", (event) => {
    const button = event.target.closest("[data-probe-id]");
    if (button) showProbeDetails(button.dataset.probeId);
  });
  byId("probe-detail-close").addEventListener("click", () => byId("probe-detail").close ? byId("probe-detail").close() : byId("probe-detail").removeAttribute("open"));
  byId("probe-prev").addEventListener("click", () => { probePage -= 1; renderProbePage(); });
  byId("probe-next").addEventListener("click", () => { probePage += 1; renderProbePage(); });
  byId("probe-export").addEventListener("click", exportProbeCsv);
}

function renderHistory(history) {
  const items = Array.isArray(history) ? history.slice(-12).reverse() : [];
  byId("history").innerHTML = items.map((item) =>
    '<div class="history-row"><span class="history-date">' + escapeHtml(formatDate(item.generated_at)) +
    '</span><span class="history-count">' + numberFormat.format(item.probe_count || 0) +
    ' <small>probes observed</small></span><span class="history-hash">' +
    escapeHtml((item.sha256 || "").slice(0, 16)) + '…</span></div>'
  ).join("") || '<p class="loading">No changed snapshots have been archived yet.</p>';
}

function renderProvenance(snapshot, legacyQuality) {
  const sources = snapshot.sources || {};
  const atlas = sources.ripe_atlas || {};
  const stat = sources.ripestat || {};
  const quality = snapshot.quality || {};
  const duplicateCount = Number.isInteger(quality.duplicate_probe_records) ? quality.duplicate_probe_records : null;
  const pagination = quality.pagination_complete === true ? "all returned pages consumed" : legacyQuality ? "legacy completeness flag; refresh pending" : "not asserted";
  const consistency = quality.census_is_snapshot_consistent === false ? "live API; not snapshot-isolated" : legacyQuality ? "not recorded in legacy snapshot" : "not recorded";
  byId("provenance").textContent =
    "Generated " + formatDate(snapshot.generated_at) + " · Schema " + snapshot.schema_version +
    " · RIPE Atlas collected " + formatDate(atlas.collected_at) + " (" + (atlas.pages_read ?? "—") + " pages)" +
    " · RIPEstat collected " + formatDate(stat.collected_at) + " (" + (stat.records ?? snapshot.asns.length) + " records)" +
    " · Pagination: " + pagination + " · Consistency: " + consistency +
    " · Duplicate probe rows removed: " + (duplicateCount === null ? "not recorded" : numberFormat.format(duplicateCount)) +
    (legacyQuality ? " · LEGACY DATA: duplicate handling not recorded; refresh required" : "") +
    " · SHA-256 " + (snapshot.sha256 || "not supplied");
  byId("quality-status").textContent = legacyQuality ? "LEGACY SNAPSHOT · REFRESH PENDING" : "SCHEMA & SOURCE FLAGS OK";
}

async function boot() {
  const status = byId("snapshot-status");
  try {
    const [snapshot, history] = await Promise.all([
      loadJson("data/summary.json").catch(() => loadJson("data/observatory.json")),
      loadJson("data/history.json")
    ]);
    const usingFullSnapshotFallback = Array.isArray(snapshot.probes);
    const legacyQuality = validateShape(snapshot);
    const summary = snapshot.summary;
    currentSnapshotHash = snapshot.sha256;
    byId("probes-count").textContent = numberFormat.format(summary.probe_count);
    byId("countries").textContent = numberFormat.format(summary.country_count);
    byId("anchors").textContent = numberFormat.format(summary.anchor_count);
    const generated = new Date(snapshot.generated_at);
    const ageHours = (Date.now() - generated.getTime()) / 3600000;
    const freshness = ageHours > 18 ? "Out of date. Last updated " : ageHours < -1 ? "Timestamp is in the future: " : "Updated ";
    byId("freshness").textContent = freshness + formatDate(snapshot.generated_at) + ".";
    status.textContent = legacyQuality ? "Legacy data" : ageHours > 18 ? "Data is stale" : "Data loaded";

    networkRecords = snapshot.asns.map((item) => {
      const match = (summary.asns || []).find((entry) => Number(entry.asn) === Number(item.asn));
      return { ...item, probes: match ? match.probes : 0 };
    }).sort((a, b) => Number(b.probes) - Number(a.probes));
    if (usingFullSnapshotFallback) {
      probeRecords = Array.isArray(snapshot.probe_states) && snapshot.probe_states.length
        ? snapshot.probe_states : snapshot.probes;
      filteredProbeRecords = probeRecords;
    } else {
      probeRecords = [];
      filteredProbeRecords = [];
    }

    drawCensus(byId("census"), summary.countries, pickCountry);
    renderBlindSpots(summary);
    renderCountries(summary);
    renderNetworks(networkRecords);
    if (usingFullSnapshotFallback) {
      byId("probe-count").textContent = "Probe records ready";
      renderProbePage();
    } else {
      byId("probe-count").textContent = "Records load as you scroll";
      byId("probe-rows").innerHTML = '<tr><td colspan="7" class="loading">Probe records load when this section is near the viewport.</td></tr>';
    }
    renderHistory(history);
    renderProvenance(snapshot, legacyQuality);
    attachControls(snapshot);
    if (usingFullSnapshotFallback) applyProbeFilters();
    else observeProbeSection();
  } catch (error) {
    status.textContent = "UNAVAILABLE";
    byId("freshness").textContent = "NO USABLE SNAPSHOT";
    byId("quality-status").textContent = "NOT VERIFIED";
    byId("provenance").textContent =
      "The published observation could not be loaded: " + error.message +
      ". The site does not substitute fabricated values.";
    byId("country-bars").innerHTML = '<p class="loading">No observation available.</p>';
    byId("asn-rows").innerHTML = '<tr><td colspan="5" class="loading">No observation available.</td></tr>';
    byId("probe-rows").innerHTML = '<tr><td colspan="7" class="loading">No observation available.</td></tr>';
    byId("history").innerHTML = '<p class="loading">No history available.</p>';
    byId("probe-count").textContent = "0 MATCHING RECORDS";
    byId("probe-export").disabled = true;
  }
}

boot();