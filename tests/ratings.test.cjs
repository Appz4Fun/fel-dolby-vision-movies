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
