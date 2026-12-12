const numberFormat = new Intl.NumberFormat();

function byId(id) {
  return document.getElementById(id);
}

function escapeHtml(value) {
  const replacements = {
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;"
  };
  return String(value ?? "—").replace(/[&<>"']/g, (character) => replacements[character]);
}

async function loadJson(path) {
  const response = await fetch(path, { cache: "no-store" });
  if (!response.ok) {
    throw new Error(path + " returned HTTP " + response.status);
  }
  return response.json();
}

function renderCountries(summary) {
  const countries = (summary.countries || []).slice(0, 20);
  const maximum = Math.max(1, ...countries.map((item) => item.probes));
  const markup = countries.map((item) => {
    const width = Math.max(1, (item.probes / maximum) * 100);
    return '<div class="bar">' +
      '<span>' + escapeHtml(item.code) + '</span>' +
      '<div class="track"><div class="fill" style="width:' + width + '%"></div></div>' +
      '<i>' + numberFormat.format(item.probes) + '</i></div>';
  }).join("");
  byId("country-bars").innerHTML = markup || "No country records.";
}

function renderNetworks(snapshot) {
  const counts = new Map(
    (snapshot.summary.asns || []).map((item) => [Number(item.asn), item.probes])
  );
  const rows = (snapshot.asns || []).map((item) => {
    const count = counts.get(Number(item.asn)) || 0;
    const announced = item.announced === true ? "Yes" :
      item.announced === false ? "No" : "Unknown";
    return "<tr>" +
      "<td>AS" + escapeHtml(item.asn) + "</td>" +
      "<td>" + escapeHtml(item.holder) + "</td>" +
      "<td>" + numberFormat.format(count) + "</td>" +
      "<td>" + announced + "</td>" +
      '<td><a target="_blank" rel="noreferrer" href="' +
      escapeHtml(item.source_url) + '">RIPEstat ↗</a></td></tr>';
  }).join("");
  byId("asn-rows").innerHTML = rows || '<tr><td colspan="5">No ASN records.</td></tr>';
}

function renderHistory(history) {
  const items = Array.isArray(history) ? history.slice(-12).reverse() : [];
  byId("history").innerHTML = items.map((item) => {
    const timestamp = new Date(item.generated_at).toLocaleString();
    return '<div class="historyrow">' + escapeHtml(timestamp) +
      " · " + numberFormat.format(item.probe_count) +
      " probes · " + escapeHtml((item.sha256 || "").slice(0, 16)) + "…</div>";
  }).join("") || "No changed snapshots yet.";
}

function renderProvenance(snapshot) {
  const sources = snapshot.sources;
  byId("provenance").textContent =
    "Schema " + snapshot.schema_version +
    " · RIPE Atlas " + sources.ripe_atlas.collected_at +
    " (" + sources.ripe_atlas.pages_read + " pages)" +
    " · RIPEstat " + sources.ripestat.collected_at +
    " (" + sources.ripestat.records + " ASN records)" +
    " · All pages fetched; live pagination is not snapshot-isolated" +
    " · Duplicate probe records removed: " + snapshot.quality.duplicate_probe_records +
    " · Coordinates remain source-obfuscated.";
}

async function boot() {
  try {
    const results = await Promise.all([
      loadJson("data/observatory.json"),
      loadJson("data/history.json")
    ]);
    const snapshot = results[0];
    const history = results[1];

    if (snapshot.schema_version !== "1.0.0" ||
        !Array.isArray(snapshot.probes) || !snapshot.summary) {
      throw new Error("Unsupported or malformed data schema.");
    }

    const summary = snapshot.summary;
    byId("probes").textContent = numberFormat.format(summary.probe_count);
    byId("countries").textContent = numberFormat.format(summary.country_count);
    byId("anchors").textContent = numberFormat.format(summary.anchor_count);
    byId("asns").textContent = numberFormat.format((snapshot.asns || []).length);
    byId("freshness").textContent =
      "LAST OBSERVED " + new Date(snapshot.generated_at).toLocaleString() +
      " · SHA-256 " + snapshot.sha256.slice(0, 16) + "…";

    renderCountries(summary);
    renderNetworks(snapshot);
    renderHistory(history);
    renderProvenance(snapshot);
  } catch (error) {
    byId("freshness").textContent = "NO VALIDATED SNAPSHOT";
    byId("provenance").textContent =
      "No validated observation is published yet: " + error.message +
      ". ATLAS does not invent or substitute measurements.";
  }
}

boot();
