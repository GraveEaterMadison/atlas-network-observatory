"use strict";

const numberFormat = new Intl.NumberFormat();
const PAGE_SIZE = 50;
const byId = (id) => document.getElementById(id);

function escapeHtml(value) {
  const replacements = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
  return String(value ?? "—").replace(/[&<>"']/g, (character) => replacements[character]);
}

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
      !Array.isArray(snapshot.probes) || !snapshot.probes.length ||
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
  if (summary.probe_count !== snapshot.probes.length) {
    throw new Error("Probe total does not match the published records.");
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

function renderCountries(summary) {
  const countries = (summary.countries || []).slice(0, 15);
  const maximum = Math.max(1, ...countries.map((item) => Number(item.probes) || 0));
  const markup = countries.map((item, index) => {
    const count = Number(item.probes) || 0;
    const width = Math.max(0.5, (count / maximum) * 100);
    return '<div class="country-row">' +
      '<span class="country-rank">' + String(index + 1).padStart(2, "0") + '</span>' +
      '<span class="country-code">' + escapeHtml(item.code) + '</span>' +
      '<span class="country-meter"><span style="width:' + width.toFixed(2) + '%"></span></span>' +
      '<span class="country-value">' + numberFormat.format(count) + '</span></div>';
  }).join("");
  byId("country-bars").innerHTML = markup || '<p class="loading">No country records in this snapshot.</p>';
}

let networkRecords = [];
function renderNetworks(records) {
  const target = byId("asn-rows");
  byId("network-count").textContent = numberFormat.format(records.length) + " RECORDS";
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
      '</td><td><a target="_blank" rel="noopener noreferrer" href="' + escapeHtml(href) + '">RIPEstat ↗</a></td></tr>';
  }).join("");
}

let probeRecords = [];
let filteredProbeRecords = [];
let probePage = 0;

function renderProbePage() {
  const totalPages = Math.max(1, Math.ceil(filteredProbeRecords.length / PAGE_SIZE));
  probePage = Math.min(probePage, totalPages - 1);
  const start = probePage * PAGE_SIZE;
  const visible = filteredProbeRecords.slice(start, start + PAGE_SIZE);
  byId("probe-count").textContent = numberFormat.format(filteredProbeRecords.length) + " MATCHING RECORDS";
  byId("probe-page-label").textContent = "PAGE " + (probePage + 1) + " / " + totalPages;
  byId("probe-prev").disabled = probePage === 0;
  byId("probe-next").disabled = probePage >= totalPages - 1;
  byId("probe-rows").innerHTML = visible.map((probe) => {
    const source = "https://atlas.ripe.net/probes/" + encodeURIComponent(probe.id) + "/";
    return "<tr><td>" + escapeHtml(probe.id) + "</td><td>" + escapeHtml(probe.country || "—") +
      "</td><td>" + (probe.asn_v4 ? "AS" + escapeHtml(probe.asn_v4) : "—") +
      "</td><td>" + (probe.is_anchor === true ? "Yes" : "No") +
      "</td><td>" + escapeHtml(probe.last_connected || "—") +
      '</td><td><a target="_blank" rel="noopener noreferrer" href="' + source + '">ATLAS ↗</a></td></tr>';
  }).join("") || '<tr><td colspan="6" class="loading">No public probes match those filters.</td></tr>';
}

function applyProbeFilters() {
  const query = byId("probe-search").value.trim().toLowerCase();
  const country = byId("probe-country").value;
  filteredProbeRecords = probeRecords.filter((probe) => {
    const matchesCountry = !country || probe.country === country;
    const matchesQuery = !query ||
      String(probe.id).includes(query) ||
      String(probe.asn_v4 || "").toLowerCase().includes(query) ||
      String(probe.asn_v6 || "").toLowerCase().includes(query);
    return matchesCountry && matchesQuery;
  });
  probePage = 0;
  renderProbePage();
}

function exportProbeCsv() {
  const columns = ["id", "country", "asn_v4", "asn_v6", "status", "is_anchor", "last_connected", "source_url"];
  const cell = (value) => '"' + String(value ?? "").replace(/"/g, '""') + '"';
  const lines = [columns.join(",")];
  for (const probe of filteredProbeRecords) lines.push(columns.map((key) => cell(probe[key])).join(","));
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
  byId("probe-search").addEventListener("input", applyProbeFilters);
  countrySelect.addEventListener("change", applyProbeFilters);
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
      loadJson("data/observatory.json"), loadJson("data/history.json")
    ]);
    const legacyQuality = validateShape(snapshot);
    const summary = snapshot.summary;
    byId("probes").textContent = numberFormat.format(summary.probe_count);
    byId("countries").textContent = numberFormat.format(summary.country_count);
    byId("anchors").textContent = numberFormat.format(summary.anchor_count);
    byId("asns").textContent = numberFormat.format(snapshot.asns.length);
    const generated = new Date(snapshot.generated_at);
    const ageHours = (Date.now() - generated.getTime()) / 3600000;
    const freshness = ageHours > 18 ? "STALE · " : ageHours < -1 ? "FUTURE TIMESTAMP · " : "GENERATED ";
    byId("freshness").textContent = freshness + formatDate(snapshot.generated_at).toUpperCase();
    status.textContent = legacyQuality ? "LEGACY DATA" : ageHours > 18 ? "STALE DATA" : "DATA LOADED";

    networkRecords = snapshot.asns.map((item) => {
      const match = (summary.asns || []).find((entry) => Number(entry.asn) === Number(item.asn));
      return { ...item, probes: match ? match.probes : 0 };
    }).sort((a, b) => Number(b.probes) - Number(a.probes));
    probeRecords = snapshot.probes;
    filteredProbeRecords = probeRecords;

    renderCountries(summary);
    renderNetworks(networkRecords);
    renderProbePage();
    renderHistory(history);
    renderProvenance(snapshot, legacyQuality);
    attachControls(snapshot);
  } catch (error) {
    status.textContent = "UNAVAILABLE";
    byId("freshness").textContent = "NO USABLE SNAPSHOT";
    byId("quality-status").textContent = "NOT VERIFIED";
    byId("provenance").textContent =
      "The published observation could not be loaded: " + error.message +
      ". The site does not substitute fabricated values.";
    byId("country-bars").innerHTML = '<p class="loading">No observation available.</p>';
    byId("asn-rows").innerHTML = '<tr><td colspan="5" class="loading">No observation available.</td></tr>';
    byId("probe-rows").innerHTML = '<tr><td colspan="6" class="loading">No observation available.</td></tr>';
    byId("history").innerHTML = '<p class="loading">No history available.</p>';
    byId("probe-count").textContent = "0 MATCHING RECORDS";
    byId("probe-export").disabled = true;
  }
}

boot();
