const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const ts = require("typescript");

const source = fs.readFileSync(path.join(__dirname, "../lib/chart-data.ts"), "utf8");
const code = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
const chartModule = { exports: {} };
new Function("exports", "module", code)(chartModule.exports, chartModule);
const { mondayStart, monthMarks, weightedPace, fillDates, METERS_PER_MILE } = chartModule.exports;

test("weeks start on Monday across a year boundary", () => {
  assert.equal(mondayStart("2027-01-01"), "2026-12-28");
  assert.equal(mondayStart("2027-01-04"), "2027-01-04");
});

test("pace is distance weighted and expressed in seconds per mile", () => {
  // Two km at 300 sec/km and one km at 360 sec/km average 320 sec/km.
  assert.ok(Math.abs(weightedPace(960, 3000) - 320 * METERS_PER_MILE / 1000) < 1e-9);
  assert.equal(weightedPace(0, 0), null);
});

test("missing days remain gaps across a year boundary", () => {
  const rows = fillDates([{ date: "2026-12-31", value: 7 }, { date: "2027-01-02", value: 9 }], 3, "2027-01-02");
  assert.deepEqual(rows.map(row => row.date), ["2026-12-31", "2027-01-01", "2027-01-02"]);
  assert.equal(rows[1].value, undefined);
});

test("month names under weekly bars never run into each other", () => {
  const from = (start, count) => Array.from({ length: count }, (_, week) => new Date(Date.parse(`${start}T00:00:00Z`) + week * 7 * 864e5).toISOString().slice(0, 10));
  // One December week, then January: only January is named, since "Dec" would run into it.
  assert.deepEqual(monthMarks(from("2026-12-28", 7)), ["", "Jan", "", "", "", "Feb", ""]);
  assert.deepEqual(monthMarks(from("2026-12-21", 4)), ["Dec", "", "Jan", ""]);
  // The last bar has room on its left, and the same month a year later is named again.
  assert.deepEqual(monthMarks(["2027-03-22", "2027-03-29", "2027-04-05"]), ["Mar", "", "Apr"]);
  assert.deepEqual(monthMarks(["2026-04-06", "2026-04-13", "2027-04-05", "2027-04-12"]), ["Apr", "", "Apr", ""]);
  assert.deepEqual(monthMarks(["2026-12-28"]), ["Dec"]);
  assert.deepEqual(monthMarks([]), []);
});
