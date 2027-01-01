const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const test = require('node:test');
const ts = require('typescript');
const code = ts.transpileModule(fs.readFileSync(path.join(__dirname, '../lib/races.ts'), 'utf8'), { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
const context = vm.createContext({ exports: {} });
vm.runInContext(code, context);
const { checkpoints, countdown, daysUntil, localToday, raceDistance, splitRaces } = context.exports;

test('the countdown counts calendar days on this device', () => {
  assert.equal(localToday(new Date(2026, 11, 31, 23, 59)), '2026-12-31');
  assert.equal(daysUntil('2027-01-01', '2026-12-31'), 1);
  assert.equal(daysUntil('2027-04-18', '2026-12-08'), 131);
  assert.equal(countdown(0).figure, 'Today');
  assert.equal(countdown(1).unit, 'day');
});
test('race day is still upcoming; past races are newest first', () => {
  const races = ['2027-05-01', '2026-01-01', '2026-12-31', '2026-06-01'].map(date => ({ id: date, date }));
  const { upcoming, past } = splitRaces(races, '2026-12-31');
  assert.equal(upcoming.map(race => race.id).join(), '2026-12-31,2027-05-01');
  assert.equal(past.map(race => race.id).join(), '2026-06-01,2026-01-01');
});
test('distances read as a runner would say them', () => {
  assert.equal(raceDistance({ distanceKm: 42.195 }), 'Marathon');
  assert.equal(raceDistance({ distanceKm: 21.1 }), 'Half marathon');
  assert.equal(raceDistance({ distanceKm: 10 }), '10 km');
  assert.equal(raceDistance({ sport: 'triathlon', distanceKm: 113, legs: [{ sport: 'cycling', distanceKm: 90 }] }), 'Half triathlon');
});
test('checkpoints follow an even goal pace and need a goal', () => {
  const marathon = checkpoints({ distanceKm: 42.195, goalSeconds: 11400 });
  assert.equal(marathon.map(mark => mark.label).join(), '10 km,Half,30 km,Finish');
  assert.equal(marathon[1].seconds, 5700);
  assert.equal(marathon[3].seconds, 11400);
  assert.equal(checkpoints({ distanceKm: 5, goalSeconds: 1200 }).map(mark => mark.label).join(), 'Finish');
  assert.equal(checkpoints({ distanceKm: 42.195, goalSeconds: null }).length, 0);
  assert.equal(checkpoints({ sport: 'triathlon', distanceKm: 113, goalSeconds: 18000 }).length, 0);
});
