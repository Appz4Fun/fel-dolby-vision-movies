"use strict";
const artRoot = DB.artRoot;
const $ = (s) => document.querySelector(s),
  main = $("#content"),
  detail = $("#detail"),
  input = $("#search");
const paths = {
  search: "M16 16l5 5M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 1 1 15 0",
  image: "M3 4h18v16H3zM3 16l5-5 4 4 4-4 5 5M17 8a1 1 0 1 1-2 0 1 1 0 1 1 2 0",
  barcode: "M2 5v14M6 5v14M9 5v14M10 5v14M14 5v14M18 5v14M19 5v14M22 5v14",
  moon: "M21 13A9 9 0 0 1 11 3a9 9 0 1 0 10 10Z",
  sun: "M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5M17 12a5 5 0 1 1-10 0 5 5 0 1 1 10 0",
  back: "M14.5 5l-7 7 7 7",
  next: "M9 5l7 7-7 7",
  arrow: "M3 12h17M14 6l6 6-6 6",
  close: "M5 5l14 14M5 19L19 5",
  link: "M5 19 19 5M6 5h13v13",
  check: "M4 12l5 5L20 6",
  zoom: "M16 16l5 5M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 1 1 15 0M7 10h6m-3-3v6",
  disc: "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M14 12a2 2 0 1 1-4 0 2 2 0 1 1 4 0M6 12a6 6 0 0 1 6-6m6 6a6 6 0 0 1-6 6",
};
const icon = (k, size = 18) =>
  `<svg width="${size}" height="${size}" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.7" fill="none" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${paths[k]}"/></svg>`;
document
  .querySelectorAll("[data-icon]")
  .forEach((x) => (x.innerHTML = icon(x.dataset.icon)));
const modes = [
  "cinema",
  "ledger",
  "wall",
  "calendar",
  "collections",
  "retail",
  "signal",
  "atlas",
  "gallery",
  "compare",
];
const labels = [
  "Cinema",
  "Ledger",
  "Poster wall",
  "Calendar",
  "Box sets",
  "Retail index",
  "Signal",
  "Atlas",
  "Gallery",
  "Compare",
];
const fmt = (n) => Number(n).toLocaleString("en-US"),
  pad = (n) => String(n).padStart(2, "0");
const esc = (x) =>
  String(x ?? "").replace(
    /[&<>"']/g,
    (a) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        a
      ],
  );
const norm = (v) =>
  String(v ?? "")
    .normalize("NFD")
    .replace(/\p{M}/gu, "")
    .toLowerCase()
    .replace(/[^\p{L}\p{N}]/gu, "");
const uniq = (a) => [...new Set(a.filter(Boolean))],
  pretty = (s) => s.replaceAll("_", " ").replace(/^\w/, (x) => x.toUpperCase());
const date = (s, yr = true) =>
  s
    ? new Date(s + "T12:00:00").toLocaleDateString("en-US", {
        day: "numeric",
        month: "short",
        ...(yr ? { year: "numeric" } : {}),
      })
    : "—";
const countries = {
  US: "United States",
  UK: "United Kingdom",
  FR: "France",
  DE: "Germany",
  IT: "Italy",
  CA: "Canada",
  AU: "Australia",
  ES: "Spain",
  JP: "Japan",
  CN: "China",
  HK: "Hong Kong",
  KR: "South Korea",
  SE: "Sweden",
  NO: "Norway",
  AT: "Austria",
  FI: "Finland",
  DK: "Denmark",
  NL: "Netherlands",
  TW: "Taiwan",
};
const flag = (k) =>
  [...(k === "UK" ? "GB" : k || "")]
    .map((l) => String.fromCodePoint(127397 + l.charCodeAt()))
    .join("");
const db = DB.products,
  products = Object.values(db),
  films = DB.films,
  F = Object.fromEntries(films.map((f) => [f.key, f])),
  scans = Object.fromEntries(DB.scans.map((s) => [s.id, s]));
const title = (p) => (p.title || "").replace(/ 4K Blu-ray$/i, ""),
  year = (f) => esc(f.release_date?.slice(0, 4) || "—");
const ids = (p) => p?.identifiers || {},
  gtin = (p) => ids(p).gtin || ids(p).ean || ids(p).upc || ids(p).jan || "",
  cat = (p) => ids(p).catalog_number || ids(p).distributor_catalog_number || "";
const keys = (p) => uniq([...(p?.primary || []), ...(p?.related || [])]),
  film = (p) => F[keys(p)[0]];
const pics = (p) => (p?.photos || []).map((id) => scans[id]);
const ordered = (list, ids, get = (x) => x.id) => {
  let map = new Map(ids.map((id, i) => [String(id), i]));
  return list
    .slice()
    .sort((a, b) => (map.get(get(a)) ?? 999) - (map.get(get(b)) ?? 999));
};
const print = (p) => JSON.stringify(p);
const joins = {},
  extraByPic = {},
  allArt = [];
for (const p of products) {
  for (const key of keys(p)) (joins[key] ??= []).push(p);
  p.words = norm([
    print(p),
    countries[p.market],
    ...keys(p).map((k) => F[k]?.movie_title),
    ...(p.components || []).map((id) => db[id]?.title),
  ]);
}
for (const f of films) {
  f.words = norm(print(f)) + (joins[f.key] || []).map((p) => p.words).join(" ");
}
const seen = new Set();
for (const f of films)
  if (f.pic && !seen.has(f.pic)) {
    seen.add(f.pic);
    allArt.push({ type: "Poster", pic: f.pic, f, words: f.words });
  }
for (const x of DB.extra) {
  extraByPic[x.pic] = x;
  allArt.push({
    type: "Archive poster",
    pic: x.pic,
    x,
    words: norm([x.title, x.key, x.pic]),
  });
}
const photos = DB.scans.map((s) => ({
  type: s.kind,
  s,
  p: db[s.pid],
  words: norm([s.key, s.label, s.kind]) + (db[s.pid]?.words || ""),
}));
const covers = ordered(
  photos,
  [
    297991, 297990, 314774, 103535, 181194, 216330, 212136, 271781, 313442,
    272343, 255545, 264455,
  ],
  (x) => x.p?.id,
);
const unused = new Map(allArt.map((x) => [x.pic, x]));
const images = [];
for (const scan of covers) {
  const pic = film(scan.p)?.pic;
  if (unused.has(pic)) {
    images.push(unused.get(pic));
    unused.delete(pic);
  }
  images.push(scan);
}
images.push(...unused.values());
const group = (p) => p.components?.map((k) => db[k]).filter(Boolean) || [];
const featured = [
  313369, 496243, 530385, 1018, 933260, 578, 694, 680, 976893, 426063,
]
  .map((k) => F["movie/" + k])
  .filter(Boolean);
