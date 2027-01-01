const retail = (() => {
  const index = retailIndex(JSON.parse(document.getElementById("retail-data").textContent), data);
  const $ = id => document.getElementById("retail-" + id);
  const dialog = document.getElementById("retail");
  const content = $("content");
  const search = $("search");
  const kind = $("kind");
  const market = $("market");
  const esc = escapeHtml;
  const format = n => n.toLocaleString("en");
  const history = [];
  const types = {
    "All listings": () => true,
    "Products": item => item.product,
    "With catalog number": item => item.hasCatalog,
    "Box sets": item => item.components,
    "Box components": item => item.package_ids,
    "Shared codes": item => item.set_identifiers,
    "Variants & bundles": item => item.variants || item.bundle_contents,
    "Check packaging": item => item.check_packaging,
    "Unresolved": item => item.barcode_status === "unresolved",
    "FEL catalog links": item => item.releases.length,
    "Reference only": item => !item.releases.length,
  };
  const basis = {
    back_cover: "Back artwork confirms the code.",
    retailer_match: "Retailer listing matched the product and market.",
    retailer_link: "Code from a retailer search link. Check the physical package.",
    edition_review: "Matched through edition and regional records.",
    publisher: "Publisher listing.",
    box_set: "Shared set code. It does not identify an individual disc.",
    artwork: "Outer code read from box artwork.",
    product_page: "Outer code from the product listing.",
    retailer_or_label: "Outer code from a retailer or label.",
    contents_only: "Contents confirmed. The outer barcode is unknown.",
  };
  const labels = {
    gtin: "GTIN", upc: "UPC", ean: "EAN", jan: "JAN",
    catalog_number: "Catalog number", distributor_catalog_number: "Distributor catalog number",
    distributor_sku: "Distributor SKU", article_number: "Article number",
    listing_date: "Listing date", reviewed_date: "Reviewed date",
    initial_date: "Initial release", general_retail_date: "General retail release",
  };
  const variants = {
    ntsc_vhs_bundle: "NTSC VHS bundle", pal_vhs_bundle: "PAL VHS bundle",
    first_printing: "First printing", second_printing: "Second printing",
  };
  for (const [name, test] of Object.entries(types)) {
    kind.add(new Option(`${name} (${format(index.all.filter(test).length)})`, name));
  }
  const regions = new Map(index.all.map(item => [item.market, item.region]));
  for (const [code, name] of [...regions].sort((a, b) => a[1].localeCompare(b[1]))) {
    market.add(new Option(name, code));
  }

  function link(url, name) {
    return /^https:\/\//.test(url)
      ? `<a href="${esc(url)}" rel="noreferrer" target="_blank">${esc(name)} ↗</a>` : esc(name);
  }
  function fields(group) {
    if (!group) return "";
    return "<dl>" + Object.entries(group).map(([key, value]) =>
      `<div><dt>${esc(labels[key] || key)}</dt><dd>${esc(value)}</dd></div>`).join("") + "</dl>";
  }
  function editionAV(item) {
    const rows = data.filter(row => row.bluray_url && row.bluray_url === item.url && row.tmdb_id !== "411");
    return rows.length === 1 ? catalogAV(rows[0]) : null;
  }
  function result(item) {
    const extra = item.components ? "Box set" : item.edition;
    return `<button class="retail-result" data-package="${esc(item.id)}">
      <span><strong>${esc(item.title)}</strong>${AV.badge(editionAV(item))}
      <small>${esc([item.market, item.listing_date, extra].filter(Boolean).join(" · "))}</small></span>
      <span class="retail-code">${esc(retailLabel(item))} ›</span></button>`;
  }
  function details(item) {
    const dates = Object.fromEntries(Object.entries(item).filter(([key]) => key.endsWith("_date")));
    let html = `<div class="retail-meta">${esc(item.region)} (${esc(item.market)}) ·
      ${link(item.url, (item.url.includes("blu-ray.com/") ? "Blu-ray.com #" : "Publisher ") + item.id)}</div>
      <h3>${esc(item.title)}</h3>${item.edition ? `<p>${esc(item.edition)}</p>` : ""}`;
    html += AV.detail(editionAV(item));
    if (item.releases.length) {
      html += `<p>FEL catalog listing · ${esc(item.releases.join(" / "))}</p>`;
    } else {
      html += "<p>Retail reference only. No exact listing link in the FEL catalog.</p>";
    }
    if (Object.keys(dates).length) html += fields(dates);
    if (item.check_packaging) {
      html += '<p class="retail-caution">Check the packaging. The available artwork differs or does not confirm the code.</p>';
    }
    if (item.id === "304432") {
      html += '<p class="retail-caution">Australian import on a US listing. The EAN identifies the imported package.</p>';
    }
    if (item.barcode_status) html += "<h4>Barcode unresolved</h4>";
    if (item.identifiers) {
      html += `<h4>${item.components ? "Outer box" : "Package"} identifiers</h4>` + fields(item.identifiers);
    }
    if (item.set_identifiers) {
      html += "<h4>Shared box set identifiers</h4>" + link(item.set_url, item.set_title || (item.set_url ? "View set" : ""));
      html += fields(item.set_identifiers);
    }
    for (const [key, group] of Object.entries(item.variants || {})) {
      html += `<h4>${esc(variants[key])}</h4>` + fields(group);
    }
    const notes = [item.barcode_evidence, item.evidence].filter(Boolean).map(key => esc(basis[key]));
    notes.push(...item.notes.map(([text, url]) => link(url, text)));
    if (notes.length) html += "<h4>Package evidence</h4><ul>" + [...new Set(notes)].map(note => `<li>${note}</li>`).join("") + "</ul>";
    if (item.boxes.length) {
      html += "<h4>Available in these boxes</h4><p>Each code belongs to its outer box.</p>" + item.boxes.map(result).join("");
    }
    const related = index.byUrl.get(item.set_url);
    if (related) html += "<h4>Related package</h4>" + result(related);
    if (item.components) {
      html += "<h4>Reviewed components</h4><p>The box may include other titles.</p>" +
        item.components.map(id => result(index.entries.get(id))).join("");
    }
    if (item.bundle_contents) {
      html += "<h4>Bundle contents</h4><p>Individual codes do not establish a barcode for this offer.</p>" +
        item.bundle_contents.map(url => `<p>${link(url, index.byUrl.get(url)?.title || url)}</p>`).join("");
    }
    return html;
  }

  let results = [];
  let page = 0;
  const size = 40;
  function renderPage() {
    const from = page * size;
    const to = Math.min(from + size, results.length);
    $("total").textContent = results.length
      ? `${format(from + 1)}–${format(to)} of ${format(results.length)} listings` : "No matches";
    content.innerHTML = results.slice(from, to).map(result).join("") ||
      "<p>Try another identifier, market or package type.</p>";
    if (results.length > size) {
      content.innerHTML += `<div class="retail-pages">
        <button data-step="-1" ${from ? "" : "disabled"}>Previous</button>
        <button data-step="1" ${to < results.length ? "" : "disabled"}>Next</button></div>`;
    }
    content.scrollTop = 0;
  }
  function find() {
    results = index.matching(search.value).filter(item =>
      types[kind.value](item) && (!market.value || market.value === item.market));
    page = 0;
    renderPage();
  }
  let current;
  function show(item) {
    current = item;
    $("tools").hidden = !!item;
    $("back").hidden = !item;
    $("back").textContent = history.length ? "Back" : "All listings";
    $("title").textContent = item ? "Package details" : "Retail index";
    if (item) content.innerHTML = details(item);
    else renderPage();
    content.scrollTop = 0;
    if (!dialog.open) dialog.showModal();
    (item ? content : search).focus({preventScroll: true});
  }
  function reset(query) {
    history.length = 0;
    search.value = query;
    kind.selectedIndex = market.selectedIndex = 0;
    results = index.matching(query);
    page = 0;
  }
  $("open").addEventListener("click", () => {
    reset(filter.value);
    show(null);
  });
  $("back").addEventListener("click", () => {
    const previous = history.pop();
    show(previous?.item);
    if (previous) {
      content.scrollTop = previous.scroll;
      content.querySelectorAll("[data-package]")[previous.position]?.focus({preventScroll: true});
    }
  });
  search.addEventListener("input", find);
  kind.addEventListener("change", find);
  market.addEventListener("change", find);
  document.addEventListener("click", event => {
    const button = event.target.closest("[data-package]");
    if (!button) return;
    if (dialog.open) {
      const position = [...content.querySelectorAll("[data-package]")].indexOf(button);
      history.push({item: current, position, scroll: content.scrollTop});
    } else reset("");
    show(index.entries.get(button.dataset.package));
  });
  content.addEventListener("click", event => {
    const step = event.target.closest("[data-step]");
    if (!step) return;
    page += Number(step.dataset.step);
    renderPage();
    content.focus();
  });
  function openReference() {
    const route = /^#retail(?:\/([\w-]+))?$/.exec(location.hash);
    if (!route) return;
    reset("");
    show(index.entries.get(route[1]));
  }
  window.addEventListener("hashchange", openReference);
  openReference();

  let matches = new Set();
  return {
    button(row) {
      const item = index.byUrl.get(row.bluray_url);
      if (!item) return "";
      const label = item.check_packaging ? "Check packaging" : retailLabel(item);
      return `<button class="retail-chip" data-package="${esc(item.id)}" aria-haspopup="dialog"
        aria-label="${esc("Package details for " + item.title + ", " + label)}">${esc(label)} ›</button>`;
    },
    update(query) {
      matches = new Set(query ? index.matching(query) : []);
      $("count").textContent = query ? " (" + format(matches.size) + ")" : "";
    },
    matches: row => matches.has(index.byUrl.get(row.bluray_url)),
  };
})();
