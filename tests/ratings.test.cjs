const {test} = require("node:test");
const assert = require("node:assert/strict");
const {compareValues, meetsMinimums} = require("../src/ratings.js");

test("numeric scores, missing last and stable ties in both directions", () => {
  const values = [undefined, 0, 100, 9, 8.2, null, 9];
  function order(ascending) {
    return values.map((_, i) => i).sort((a, b) => compareValues(values[a], values[b], ascending));
  }
  assert.deepEqual(order(false), [2, 3, 6, 4, 1, 0, 5]);
  assert.deepEqual(order(true), [1, 4, 3, 6, 2, 0, 5]);
  assert.equal(compareValues("<a>Bee</a>", "apple", true), 1);
  assert.equal(compareValues("2026", "2025", false), -1);
});

test("minimums are inclusive and all active fields must match", () => {
  const input = (rating, value, valid = true) => ({
    dataset: {rating}, value: String(value), valueAsNumber: Number(value), validity: {valid}
  });
  const filters = [input("imdb", 7.1), input("tomatoes", 0), input("metacritic", "")];
  assert.equal(meetsMinimums({imdb: 7.1, tomatoes: 0}, filters), true);
  assert.equal(meetsMinimums({imdb: 7.1}, filters), false);
  assert.equal(meetsMinimums({imdb: 7, tomatoes: 100}, filters), false);
  assert.equal(meetsMinimums({imdb: 9}, [input("imdb", -1, false)]), false);
  assert.equal(meetsMinimums({}, [input("imdb", "")]), true);
});

const {retailIndex, retailLabel} = require("../src/retail.js");
const products = require("../data/retail/products.json");
const sets = require("../data/retail/sets.json");
const index = retailIndex({products, sets, notes: {}}, [
  {movie_title: "Resident Evil", bluray_url: products["422837"].url},
  {movie_title: "Resident Evil", bluray_url: ""},
  {movie_title: "Deathstalker", bluray_url: products["389268"].url},
]);

test("package joins require the exact URL and never confirm related listings", () => {
  assert.equal(index.all.length, new Set([...Object.keys(products), ...Object.keys(sets)]).size);
  assert.equal(index.byUrl.size, index.all.length);
  assert.equal(index.all.filter(item => item.releases.length).length, 2);
  assert.deepEqual(index.entries.get("422837").releases, ["Resident Evil"]);
  const box = index.entries.get("389267");
  assert.deepEqual(box.releases, []);
  assert.deepEqual(box.components, ["389268", "389269"]);
  assert.equal(box.identifiers.catalog_number, "1000856540");
  assert.equal(box.evidence, "artwork");
});

test("every recorded code, variant and box is searchable without dropping zeros", () => {
  for (const item of index.all) {
    for (const group of [item.identifiers, item.set_identifiers, ...Object.values(item.variants || {})]) {
      for (const code of Object.values(group || {})) {
        assert.ok(index.matching(code).includes(item), item.id);
      }
    }
    for (const box of item.boxes) {
      assert.ok(box.components.includes(item.id));
      if (box.identifiers) assert.ok(index.matching(box.identifiers.gtin).includes(item));
    }
    assert.ok(!retailLabel(item).includes("undefined"));
  }
  assert.ok(index.matching("0 43396-651623").includes(index.entries.get("422837")));
  assert.ok(index.matching("sqex20087-8").includes(index.entries.get("SQEX-20087-8")));
  assert.ok(index.matching("cc3685uhdbd").includes(index.entries.get("384156")));
  assert.equal(index.matching("---").length, 0);
});

test("labels distinguish product, shared, variant and missing barcodes", () => {
  for (const [id, label] of Object.entries({
    "422837": "CA · 043396651623", "331119": "Set · 191329242780",
    "389267": "Box · 826663255249", "185991": "3 box sets",
    "374113": "Compare variants", "302795": "Bundle details", "231565": "Barcode unknown",
  })) assert.equal(retailLabel(index.entries.get(id)), label);
});