const wallOrder = [
  680, 426063, 313369, 530385, 694, 976893, 1018, 24, 578, 933260, 496243,
  14836, 597, 4232, 615777, 106646, 458723, 238, 621, 7340, 98, 37165, 133805,
  19542, 829, 713, 313297, 274, 793, 996, 627, 310131, 36647, 646385, 1359,
];
const gridfilms = ordered(films, wallOrder, (f) => f.tmdb_id);
let mode,
  words = [],
  max = 54,
  active = 0,
  selector = "",
  order = "",
  focus = "",
  theme = "",
  tile = 132;
const matches = (x) => words.every((w) => x.words.includes(w)),
  matchesF = () => films.filter(matches),
  matchesP = () => products.filter(matches);
const openAttr = (kind, id) => `data-open="${kind}:${esc(id)}"`,
  fattr = (f) => openAttr("f", f.key),
  pattr = (p) => openAttr("p", p.id);
const img = (src, alt, cls = "") =>
  `<img loading="lazy" decoding="async" class="${cls}" alt="${esc(alt)}" src="${esc(src)}">`;
const poster = (f, cls = "poster") =>
  !f.pic
    ? `<span class="blank">${esc(f.movie_title)}</span>`
    : img("posters/" + f.pic, f.movie_title + " · poster", cls);
const photo = (s, cls = "scan") =>
  img(
    s.preview || artRoot + "photos/" + s.id + ".webp",
    s.kind + " · " + (s.pid ? title(db[s.pid]) : s.key),
    cls,
  );
const retailPic = (p) =>
  pics(p).length
    ? photo(pics(p)[0])
    : film(p)
      ? poster(film(p))
      : `<span class="blank">${icon("disc", 28)}<small>${esc(p.market)}</small></span>`;
const notFound = () =>
  `<div class="empty"><h2>No matches in this view</h2><p>${fmt(matchesF().length)} releases · ${fmt(matchesP().length)} retail listings · ${fmt(images.filter(matches).length)} pictures match your search.</p><div class="row"><a href="#ledger">Releases</a><a href="#retail">Retail index</a><a href="#gallery">Gallery</a><button class="outline" data-action="clear">Reset</button></div></div>`;
const select = (id, opts, value, label) =>
  `<select id="${id}" aria-label="${label}">${opts.map(([k, l]) => `<option value="${esc(k)}" ${String(k) === value ? "selected" : ""}>${esc(l)}</option>`).join("")}</select>`;
const tabs = (opts, val = selector) =>
  `<div class="tabs">${opts.map(([k, l]) => `<button data-filter="${esc(k)}" aria-pressed="${val === k}">${esc(l)}</button>`).join("")}</div>`;
const heading = (h, sub, actions = "") =>
  `<section class="heading"><div><h1>${h}</h1><div class="subtitle">${sub}</div></div>${actions ? `<div class="tools">${actions}</div>` : ""}</section>`;
const more = (count) =>
  count > max
    ? `<div class="more"><button data-action="more" class="outline">Show more &nbsp; ↓</button><span>${fmt(max)} of ${fmt(count)}</span></div>`
    : "";
const badge = (x, c = "") => `<span class="tag ${c}">${esc(x)}</span>`;
const arrows = () =>
  `<div class="row"><button class="icon" aria-label="Previous" data-action="prev">${icon("back")}</button><button class="icon" aria-label="Next" data-action="next">${icon("next")}</button></div>`;
const captions = (f) =>
  `<strong>${esc(f.movie_title)}</strong><small>${year(f)} &nbsp;·&nbsp; ${esc(f.film_studio || f.studio)}</small>`;
const card = (f) =>
  `<button class="card" ${fattr(f)}>${poster(f)}${captions(f)}</button>`;
const alpha = (a, b) => a.movie_title.localeCompare(b.movie_title),
  discSort = (a, b) =>
    (b.bluray_release_date || "").localeCompare(a.bluray_release_date || "");
function cinema() {
  let list = matchesF(),
    picks = words.length || !featured.length ? list.slice(0, 10) : featured;
  if (!picks.length) return notFound();
  const ix = ((active % picks.length) + picks.length) % picks.length,
    f = picks[ix];
  const stack = [-2, 2, -1, 1, 0].filter(
    (i) =>
      i >= -Math.floor((picks.length - 1) / 2) &&
      i <= Math.floor(picks.length / 2),
  );
  return `<section class="hero"><div class="haze" style="background-image:${f.pic ? `url('posters/${encodeURIComponent(f.pic)}')` : "none"}"></div>
 <div class="copy"><div class="kicker">${icon("disc", 16)} &nbsp; ${words.length ? "Search results" : "In the spotlight"} &nbsp; / &nbsp; ${pad(ix + 1)} of ${pad(picks.length)}</div>
 <h1 class="${f.movie_title.length > 14 ? "long" : ""}">${esc(f.movie_title)}</h1><div class="by">${year(f)}<i></i>${esc(f.film_studio)}<i></i>${esc(f.rating.imdb ? "IMDb " + f.rating.imdb.toFixed(1) : "Ultra HD")}</div>
 <div class="by tags">${badge("Dolby Vision FEL")}${badge("4K UHD")}${f.audio_formats?.length ? badge(f.audio_formats[0]) : ""}</div>
 <div class="by"><button class="filled" ${fattr(f)}>Explore release ${icon("arrow")}</button>${picks.length > 1 ? arrows() : ""}</div></div>
 <div class="fan">${stack
   .map((i) => {
     let x = picks[(ix + i + picks.length) % picks.length];
     return `<button style="--i:${i};--n:${Math.abs(i)}" ${i ? `data-rotate="${i}"` : fattr(x)} title="${esc(x.movie_title)}">${poster(x)}</button>`;
   })
   .join("")}</div></section>
 <div class="sectionbar"><h2>${words.length ? fmt(list.length) + " results" : "On the shelf"}</h2>${tabs(
   [
     ["", "Newest discs"],
     ["film", "Newest films"],
     ["rating", "Top rated"],
   ],
 )}</div>
 <div class="shelf">${list
   .sort(
     selector === "film"
       ? () => 0
       : selector === "rating"
         ? (a, b) => (b.rating.imdb || 0) - (a.rating.imdb || 0)
         : discSort,
   )
   .slice(0, max)
   .map(card)
   .join("")}</div>${more(list.length)}`;
}
const filmFilters = () =>
  tabs([
    ["", "All"],
    ["movie", "Movies"],
    ["tv", "TV"],
    ["report", "BDInfo"],
  ]);
