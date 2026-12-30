const theme = document.getElementById("theme");
const root = document.documentElement;
const prefersDark = matchMedia("(prefers-color-scheme: dark)");
function setTheme(mode) {
  root.dataset.theme = mode;
  const dark = mode === "dark";
  document.querySelector(".brand img").src =
    "https://appz4fun.xbmc4lyfe.com/assets/glyphs/fel-dv" + (dark ? "-dark" : "") + ".svg";
  theme.setAttribute("aria-label", dark ? "Use light theme" : "Use dark theme");
}
setTheme(prefersDark.matches ? "dark" : "light");
theme.addEventListener("click", () => setTheme(root.dataset.theme === "dark" ? "light" : "dark"));
document.addEventListener("keydown", event => {
  if (event.key === "/" && !event.ctrlKey && !event.metaKey &&
      !event.altKey && !event.target.matches("input, select") &&
      !document.querySelector("dialog[open]")) {
    event.preventDefault();
    filter.focus();
  }
});

const distributor = document.getElementById("distributor");
const withReport = document.getElementById("with-report");
const kinds = document.querySelectorAll("button[data-kind]");
const cards = [...cardsView.querySelectorAll("[data-card]")];
const searchIndex = new Map(data.map((row, index) => [row, cards[index].dataset.search]));
const reports = new Set();
for (const row of data) {
  const {entry, report} = signals(row);
  const cuts = entry.editions || [];
  if (report || cuts.length) reports.add(row);
  for (const cut of cuts) {
    searchIndex.set(row, searchIndex.get(row)+' '+cut.title.toLowerCase());
  }
}
let kind = "all";

for (const label of [...new Set(data.map(row => row.studio).filter(Boolean))].sort()) {
  distributor.add(new Option(label, label));
}
const minimums = [...document.querySelectorAll("[data-rating]")];
const clearRatings = document.getElementById("clear-ratings");
function hasMinimum() {
  return minimums.some(input => input.value !== "");
}
function filterRatings() {
  clearRatings.disabled = !hasMinimum();
  applyFilters();
}
for (const input of minimums) input.addEventListener("input", filterRatings);
clearRatings.addEventListener("click", () => {
  for (const input of minimums) input.value = "";
  filterRatings();
});

function compareRows(a, b) {
  const column = columns[sortCol];
  const value = column[3] || column[1];
  return compareValues(value(a), value(b), sortAsc);
}

const cardsByRow = new Map(data.map((row, index) => [row, cards[index]]));
for (const [row, card] of cardsByRow) {
  const ratings = document.createElement("div");
  ratings.className = "card-ratings";
  ratings.innerHTML = ratingFields.map(([label, key, unit]) =>
    '<span>' + label + ' <b>' + formatRating(row, key, unit) + '</b></span>').join("");
  card.querySelector(".meta").after(ratings);
  ratings.insertAdjacentHTML("afterend", retail.button(row));
}
function sortCards() {
  data.slice().sort(compareRows).forEach((row, index) => {
    cardsByRow.get(row).style.order = index;
  });
}

function matches(row) {
  return (kind === "all" || row.media_type === kind)
    && (!distributor.value || row.studio === distributor.value)
    && (!withReport.checked || reports.has(row))
    && meetsMinimums(row.ratings, minimums)
    && (searchIndex.get(row).includes(filter.value.trim().toLowerCase()) || retail.matches(row));
}
function filteredRows() {
  return data.filter(matches);
}
function updateCount() {
  const count = cards.filter(card => !card.hidden).length;
  document.querySelector(".count").textContent =
    (count === data.length ? "" : count.toLocaleString() + " of ") +
    data.length.toLocaleString() + " confirmed Profile 7 FEL releases";
  document.getElementById("empty").hidden = count > 0;
}
for (const button of kinds) {
  button.querySelector("span").textContent = data.filter(row =>
    button.dataset.kind === "all" || row.media_type === button.dataset.kind).length.toLocaleString();
  button.addEventListener("click", () => {
    kind = button.dataset.kind;
    for (const item of kinds) item.setAttribute("aria-pressed", String(item === button));
    applyFilters();
  });
}
distributor.addEventListener("change", applyFilters);
withReport.addEventListener("change", applyFilters);
filter.addEventListener("input", applyFilters);

const compactSort = document.getElementById("compact-sort");
const order = document.getElementById("order");
const direction = document.getElementById("direction");
columns.forEach(([name], index) => {
  if (index !== 0) order.add(new Option(name, index));
});
function sortTable() {
  sortCol = Number(order.value);
  if (listView.style.display === "none") {
    updateSortControls();
    sortCards();
  } else {
    renderTable();
  }
}
order.addEventListener("change", sortTable);
direction.addEventListener("click", () => {
  sortAsc = !sortAsc;
  sortTable();
});
