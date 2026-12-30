// Join by the published listing URL only. A title, a code, and a component
// relationship can help find packages but cannot identify a FEL pressing.
function retailIndex({products, sets, notes}, releases) {
  const regions = new Intl.DisplayNames(["en"], {type: "region"});
  const entries = new Map();
  const byUrl = new Map();
  for (const id of new Set([...Object.keys(products), ...Object.keys(sets)])) {
    const item = {...sets[id], ...products[id], id, product: !!products[id], releases: []};
    item.region = regions.of(item.market === "UK" ? "GB" : item.market);
    item.notes = notes[item.url] || [];
    entries.set(id, item);
    byUrl.set(item.url, item);
  }
  for (const row of releases) {
    if (row.bluray_url) byUrl.get(row.bluray_url)?.releases.push(row.movie_title);
  }
  const compact = value => value.replace(/[\s-]/g, "").toLowerCase();
  for (const item of entries.values()) {
    item.boxes = (item.package_ids || []).map(id => entries.get(id));
    const numbers = [item.identifiers, item.set_identifiers,
      ...Object.values(item.variants || {}), ...item.boxes.map(box => box.identifiers)]
      .filter(Boolean).flatMap(group => Object.values(group));
    item.codes = numbers.map(compact);
    item.hasCatalog = [item.identifiers, item.set_identifiers, ...Object.values(item.variants || {})]
      .some(group => group?.catalog_number);
    item.search = [item.title, item.id, item.market, item.region, item.edition,
      item.listing_date, item.set_title, ...item.releases, ...numbers]
      .filter(Boolean).join("\n").toLowerCase();
  }
  const all = Array.from(entries.values()).sort((a, b) =>
    a.title.localeCompare(b.title, "en") || a.id.localeCompare(b.id));
  function matching(query) {
    const text = query.trim().toLowerCase();
    const code = compact(text);
    return all.filter(item => item.search.includes(text) ||
      (code && item.codes.some(number => number.includes(code))));
  }
  return {all, byUrl, entries, matching};
}

function retailLabel(item) {
  if (item.set_identifiers) return "Set · " + item.set_identifiers.gtin;
  if (item.variants) return "Compare variants";
  if (item.boxes.length) return item.boxes.length === 1 ? "View box set" : item.boxes.length + " box sets";
  if (item.bundle_contents) return "Bundle details";
  const code = item.identifiers?.gtin;
  if (!code) return "Barcode unknown";
  return (item.components ? "Box" : item.market) + " · " + code;
}

if (typeof module !== "undefined") module.exports = {retailIndex, retailLabel};
