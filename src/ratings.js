// Shared by the table, cards, and compact sort controls.
function compareValues(left, right, ascending) {
  // Missing scores follow known scores in both directions.
  if (left == null || right == null) return Number(left == null) - Number(right == null);
  const normalize = value => typeof value === "number"
    ? value : String(value).replace(/<[^>]*>/g, "").toLowerCase();
  const x = normalize(left);
  const y = normalize(right);
  return (x < y ? -1 : x > y ? 1 : 0) * (ascending ? 1 : -1);
}

function meetsMinimums(ratings, inputs) {
  return inputs.every(input => {
    if (input.value === "") return true;
    const score = ratings[input.dataset.rating];
    return input.validity.valid && score != null && score >= input.valueAsNumber;
  });
}

if (typeof module !== "undefined") module.exports = {compareValues, meetsMinimums};
