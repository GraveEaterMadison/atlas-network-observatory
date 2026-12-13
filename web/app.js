const numberFormat = new Intl.NumberFormat();

const byId = (id) => document.getElementById(id);

function escapeHtml(value) {
  const replacements = {
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
  };
  return String(value ?? "—").replace(/[&<>"']/g, (character) => replacements[character]);
}

function formatDate(value) {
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
      '<span class="country-value">' + numberFormat.format(count) + '</span>' +
      '</div>';
  }).join("");
  byId("country-bars").innerHTML = markup || '<p class="loading">No country records in this snapshot.</p>';
}

let networkRecords = [];

function renderNetworks(records) {
  const target = byId("asn-rows");
  const count = byId("network-count");
  count.textContent = numberFormat.format(records.length) + " RECORDS";
  if (!records.length) {
    target.innerHTML = '<tr><td colspan="5" class="loading">No networks match that search.</td></tr>';
    return;
  }
  const markup = records.map((item) => {
    const announced = item.announced === true ? "Yes" :
      item.announced === false ? "No" : "Unknown";
    const href = /^https:\/\/(stat\.ripe\.net|atlas\.ripe\.net)\//.test(item.source_url || "")
      ? item.source_url : "https://stat.ripe.net/AS" + encodeURIComponent(item.asn);
    return "<tr>" +
      "<td>AS" + escapeHtml(item.asn) + "</td>" +
      "<td>" + escapeHtml(item.holder) + "</td>" +
      "<td>" + numberFormat.format(item.probes || 0) + "</td>" +
      "<td>" + announced + "</td>" +
      '<td><a target="_blank" rel="noopener noreferrer" href="' + escapeHtml(href) + '">RIPEstat ↗</a></td>' +
      "</tr>";
  }).join("");
  target.innerHTML = markup;
}

function renderHistory(history) {
  const items = Array.isArray(history) ? history.slice(-12).reverse() : [];
  byId("history").innerHTML = items.map((item) => {
    return '<div class="history-row">' +
      '<span class="history-date">' + escapeHtml(formatDate(item.generated_at)) + '</span>' +
      '<span class="history-count">' + numberFormat.format(item.probe_count || 0) + ' <small>probes observed</small></span>' +
      '<span class="history-hash">' + escapeHtml((item.sha256 || "").slice(0, 16)) + '…</span>' +
      '</div>';
  }).join("") || '<p class="loading">No changed snapshots have been archived yet.</p>';
}

function renderProvenance(snapshot) {
  const sources = snapshot.sources || {};
  const atlas = sources.ripe_atlas || {};
  const stat = sources.ripestat || {};
  const quality = snapshot.quality || {};
  const duplicateCount = Number.isInteger(quality.duplicate_probe_records)
    ? quality.duplicate_probe_records : null;
  const pagination = quality.pagination_complete === true
    ? "all returned pages consumed" : quality.is_complete_probe_census === true
      ? "legacy completeness flag" : "not asserted";
  const consistency = quality.census_is_snapshot_consistent === false
    ? "live API; not snapshot-isolated" : "not recorded";
  const duplicateText = duplicateCount === null ? "not recorded" : numberFormat.format(duplicateCount);
  byId("provenance").textContent =
    "Generated " + formatDate(snapshot.generated_at) +
    " · Schema " + (snapshot.schema_version || "unknown") +
    " · RIPE Atlas collected " + formatDate(atlas.collected_at) +
    " (" + (atlas.pages_read ?? "—") + " pages)" +
    " · RIPEstat collected " + formatDate(stat.collected_at) +
    " (" + (stat.records ?? snapshot.asns?.length ?? "—") + " records)" +
    " · Pagination: " + pagination +
    " · Consistency: " + consistency +
    " · Duplicate probe rows removed: " + duplicateText +
    " · SHA-256 " + (snapshot.sha256 || "not supplied");
  byId("quality-status").textContent =
    quality.public_records_only === true ? "PUBLIC DATA FLAG PRESENT" : "CHECK SOURCE FLAGS";
}

function validateShape(snapshot) {
  if (!snapshot || typeof snapshot !== "object" ||
      snapshot.schema_version !== "1.0.0" ||
      !Array.isArray(snapshot.probes) ||
      !Array.isArray(snapshot.asns) ||
      !snapshot.summary ||
      !Array.isArray(snapshot.summary.countries)) {
    throw new Error("Unsupported or malformed observation schema.");
  }
  if (!snapshot.generated_at || !Number.isFinite(new Date(snapshot.generated_at).getTime())) {
    throw new Error("Snapshot timestamp is missing or invalid.");
  }
}

function attachSearch() {
  const input = byId("network-search");
  input.addEventListener("input", () => {
    const query = input.value.trim().toLowerCase();
    renderNetworks(networkRecords.filter((item) =>
      String(item.asn).includes(query) ||
      String(item.holder || "").toLowerCase().includes(query)
    ));
  });
}

async function boot() {
  const status = byId("snapshot-status");
  try {
    const [snapshot, history] = await Promise.all([
      loadJson("data/observatory.json"),
      loadJson("data/history.json")
    ]);
    validateShape(snapshot);

    const summary = snapshot.summary;
    byId("probes").textContent = numberFormat.format(summary.probe_count);
    byId("countries").textContent = numberFormat.format(summary.country_count);
    byId("anchors").textContent = numberFormat.format(summary.anchor_count);
    byId("asns").textContent = numberFormat.format(snapshot.asns.length);
    byId("freshness").textContent = "GENERATED " + formatDate(snapshot.generated_at).toUpperCase();
    status.textContent = "SNAPSHOT LOADED";
    networkRecords = snapshot.asns.map((item) => {
      const match = (summary.asns || []).find((entry) => Number(entry.asn) === Number(item.asn));
      return { ...item, probes: match ? match.probes : 0 };
    }).sort((a, b) => Number(b.probes) - Number(a.probes));

    renderCountries(summary);
    renderNetworks(networkRecords);
    renderHistory(history);
    renderProvenance(snapshot);
    attachSearch();
  } catch (error) {
    status.textContent = "UNAVAILABLE";
    byId("freshness").textContent = "NO USABLE SNAPSHOT";
    byId("quality-status").textContent = "NOT VERIFIED";
    byId("provenance").textContent =
      "The published observation could not be loaded: " + error.message +
      ". The site does not substitute fabricated values.";
    byId("country-bars").innerHTML = '<p class="loading">No observation available.</p>';
    byId("asn-rows").innerHTML = '<tr><td colspan="5" class="loading">No observation available.</td></tr>';
    byId("history").innerHTML = '<p class="loading">No history available.</p>';
  }
}

boot();
