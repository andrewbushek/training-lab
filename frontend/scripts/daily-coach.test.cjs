const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const ts = require("typescript");
const vm = require("node:vm");

function load(name) {
  const file = path.join(__dirname, "../lib", name + ".ts");
  const code = ts.transpileModule(fs.readFileSync(file, "utf8"), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 },
  }).outputText;
  const module = { exports: {} };
  vm.runInNewContext(code, { module, exports: module.exports, require: load, Date });
  return module.exports;
}
const {
  callFor,
  canReview,
  compareWeek,
  distance,
  evidence,
  runMeters,
  startHint,
  unknownYesterday,
  weekKey,
} = load("daily-coach");
const now = new Date(2026, 11, 8, 8, 20);
const sync = new Date(2026, 11, 8, 8, 6).toISOString();
const weekdays = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
function setup() {
  const meta = { lastSyncAt: sync, sample: true };
  const days = Array.from({ length: 14 }, (_, i) => {
    const title = ["Easy run", "Threshold", "Rest", "Easy run", "Rest", "Long run", "Rest"][i % 7];
    const rest = title === "Rest";
    return {
      date: "2026-12-" + String(7 + i).padStart(2, "0"),
      weekday: weekdays[i % 7],
      relation: i < 1 ? "past" : i === 1 ? "today" : "upcoming",
      sessions: [
        {
          title,
          sport: rest ? "rest" : "running",
          status: i === 0 ? "done" : "planned",
          distanceMeters: rest ? 0 : title === "Long run" ? 19312 : 6437,
        },
      ],
    };
  });
  const plan = (i) => ({
    weekStart: days[i].date,
    days: days.slice(i, i + 7),
    meta,
    preferences: { availableDays: weekdays.slice(), fullRestDays: ["Wednesday"], doubleDays: [] },
  });
  const current = plan(0),
    next = plan(7);
  const today = {
    date: "2026-12-08",
    meta,
    recent: [],
    session: days[1].sessions[0],
    sleep: { date: days[1].date, totalSleepSeconds: 27000 },
    wellness: { date: days[1].date },
    week: { days: current.days },
  };
  return { today, current, next, compare: () => compareWeek(today, current, next, now, false) };
}