const filtered = () =>
  matchesF().filter(
    (f) =>
      !selector ||
      (selector === "report" ? f.evidence.report : selector === f.media_type),
  );
function ledger() {
  const l = filtered(),
    cols = [
      ["title", "Release"],
      ["year", "Year"],
      ["date", "Disc date"],
      ["market", "Market"],
      ["studio", "Studio"],
      ["label", "Distributor"],
      ["sound", "Audio"],
      ["rate", "IMDb"],
      ["el", "EL kb/s"],
    ];
  const values = (f) => [
    f.movie_title,
    year(f),
    f.bluray_release_date,
    db[f.pid]?.market,
    f.film_studio,
    f.studio,
    f.audio_formats?.[0],
    f.rating.imdb,
    f.evidence.kbps,
  ];
  if (order) {
    let i = cols.findIndex((c) => c[0] === order.replace("-", ""));
    l.sort((a, b) => {
      let x = values(a)[i],
        y = values(b)[i];
      return !x
        ? !y
          ? 0
          : 1
        : !y
          ? -1
          : (order.startsWith("-") ? -1 : 1) *
            String(x).localeCompare(String(y), "en", { numeric: true });
    });
  }
  return (
    heading(
      "Release ledger",
      `${fmt(l.length)} catalog records &nbsp; / &nbsp; ${l.filter((f) => f.evidence.report).length} full BDInfo reports`,
      filmFilters(),
    ) +
    (!l.length
      ? notFound()
      : `<div class="table"><table><thead><tr>${cols.map(([v, t]) => `<th><button data-sort="${v}">${t} ${order === "-" + v ? "↓" : order === v ? "↑" : "↕"}</button></th>`).join("")}</tr></thead>
 <tbody>${l
   .slice(0, max)
   .map(
     (f) =>
       `<tr data-open="f:${f.key}"><td><button class="by" ${fattr(f)}>${poster(f)}<strong>${esc(f.movie_title)}</strong></button></td>${values(
         f,
       )
         .slice(1)
         .map(
           (x, i) =>
             `<td>${i === 2 && x ? flag(x) + " " : ""}${i === 7 && x ? badge(fmt(x), "good") : esc(x || "—")}</td>`,
         )
         .join("")}</tr>`,
   )
   .join("")}</tbody></table></div>${more(l.length)}`)
  );
}
function wall() {
  const l = gridfilms
    .filter(matches)
    .filter((f) => !selector || f.media_type === selector);
  return (
    heading(
      "Poster wall",
      fmt(l.length) + " releases",
      tabs([
        ["", "All"],
        ["movie", "Movies"],
        ["tv", "TV"],
      ]) +
        `<label class="row">Size <input id="tile" aria-label="Poster size" type="range" min="85" max="265" value="${tile}"></label>`,
    ) +
    (l.length
      ? `<div class="wall" style="--tile:${tile}px">${l
          .slice(0, max)
          .map(
            (f) =>
              `<button ${fattr(f)} title="${esc(f.movie_title)}">${poster(f)}<span>${captions(f)}</span></button>`,
          )
          .join("")}</div>${more(l.length)}`
      : notFound())
  );
}
let available = [];
const months = [
  "January",
  "February",
  "March",
  "April",
  "May",
  "June",
  "July",
  "August",
  "September",
  "October",
  "November",
  "December",
];
const monthTitle = (s) =>
  s === "undated"
    ? "No disc date"
    : months[+s.slice(5) - 1] + " " + s.slice(0, 4);
function calendar() {
  const l = matchesF(),
    month = (f) => f.bluray_release_date?.slice(0, 7) || "undated";
  available = uniq(l.map(month)).sort();
  if (!l.length) return notFound();
  if (!available.includes(focus))
    focus = available.filter((t) => t !== "undated").at(-1) || "undated";
  let list = l
      .filter((f) => month(f) === focus)
      .sort((a, b) => -discSort(a, b)),
    [y, m] = focus.split("-").map(Number);
  let top = heading(
    monthTitle(focus),
    `${list.length} Blu-ray releases &nbsp; · &nbsp; By disc release date`,
    select(
      "focus",
      available
        .slice()
        .reverse()
        .map((t) => [t, monthTitle(t)]),
      focus,
      "Month",
    ) + arrows(),
  );
  if (!m)
    return top + '<div class="shelf">' + list.map(card).join("") + "</div>";
  let n = new Date(y, m, 0).getDate(),
    offset = (new Date(y, m - 1, 1).getDay() + 6) % 7;
  return (
    top +
    `<section class="calendar">${["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"].map((t) => `<b class="weekday">${t}</b>`).join("")}${Array.from(
      { length: Math.ceil((offset + n) / 7) * 7 },
      (_, i) => {
        let day = i - offset + 1,
          on = list.filter((f) => +f.bluray_release_date.slice(-2) === day);
        return day < 1 || day > n
          ? '<div class="outside"></div>'
          : `<div class="day ${on.length ? "has" : ""}"><div>${pad(day)}${on.length ? `<small>${on.length} disc${on.length === 1 ? "" : "s"}</small>` : ""}</div><section>${on.map((f) => `<button ${fattr(f)} title="${esc(f.movie_title)}">${poster(f)}<span>${esc(f.movie_title)}</span></button>`).join("")}</section></div>`;
      },
    ).join("")}</section>`
  );
}

const markets = uniq(products.map((p) => p.market)).sort((a, b) =>
  (countries[a] || a).localeCompare(countries[b] || b),
);
const marketSelect = () =>
  select(
    "focus",
    [["", "All markets"], ...markets.map((k) => [k, countries[k] || k])],
    focus,
    "Market",
  );
const market = (p) =>
  `<span class="country">${flag(p.market)} &nbsp;${esc(countries[p.market] || p.market)}</span>`;
const family = (p) => [p, ...group(p)];
function collections() {
  let l = ordered(
    matchesP().filter((p) => p.components && (!focus || focus === p.market)),
    [294834, 409694, 307776, 190037, 262477, 188951, 206492, 305733],
  );
  return (
    heading(
      "Box sets",
      `${l.length} packages &nbsp; · &nbsp; Outer barcodes and individually indexed discs`,
      marketSelect(),
    ) +
    (!l.length
      ? notFound()
      : `<div class="sets">${l
          .map((p) => {
            const art = uniq(
              family(p)
                .map(film)
                .filter(Boolean)
                .map((f) => f.pic),
            )
              .map((pic) => img("posters/" + pic, "Movie poster", "poster"))
              .concat(
                family(p)
                  .flatMap(pics)
                  .map((s) => photo(s)),
              );
            return `<article class="set"><button ${pattr(p)} class="deck">${
              art.length
                ? art
                    .slice(0, 3)
                    .map(
                      (s, i) =>
                        `<span style="--i:${i - (Math.min(3, art.length) - 1) / 2}">${s}</span>`,
                    )
                    .join("")
                : `<em>${esc(title(p))}</em>`
            }</button><div class="setbody">
 <div class="between">${market(p)}<small>${esc(p.listing_date?.slice(0, 4))}</small></div><button class="name" ${pattr(p)}>${esc(title(p))}</button>
 <div class="between"><code>${esc(gtin(p) || "Code pending")}</code>${badge(p.components.length + " indexed")}</div>
 <div class="tracks">${group(p)
   .map(
     (x, i) =>
       `<button ${pattr(x)}><small>${pad(i + 1)}</small><span>${esc(title(x))}</span>${icon("next", 13)}</button>`,
   )
   .join("")}</div></div></article>`;
          })
          .join("")}</div>`)
  );
}
// Render actual UPC-A and EAN-13 retail numbers, preserving leading zeroes.
function bars(code) {
  if (!/^\d{12,13}$/.test(code)) return "";
  const n = code.padStart(13, "0");
  if ([...n].reduce((sum, d, i) => sum + (i % 2 ? 3 : 1) * Number(d), 0) % 10)
    return "";
  const L =
    "0001101 0011001 0010011 0111101 0100011 0110001 0101111 0111011 0110111 0001011".split(
      " ",
    );
  const pat = [
    "LLLLLL",
    "LLGLGG",
    "LLGGLG",
    "LLGGGL",
    "LGLLGG",
    "LGGLLG",
    "LGGGLL",
    "LGLGLG",
    "LGLGGL",
    "LGGLGL",
  ][n[0]];
  const inv = (v) => v.replace(/[01]/g, (d) => (d === "0" ? "1" : "0"));
  let bits =
    "101" +
    [...n.slice(1, 7)]
      .map((d, i) =>
        pat[i] === "L" ? L[d] : [...inv(L[d])].reverse().join(""),
      )
      .join("") +
    "01010" +
    [...n.slice(7)].map((d) => inv(L[d])).join("") +
    "101";
  return `<svg class="bars" viewBox="0 0 95 20" preserveAspectRatio="none" aria-hidden="true"><path d="${[...bits].map((d, i) => (d === "1" ? `M${i} 0h1v20h-1Z` : "")).join("")}" fill="currentColor"/></svg>`;
}
const productStatus = (p) =>
  p.components
    ? "Outer box"
    : p.set_identifiers && !gtin(p)
      ? "Set code only"
      : p.check_packaging
        ? "Check package"
        : p.primary
          ? "Catalog link"
          : "Retail reference";
const packageRow = (
  p,
  mini = false,
) => `<button class="retailrow ${mini ? "mini" : ""}" ${pattr(p)}><div class="pair">${film(p) ? poster(film(p)) : ""}${pics(p).length ? photo(pics(p)[0]) : !film(p) ? retailPic(p) : ""}</div>
 <div class="description"><strong>${esc(title(p))}</strong><span>${esc(p.edition || p.set_title || productStatus(p))}</span><small>${esc(p.id)} &nbsp; · &nbsp; ${esc(productStatus(p))}</small></div>
 <div class="place">${market(p)}<span>${date(p.listing_date)}</span></div><div class="cat"><small>Catalog no.</small><code>${esc(cat(p) || "—")}</code></div>
 <div class="barcode">${gtin(p) ? bars(gtin(p)) + `<code>${esc(gtin(p))}</code>` : badge(p.set_identifiers ? "On outer box" : "No barcode", "note")}</div>${icon("next")}</button>`;
function retail() {
  let l = ordered(
    matchesP(),
    [
      297991, 297990, 314774, 103535, 181194, 216330, 212136, 271781, 313442,
      272343, 255545, 264455,
    ],
  ).filter(
    (p) =>
      (!focus || p.market === focus) &&
      (!selector ||
        {
          photos: p.photos,
          sets: p.components,
          codes: cat(p),
          needs: !gtin(p),
        }[selector]),
  );
  return (
    heading(
      "Retail index",
      `${fmt(l.length)} listings • ${fmt(l.filter(gtin).length)} individual barcodes • ${fmt(l.filter(cat).length)} catalog numbers`,
      marketSelect(),
    ) +
    `<div class="sectionbar">${tabs([
      ["", "All listings"],
      ["photos", "With pictures"],
      ["codes", "Catalog no."],
      ["sets", "Box sets"],
      ["needs", "No individual GTIN"],
    ])}${select(
      "order",
      [
        ["", "Featured"],
        ["date", "Latest discs"],
        ["az", "Title A–Z"],
      ],
      order,
      "Sort listings",
    )}</div>` +
    (l.length
      ? `<div class="retail-list">${l
          .sort(
            order === "date"
              ? (a, b) =>
                  (b.listing_date || "").localeCompare(a.listing_date || "")
              : order === "az"
                ? (a, b) => a.title.localeCompare(b.title)
                : () => 0,
          )
          .slice(0, max)
          .map((p) => packageRow(p))
          .join("")}</div>${more(l.length)}`
      : notFound())
  );
}
const report = (f) =>
  f.evidence.report
    ? `<pre>${f.evidence.report
        .split("\n")
        .map((s) =>
          /1080[pi]/i.test(s) && /dolby vision|dvhe|HEVC/i.test(s)
            ? `<mark>${esc(s)}</mark>`
            : esc(s),
        )
        .join("\n")}</pre>`
    : "";