test("matches the header's three-hour sync boundary even on the same day", () => {
  const { today } = setup();
  today.meta.lastSyncAt = new Date(now.getTime() - 3 * 3600000).toISOString();
  assert.equal(evidence(today, now).stale, false);
  assert.equal(evidence(today, new Date(now.getTime() + 1)).stale, true);
});
test("old weather or a missing route still loading says nothing about last night's sleep", () => {
  for (const lastSync of [
    { partial: true, warnings: ["weather_backfill"], progress: { coreComplete: true } },
    { partial: true, warnings: ["rate_limited"], progress: { coreComplete: true }, endpoints: [{ name: "activity-recording", ok: false }] },
    { partial: false, endpoints: [{ name: "spo2", ok: false }] },
  ]) {
    const { today } = setup();
    today.meta.lastSync = lastSync;
    const result = callFor(today, now);
    assert.equal(result.info.hasSleep, true);
    assert.match(result.info.label, /^Synced · Garmin/);
    assert.doesNotMatch(result.reason, /missing/);
  }
});
test("a stale sleep signal never overrides the dated plan", () => {
  for (const change of [
    (t) => (t.meta.lastSyncAt = null),
    (t) => (t.meta.lastSyncAt = new Date(2026, 11, 7, 23, 45).toISOString()),
    (t) => (t.meta.lastSyncAt = new Date(2026, 11, 8, 9).toISOString()),
    (t) => (t.meta.lastSync = { partial: true }),
    (t) => (t.meta.lastSync = { progress: { coreComplete: false } }),
    (t) => (t.meta.clientSnapshot = { failed: true }),
    (t) => (t.meta.clientSnapshot = { refreshing: true }),
    (t) => (t.sleep.date = "2026-12-07"),
    (t) => (t.sleep = null),
  ]) {
    const { today } = setup();
    today.sleep.totalSleepSeconds = 12000;
    today.brief = { date: today.date, headline: "Should not appear", call: "rest", sleepIncluded: true };
    change(today);
    const result = callFor(today, now);
    assert.equal(result.info.hasSleep, false);
    assert.equal(result.pick, "Keep");
    assert.doesNotMatch(result.reason, /Should not appear/);
  }
});
test("no silent miss, no edits to completed, mixed or race sessions", () => {
  const { today } = setup();
  today.week.days[0].sessions[0].status = "unrecorded";
  assert.ok(unknownYesterday(today));
  assert.doesNotMatch(callFor(today, now).reason, /marked yesterday missed/);
  assert.match(callFor(today, now, true).reason, /marked yesterday missed/);
  today.session.race = true;
  assert.ok(!canReview(today));
  today.session.race = false;
  today.session.status = "done";
  assert.ok(!canReview(today));
  today.session.status = "planned";
  today.week.days[1].sessions.push({ sport: "strength" });
  assert.ok(!canReview(today));
});
test("a short night removes reps in the draft and ignores a contradictory go headline", () => {
  const { today, current, compare } = setup();
  today.sleep.totalSleepSeconds = 17400;
  today.brief = { date: today.date, call: "go", sleepIncluded: true, headline: "Do the hard set." };
  const saved = JSON.stringify(current);
  const c = compare();
  assert.equal(c.pick, "Lighten");
  assert.doesNotMatch(c.recommendation.reason, /hard set/);
  assert.equal(distance(runMeters(c.options.Lighten.days[0])), "2.8 mi");
  assert.equal(distance(6437, "km"), "6.4 km");
  assert.equal(JSON.stringify(current), saved);
  assert.ok(c.options.Lighten.days.slice(1).every((d, i) => d === c.before[i + 1]));
});
test("a real seven-day window crosses Monday and a swap preserves running volume and full rest", () => {
  const { compare } = setup();
  const { before, options } = compare();
  assert.equal(before[6].date, "2026-12-14");
  assert.equal(before.length, 7);
  assert.equal(options.Move.blocked, "");
  assert.equal(options.Move.days[0].sessions[0].title, "Easy run");
  assert.equal(options.Move.days[2].sessions[0].title, "Threshold");
  assert.equal(options.Move.days[1], before[1]);
  const total = (days) => days.reduce((sum, d) => sum + runMeters(d), 0);
  assert.equal(total(options.Move.days), total(before));
  assert.equal(options.Keep.days, before);
});
test("a change in either week invalidates the captured plan and no hard day abuts a long run", () => {
  const { today, current, next, compare } = setup();
  const comparison = compare();
  next.days[0].sessions[0].distanceMeters += 100;
  assert.notEqual(comparison.keys[1], weekKey(next));
  current.days[4].sessions = [
    { sport: "running", title: "Long run", distanceMeters: 17800, status: "planned" },
  ];
  assert.ok(compare().options.Move.blocked);
  next.weekStart = "2026-12-15";
  assert.equal(compare(), null);
  next.weekStart = "2026-12-14";
  today.meta.clientSnapshot = { failed: true };
  assert.equal(compare(), null);
});
test("no swaps into a restricted, longer, hot, strength or occupied day", () => {
  for (const adjust of [
    (p) => (p.preferences.availableDays = []),
    (p) => (p.preferences.runDayMiles = { Thursday: 4 }),
    (p) => (p.preferences.datedRunMiles = { "2026-12-10": 4 }),
    (p) => (p.preferences.fullRestDays = ["Thursday"]),
    (p) => (p.preferences.strengthDays = ["Thursday"]),
    (p) => (p.preferences.doubleDays = ["Thursday"]),
    (p) => (p.days[3].sessions[0].distanceMeters += 1600),
    (p) => (p.days[3].sessions[0].status = "done"),
    (p) => (p.days[3].weather = { level: "hot" }),
    (p) => p.days[3].sessions.push({ sport: "strength" }),
  ]) {
    const { current, compare } = setup();
    adjust(current);
    assert.ok(compare().options.Move.blocked);
  }
});
test("no invented alarm, including when forecast timing is missing", () => {
  const { current } = setup(),
    d = current.days[1];
  d.weather = { start: "06:00" };
  assert.equal(startHint(d, current), "Start time open");
  current.forecast = { earliestStart: "08:55" };
  assert.equal(startHint(d, current), "Start time open");
  d.weather.start = "09:00";
  assert.equal(startHint(d, current), "09:00 local");
  d.weather.start = null;
  assert.equal(startHint(d, current), "Start time open");
});
test("Today and the suggested draft agree on the session distance without changing the saved workout", () => {
  for (const sleep of [null, 27000, 17400]) {
    const { today, compare } = setup();
    today.sleep = sleep ? { date: today.date, totalSleepSeconds: sleep } : null;
    const saved = today.session.distanceMeters;
    const result = compare();
    const next = result.options[result.pick].days[0];
    assert.equal(callFor(today, now).meters, runMeters(next));
    assert.equal(today.session.distanceMeters, saved);
    assert.equal(result.pick, sleep === 17400 ? "Lighten" : "Keep");
  }
});
test("a rest recommendation never displays the saved interval distance as its target", () => {
  const { today, compare } = setup();
  today.brief = { date: today.date, call: "rest", headline: "Rest today.", sleepIncluded: true };
  assert.equal(callFor(today, now).meters, 0);
  assert.equal(compare().options.Lighten.days[0].sessions[0].sport, "rest");
});


test("ride preference changes invalidate an open Index draft", () => {
  const { current } = setup();
  const before = weekKey(current);
  current.preferences.rideDays = { "Thursday": 45 };
  assert.notEqual(weekKey(current), before);
  const recurring = weekKey(current);
  current.preferences.datedRides = { "2026-12-10": 45 };
  assert.notEqual(weekKey(current), recurring);
});

test("Index review never replaces a run-and-ride day", () => {
  const { today, current, compare } = setup();
  current.days[1].sessions.push({ sport: "cycling", title: "Easy ride", durationMinutes: 45, status: "planned" });
  assert.equal(canReview(today), false);
  assert.equal(compare(), null);
});

test("draft choices preserve another day's ride and exclude bike distance from run totals", () => {
  const { current, compare } = setup();
  const ride = { sport: "cycling", title: "Easy ride", durationMinutes: 45, distanceMeters: 18000, status: "planned" };
  const day = current.days[3];
  const running = runMeters(day);
  day.sessions.push(ride);
  assert.equal(runMeters(day), running);
  const saved = JSON.stringify(current);
  const comparison = compare();
  for (const option of Object.values(comparison.options)) {
    const preserved = option.days.find(d => d.date === day.date);
    assert.equal(preserved, day);
    assert.equal(preserved.sessions[1], ride);
  }
  assert.equal(JSON.stringify(current), saved);
});


test("a changed workout prescription or heat instruction invalidates an Index draft", () => {
  const { current } = setup();
  const s = current.days[1].sessions[0];
  const base = weekKey(current);
  s.workoutSteps = ["3 x 0.68 mi at 6:19 /mi"];
  assert.notEqual(weekKey(current), base);
  const normal = weekKey(current);
  s.heatWorkoutSteps = ["3 x 0.68 mi at 6:44 /mi"];
  assert.notEqual(weekKey(current), normal);
  const hot = weekKey(current);
  s.workoutNote = "Scaled all segments to fit the day's allocation.";
  assert.notEqual(weekKey(current), hot);
});