const evidence = (f) =>
  `<blockquote>${esc(f.fel_evidence?.quote || "No excerpt recorded.")}</blockquote>${report(f)}`;
function signal() {
  const known = ordered(
    matchesF().filter((f) => f.evidence.report),
    [411, 1465063, 977942, 1165366, 1108427, 1423191],
    (f) => f.tmdb_id,
  );
  if (order)
    known.sort((a, b) =>
      order === "el" ? b.evidence.kbps - a.evidence.kbps : alpha(a, b),
    );
  if (!known.length)
    return heading("Signal lab", "Full BDInfo reports") + notFound();
  const current = known.find((f) => f.key === focus) || known[0],
    e = current.evidence;
  return (
    heading(
      "Signal lab",
      fmt(known.length) + " BDInfo reports  ·  Dolby Vision enhancement layer",
      select(
        "order",
        [
          ["", "Featured"],
          ["el", "Highest bitrate"],
          ["title", "Title A–Z"],
        ],
        order,
        "Sort reports",
      ),
    ) +
    `<section class="lab"><div class="queue">${known.map((f, i) => `<button class="queueitem" aria-pressed="${f === current}" data-focus="${f.key}">${poster(f)}<div><strong>${esc(f.movie_title)}</strong><span class="meter"><i style="width:${Math.min(f.evidence.kbps / 200, 100)}%"></i></span></div><code>${(f.evidence.kbps / 1000).toFixed(2)}</code></button>`).join("")}</div>
 <article class="monitor"><div class="monitorhead">${poster(current)}<div><span class="kicker">${year(current)} &nbsp; / &nbsp; ${esc(current.studio)}</span><h2>${esc(current.movie_title)}</h2>
 <button class="plain" ${fattr(current)}>Release details ${icon("arrow", 16)}</button></div></div>
 <div class="stats">${[
   ["EL bitrate", fmt(e.kbps) + " kbps"],
   ["Disc date", date(current.bluray_release_date)],
   ["Playlist", e.report.match(/\d+\.mpls/i)?.[0] || "—"],
 ]
   .map(([n, v]) => `<div><small>${n}</small><b>${v}</b></div>`)
   .join("")}</div>
 ${current.key === "movie/411" ? '<div class="caution">French FEL disc confirmed. The scan does not identify the packaging.</div>' : ""}
 <div class="sectionbar"><h3>BDInfo</h3>${link(e.url || current.source_url, "View source")}</div>${report(current)}</article></section>`
  );
}
function atlas() {
  const l = matchesP(),
    ms = markets
      .map((k) => [k, l.filter((p) => p.market === k)])
      .filter((a) => a[1].length)
      .sort((a, b) => b[1].length - a[1].length);
  if (!ms.length)
    return heading("Market atlas", "Retail listings by region") + notFound();
  const [k, ps] =
    ms.find(([key]) => key === focus) ||
    ms.find(([key]) => key === "FR") ||
    ms[0];
  const list = ps
    .slice()
    .sort(
      (a, b) =>
        +!!film(b) - +!!film(a) ||
        (b.listing_date || "").localeCompare(a.listing_date || ""),
    );
  return `<div class="atlas"><aside><h2>Market atlas</h2><p>${ms.length} markets · ${fmt(l.length)} listings</p>${ms.map(([m, l]) => `<button data-focus="${m}" aria-pressed="${m === k}">${flag(m)}<b>${esc(countries[m] || m)}</b><code>${fmt(l.length)}</code></button>`).join("")}</aside><section>
 <div class="region"><div class="kicker">Regional collection &nbsp;/&nbsp; ${k}</div><h1>${esc(countries[k] || k)}</h1>
 <div class="by">${fmt(ps.length)} listings <i></i> ${fmt(ps.filter(gtin).length)} barcodes <i></i> ${fmt(ps.flatMap(pics).length)} photos</div><div class="countrymark">${k}</div></div>
 <div class="sectionbar"><h2>Local editions</h2>${badge("By disc date")}</div>
 <div class="editions">${list
   .slice(0, max)
   .map(
     (p) =>
       `<button class="card" ${pattr(p)}>${film(p) ? poster(film(p)) : retailPic(p)}<strong>${esc(title(p))}</strong><small>${date(p.listing_date)}<br>${p.id === "424254" ? "Standard · " : /steelbook/i.test(p.edition) ? "SteelBook · " : ""}#${p.id}</small></button>`,
   )
   .join("")}</div>${more(list.length)}</section></div>`;
}
function artCard(x) {
  let attr = x.s ? openAttr("img", x.s.id) : openAttr("pic", x.pic);
  let name = x.s
    ? x.p
      ? title(x.p)
      : x.s.label
    : x.f?.movie_title || x.x.title;
  let sub = x.s
    ? x.p
      ? x.type + " · " + x.p.market
      : "Unlinked reference"
    : x.type;
  return `<button class="art" ${attr}><div>${x.s ? photo(x.s) : img((x.x ? artRoot : "") + "posters/" + x.pic, name)}<span>${icon("zoom")}</span></div><strong>${esc(name)}</strong><small>${esc(sub)}</small></button>`;
}
let artOrder = [];
function gallery() {
  const types = [
    ["", "All pictures"],
    ["Poster", "Posters"],
    ["Back cover", "Back covers"],
    ["Slipcover back", "Slipcovers"],
    ["Package photo", "Packaging"],
    ["Archive poster", "Archive"],
    ["loose", "Unlinked"],
  ];
  const picks = images.filter(matches);
  artOrder = picks.filter(
    (x) =>
      !selector ||
      (selector === "Poster" && x.pic) ||
      x.type === selector ||
      (selector === "loose" && x.s && !x.p),
  );
  return (
    heading(
      "Picture archive",
      `${fmt(artOrder.length)} pictures &nbsp; / &nbsp; ${fmt(picks.filter((x) => x.s).length)} package images and ${fmt(picks.filter((x) => x.pic).length)} posters in this search`,
      `<label class="row">Size <input id="tile" type="range" min="115" max="330" aria-label="Image size" value="${tile}"></label>`,
    ) +
    `<div class="sectionbar">${tabs(types)}${artOrder.length > max ? '<button class="outline" data-action="all">Show all ' + fmt(artOrder.length) + "</button>" : ""}</div>` +
    (artOrder.length
      ? `<div class="gallery" style="--tile:${tile}px">${artOrder.slice(0, max).map(artCard).join("")}</div>${more(artOrder.length)}`
      : notFound())
  );
}
function compare() {
  const choices = ordered(
    matchesF().filter((f) => joins[f.key]?.length),
    [411, 976893, 1034541, 313369],
    (f) => f.tmdb_id,
  );
  if (!choices.length)
    return (
      heading("Edition comparison", "Compare retail packages side by side") +
      notFound()
    );
  const f = choices.find((f) => f.key === focus) || choices[0],
    list = ordered(joins[f.key], [f.pid, 424254, 424252, 423193, 423656]).sort(
      (a, b) => +matches(b) - +matches(a),
    );
  // Choose the featured default before alphabetizing the title picker.
  choices.sort(alpha);
  const rows = [
    ["Market", (p) => market(p)],
    ["Disc date", (p) => date(p.listing_date)],
    [
      "Barcode",
      (p) =>
        gtin(p)
          ? `<div class="barcode">${bars(gtin(p))}<code>${esc(gtin(p))}</code></div>`
          : "—",
    ],
    ["Catalog no.", (p) => esc(cat(p) || "—")],
    ["Blu-ray.com", (p) => link(p.url, p.id)],
    ["Packaging", (p) => esc(p.edition || "—")],
    ["Retail status", (p) => badge(productStatus(p))],
    [
      "Photos",
      (p) =>
        pics(p)
          .map((s) => `<button ${openAttr("img", s.id)}>${photo(s)}</button>`)
          .join(" ") || "—",
    ],
  ];
  return (
    heading(
      "Edition comparison",
      `${list.length} retail listing${list.length === 1 ? "" : "s"} for this title &nbsp; / &nbsp; Scroll sideways to compare`,
      select(
        "focus",
        choices.map((x) => [
          x.key,
          x.movie_title + " (" + joins[x.key].length + ")",
        ]),
        f.key,
        "Compare title",
      ),
    ) +
    `<section class="comparehead"><button ${fattr(f)}>${poster(f)}</button><div><div class="kicker">${year(f)} &nbsp; / &nbsp; ${esc(f.studio)}</div><h2>${esc(f.movie_title)}</h2><p>${f.key === "movie/411" ? "The review points to the French standard edition. The FEL scan does not distinguish it from the SteelBook." : "A catalog link applies to the listed package. Other editions may use a different disc."}</p></div><button ${fattr(f)} class="outline">Evidence ${icon("arrow")}</button></section>
 <div class="matrix"><table><thead><tr><th>Package</th>${list.map((p, i) => `<th><button ${pattr(p)}>${pad(i + 1)} &nbsp; ${p.id === "424254" ? "Standard" : /steelbook/i.test(p.edition) ? "SteelBook" : p.components ? "Box set" : esc(p.market + " · " + p.id)} ${icon("arrow", 15)}</button></th>`).join("")}</tr></thead>
 <tbody>${rows.map(([label, display]) => `<tr><th>${label}</th>${list.map((p) => `<td>${display(p)}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`
  );
}

const link = (url, label) =>
  /^https?:\/\//i.test(url)
    ? `<a href="${esc(url)}" target="_blank" rel="noreferrer">${esc(label)} ${icon("link", 14)}</a>`
    : "";
const labelsByKey = {
  gtin: "GTIN",
  upc: "UPC",
  jan: "JAN",
  ean: "EAN",
  kbps: "EL bitrate (kbps)",
  base_mbps: "Base layer (Mbps)",
  imdb: "IMDb",
  tomatoes: "Rotten Tomatoes (%)",
  metacritic: "Metacritic",
  tmdb_id: "TMDB ID",
  imdb_id: "IMDb ID",
  movie_title: "Title",
  film_studio: "Studio",
  studio: "Disc distributor",
  bluray_release_date: "Blu-ray date",
  id: "Retail ID",
  distributor_sku: "Distributor SKU",
  market: "Market",
  listing_date: "Listing date",
  reddit: "CoreELEC thread",
  hdr_formats: "HDR formats",
};
function tableFacts(obj, omit = []) {
  const rows = Object.entries(obj || {}).filter(
    ([k, v]) =>
      !omit.includes(k) &&
      v != null &&
      v !== "" &&
      (!Array.isArray(v) || v.length) &&
      (!(typeof v === "object") || Object.keys(v).length),
  );
  return rows.length
    ? `<dl>${rows.map(([k, v]) => `<div><dt>${esc(labelsByKey[k] || pretty(k))}</dt><dd>${Array.isArray(v) ? v.map((x) => esc(typeof x === "object" ? print(x) : x)).join(", ") : typeof v === "object" ? tableFacts(v) : link(v, "Open source") || esc(v)}</dd></div>`).join("")}</dl>`
    : "";
}
const photosRow = (p) =>
  pics(p).length
    ? `<div class="photostrip">${pics(p)
        .map(
          (s) =>
            `<button ${openAttr("img", s.id)}>${photo(s)}<small>${s.kind} ${icon("zoom", 13)}</small></button>`,
        )
        .join("")}</div>`
    : "";
function fDetail(f) {
  const ps = (joins[f.key] || [])
      .slice()
      .sort((a, b) => +(b.id === f.pid) - +(a.id === f.pid)),
    e = f.evidence;
  return `<section class="summary"><button ${openAttr("pic", f.pic)}>${poster(f)}</button><div><div class="kicker">${year(f)} &nbsp; / &nbsp; ${esc(f.media_type)} &nbsp; / &nbsp; Profile 7 FEL</div><h2 id="detailName">${esc(f.movie_title)}</h2><p>${esc(f.film_studio)} &nbsp; · &nbsp; ${date(f.bluray_release_date)} on Blu-ray</p>
 <div class="by">${link(f.bluray_url, "Blu-ray.com")}${link(f.source_url, "Evidence")}${f.imdb_id ? link("https://www.imdb.com/title/" + f.imdb_id + "/", "IMDb") : ""}${link("https://www.themoviedb.org/" + f.media_key, "TMDB")}</div></div></section>
 ${f.key === "movie/411" ? '<p class="caution">FEL confirmed for the disc. The review points to the standard French package, but the exact pressing behind the scan is unconfirmed.</p>' : ""}
 ${tableFacts(f, ["movie_title", "fel_confirmed", "evidence", "words", "key", "media_key", "pid", "pic", "poster_path", "rating", "fel_evidence", "bluray_url"])}
 ${Object.keys(f.rating).length ? "<h3>Ratings</h3>" + tableFacts(f.rating, ["media_type"]) : ""}
 <h3>FEL evidence</h3>${tableFacts(f.fel_evidence, ["quote"])}${tableFacts(e, ["report", "editions"])}${evidence(f)}
 ${(e.editions || []).map((cut) => `<h3>${esc(cut.title)}</h3>
 <p>${esc(cut.edition)} · ${date(cut.date)} · EL ${fmt(cut.kbps)} kbps</p>
 <p>${esc(cut.note)}</p>
 ${link(cut.disc, "Box set")} ${link(cut.url, "HDEncode")} ${link(cut.comparison, "Playlist comparison")}
 ${report({ evidence: cut })}`).join("")}
 <h3>Retail listings · ${ps.length}</h3><p>Retail references do not establish FEL for other pressings.</p>${ps.map((p) => packageRow(p, true)).join("")}`;
}
function pDetail(p) {
  let f = film(p);
  return `<section class="summary">${f ? `<button ${fattr(f)}>${poster(f)}</button>` : ""}<div><div class="kicker">${market(p)} &nbsp; / &nbsp; ${esc(productStatus(p))}</div><h2 id="detailName">${esc(p.title)}</h2><p>${esc(p.edition)}</p>${link(p.url, "Retail listing " + p.id)}</div></section>
 <div class="retailfacts">${gtin(p) ? `<div class="barcode">${bars(gtin(p))}<code>${esc(gtin(p))}</code></div>` : ""}${tableFacts(ids(p))}</div>
 ${photosRow(p)}
 ${tableFacts(p, ["words", "id", "photos", "primary", "related", "components", "parents", "identifiers", "title", "edition", "url", "notes"])}
 ${p.notes?.map(([n, u]) => `<p>${link(u, n) || esc(n)}</p>`).join("") || ""}
 ${
   group(p).length
     ? "<h3>Indexed components</h3>" +
       group(p)
         .map((x) => packageRow(x, true))
         .join("")
     : ""
 }
 ${p.parents?.length ? "<h3>Outer packages</h3>" + p.parents.map((k) => packageRow(db[k], true)).join("") : ""}
 ${
   keys(p).length
     ? "<h3>Related catalog releases</h3><p>FEL evidence belongs to a release and may not apply to every package.</p>" +
       keys(p)
         .map(
           (k) =>
             `<button class="plain" ${fattr(F[k])}>${esc(F[k].movie_title)} ${icon("arrow")}</button>`,
         )
         .join("")
     : ""
 }`;
}
let neighbors = [];
const artId = (x) => (x.s ? "img:" + x.s.id : "pic:" + x.pic);
function large(type, id) {
  const s = type === "img" ? scans[id] : null,
    p = s ? db[s.pid] : null,
    f = !s ? films.find((x) => x.pic === id) : null,
    x = extraByPic[id];
  const name = s ? (p ? title(p) : s.label) : f?.movie_title || x.title;
  const source = s
    ? s.full || artRoot + "originals/" + id + ".jpg"
    : (x ? artRoot : "") + "posters/" + id;
  const context =
    mode === "gallery" && artOrder.some((a) => artId(a) === type + ":" + id)
      ? artOrder
      : s && p
        ? pics(p).map((z) => ({ s: z }))
        : s
          ? photos
          : allArt;
  const ix = context.findIndex((a) => artId(a) === type + ":" + id);
  neighbors = [-1, 1].map((i) =>
    artId(context[(ix + i + context.length) % context.length]),
  );
  return `<section class="lightbox"><div class="bigpic"><button id="zoom" aria-label="Toggle full size">${img(source, name)}</button></div>
 <div class="imgfoot"><div><strong id="detailName">${esc(name)}</strong><small>${s ? esc(s.kind + " · " + (p ? p.market + " · " + p.id : "Unlinked reference") + (s.w ? " · " + s.w + " × " + s.h : "")) : f ? "Movie or TV poster" : "Archive poster · outside the current catalog"}</small></div>
 <div class="row">${p || f ? `<button ${p ? pattr(p) : fattr(f)} class="outline">Details ${icon("arrow")}</button>` : ""}<button class="icon" title="Zoom" aria-label="Zoom" data-action="zoom">${icon("zoom")}</button>${context.length > 1 ? arrows() : ""}</div></div></section>`;
}
const layouts = [
  cinema,
  ledger,
  wall,
  calendar,
  collections,
  retail,
  signal,
  atlas,
  gallery,
  compare,
];
const tint = () => {
  let t =
    theme ||
    (["cinema", "wall", "signal", "collections"].includes(mode)
      ? "dark"
      : "light");
  document.documentElement.dataset.theme = t;
  $("#theme").innerHTML = icon(t === "dark" ? "sun" : "moon");
  $(".logo img").src = t === "dark" ? "mark-dark.svg" : "mark.svg";
};
function render() {
  const focused = document.activeElement?.id;
  const scroll = $(".queue")?.scrollTop || 0;
  const grid = $(".table"),
    top = grid?.scrollTop || 0,
    left = grid?.scrollLeft || 0;
  words = input.value.split(/\s+/).map(norm).filter(Boolean);
  main.innerHTML = layouts[modes.indexOf(mode)]();
  if ($(".queue")) $(".queue").scrollTop = scroll;
  if ($(".table") && grid && max > 54) $(".table").scrollTo(left, top);
  if (focused && focused !== "search")
    document.getElementById(focused)?.focus({ preventScroll: true });
}
function reset() {
  selector = "";
  focus = "";
  order = "";
  max = mode === "wall" ? 108 : 54;
  active = 0;
  tile = mode === "gallery" ? 180 : 132;
}
const baseHash = () => location.hash.split("/")[0] || "#cinema";
let depth = 0;
function pop() {
  let [v, k, ...rest] = location.hash.slice(1).split("/");
  if (v === "retail" && k && !rest.length && Object.hasOwn(db, k)) {
    rest = [k];
    k = "p";
  }
  if (!modes.includes(v)) v = "cinema";
  if (mode !== v) {
    mode = v;
    reset();
    tint();
    document.body.dataset.view = mode;
    document.title = labels[modes.indexOf(mode)] + " · FEL Catalog";
    $("#views").innerHTML =
      `<div class="wrap">${modes.map((s, i) => `<a href="#${s}" ${mode === s ? 'aria-current="page"' : ""}><small>${pad(i + 1)}</small>${labels[i]}</a>`).join("")}</div>`;
    const tab = $("nav [aria-current]");
    tab.parentElement.scrollLeft =
      tab.offsetLeft - tab.parentElement.clientWidth / 2 + tab.offsetWidth / 2;
    render();
    window.scrollTo(0, 0);
  }
  const id = rest.join("/");
  depth = history.state?.depth || 0;
  const art =
    (k === "img" && Object.hasOwn(scans, id)) ||
    (k === "pic" && allArt.some((a) => a.pic === id));
  if (
    !(
      (k === "f" && Object.hasOwn(F, id)) ||
      (k === "p" && Object.hasOwn(db, id)) ||
      art
    )
  ) {
    detail.close();
    document.body.classList.remove("locked");
    return;
  }
  detail.className = art ? "viewer" : "";
  detail.innerHTML =
    `<div class="closebar">${depth > 1 ? `<button data-action="back" class="plain">${icon("back")} Back</button>` : "<span></span>"}<button class="icon" data-action="close" aria-label="Close details">${icon("close")}</button></div>` +
    (art
      ? large(k, id)
      : `<div class="body">${k === "f" ? fDetail(F[id]) : pDetail(db[id])}</div>`);
  if (!detail.open) detail.showModal();
  document.body.classList.add("locked");
  detail.scrollTop = 0;
  detail.querySelector('[data-action="close"]').focus({ preventScroll: true });
}
function show(token, replace = false) {
  const [kind, id] = token.split(":");
  history[replace ? "replaceState" : "pushState"](
    { depth: replace ? Math.max(1, depth) : depth + 1 },
    "",
    baseHash() + "/" + kind + "/" + id,
  );
  pop();
}
function close() {
  if (depth) history.go(-depth);
  else {
    history.replaceState(null, "", baseHash());
    pop();
  }
}
function change(dir) {
  if (detail.open && detail.classList.contains("viewer")) {
    show(neighbors[dir === 1 ? 1 : 0], true);
    return;
  }
  if (mode === "cinema") active += dir;
  if (mode === "calendar")
    focus =
      available[
        (available.indexOf(focus) + dir + available.length) % available.length
      ];
  render();
}
document.addEventListener("click", (event) => {
  const b = event.target.closest("button,[data-open]");
  if (!b) return;
  const d = b.dataset;
  if (d.open) {
    show(d.open);
    return;
  }
  if (b.id === "theme") {
    theme =
      document.documentElement.dataset.theme === "dark" ? "light" : "dark";
    tint();
    return;
  }
  if (b.id === "zoom" || d.action === "zoom") {
    $("#zoom").classList.toggle("zoomed");
    return;
  }
  if (d.action === "close") return close();
  if (d.action === "back") return history.back();
  if (d.action === "next" || d.action === "prev")
    return change(d.action === "next" ? 1 : -1);
  if (d.action === "more") max += 108;
  else if (d.action === "all") max = images.length;
  else if (d.action === "clear") {
    input.value = "";
    reset();
  } else if (d.filter !== undefined) {
    selector = d.filter;
    max = mode === "wall" ? 108 : 54;
  } else if (d.focus) focus = d.focus;
  else if (d.sort) order = order === d.sort ? "-" + d.sort : d.sort;
  else if (d.rotate) active += +d.rotate;
  else return;
  render();
});
document.addEventListener("change", (e) => {
  if (e.target.id === "order") order = e.target.value;
  else if (e.target.id === "focus") focus = e.target.value;
  else return;
  max = 54;
  render();
});
document.addEventListener("input", (e) => {
  if (e.target.id === "tile") {
    tile = +e.target.value;
    $(".wall,.gallery")?.style.setProperty("--tile", tile + "px");
  }
  if (e.target === input) {
    max = mode === "wall" ? 108 : 54;
    active = 0;
    focus = "";
    render();
    window.scrollTo(0, 0);
  }
});
detail.addEventListener("cancel", (e) => {
  e.preventDefault();
  close();
});
detail.addEventListener("click", (e) => {
  if (e.target === detail) {
    const r = detail.getBoundingClientRect();
    if (
      e.clientX < r.left ||
      e.clientX > r.right ||
      e.clientY < r.top ||
      e.clientY > r.bottom
    )
      close();
  }
});
document.addEventListener("keydown", (e) => {
  if (e.target.matches("input,select")) return;
  if (e.key === "/" && !detail.open) {
    e.preventDefault();
    input.focus();
  }
  if (
    detail.classList.contains("viewer") &&
    detail.open &&
    ["ArrowLeft", "ArrowRight"].includes(e.key)
  )
    change(e.key === "ArrowLeft" ? -1 : 1);
});
window.addEventListener("popstate", pop);
if (!location.hash) history.replaceState(null, "", "#cinema");
pop();
