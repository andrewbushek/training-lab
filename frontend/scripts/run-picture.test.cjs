const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const test = require('node:test');
const ts = require('typescript');
const React = require('react');
const { renderToStaticMarkup } = require('react-dom/server');

const load = (file, mocks = {}) => { const context = vm.createContext({ exports: {}, require: name => mocks[name] ?? require(name) }); vm.runInContext(ts.transpileModule(fs.readFileSync(path.join(__dirname, file), 'utf8'), { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX } }).outputText, context); return context.exports; };
const { dayTotal, isSideRun, mainSession } = load('../lib/day.ts');
const fit = load('../lib/route-fit.ts');

const run = (id, meters, more = {}) => ({ id, date: '2026-12-31', sport: 'running', name: id, distanceMeters: meters, durationSeconds: meters * 0.3, ...more });
const day = [run('cool-down', 1290), run('main', 9980), run('warm-up', 1130), run('surf', 2400, { sport: 'surfing', durationSeconds: 6000 }), run('yesterday', 21000, { date: '2026-12-30' })];

test('a day is about its longest run, or its longest session when nobody ran', () => {
  assert.equal(mainSession(day, '2026-12-31').id, 'main');
  assert.equal(mainSession(day.filter(row => row.sport !== 'running').concat(run('lift', 0, { sport: 'strength', durationSeconds: 1800 })), '2026-12-31').id, 'surf');
  assert.equal(mainSession(day, '2026-12-29'), undefined);
});
test('warm-ups and cool-downs fold into their run, and a real double does not', () => {
  assert.equal(day.filter(row => !isSideRun(row, day)).map(row => row.id).join(), 'main,surf,yesterday');
  const double = [run('morning', 10000), run('evening', 6000)];
  assert.ok(!double.some(row => isSideRun(row, double)));
});
test('several runs in a day add up, and one run says nothing twice', () => {
  const miles = meters => (meters / 1609.344).toFixed(1);
  assert.equal(dayTotal(day, '2026-12-31', miles), '7.7 mi today over 3 runs');
  assert.equal(dayTotal(day, '2026-12-30', miles), '');
});
test('a route keeps clear of the sides and of the top by different amounts', () => {
  const points = [[0, 0], [1000, 0], [1000, 4000]];
  const { project } = fit.fitRoute(points, 300, 200, [88, 22]);
  const [xs, ys] = [0, 1].map(axis => points.map(project).map(point => point[axis]));
  assert.ok(Math.min(...xs) >= 88 && Math.max(...xs) <= 212 && Math.abs(Math.min(...ys) - 22) < 0.01 && Math.abs(Math.max(...ys) - 178) < 0.01);
  assert.deepEqual(fit.fitRoute(points, 100, 100, 16).matrix, fit.fitRoute(points, 100, 100, [16, 16]).matrix);
});

const photo = { id: 'synthetic', subject: 'Synthetic Park', focus: '60% 45%', own: true };
const picture = (activity, { src, ...props } = { src: 'blob:photo' }) => {
  const { RunPicture } = load('../components/RunPicture.tsx', {
    react: React, '@/lib/route-fit': fit, '@/lib/photos': { usePhoto: wanted => (wanted ? src : null) },
    '@/components/RouteShape': { useNearScreen: () => ({ ref: { current: null }, near: true }) }, '@/components/StreetMap': { StreetMap: () => null },
  });
  return renderToStaticMarkup(React.createElement(RunPicture, { activity: { ...run('main', 9980), ...activity }, ...props }));
};
const route = [[0, 0], [300, 900], [100, 2000]];

test('a run shows its place and its map in one frame, and only the main card can slide', () => {
  const both = picture({ route, scene: { id: 'a', place: 'A', photo } }, { src: 'blob:photo', slide: true });
  assert.match(both, /data-both/); assert.match(both, /<img src="blob:photo" alt=""/); assert.match(both, /Synthetic Park/); assert.match(both, /aria-label="Route of main"/);
  assert.match(both, /type="range"[^>]*aria-label="[^"]+"/);
  assert.doesNotMatch(picture({ route, scene: { id: 'a', place: 'A', photo } }), /type="range"|run-knob/);
});
test('with only one of the two, that one fills the frame, and with neither there is none', () => {
  const place = picture({ route: null, scene: { id: 'a', place: 'A', photo } }, { src: 'blob:photo', slide: true });
  assert.match(place, /<img/); assert.doesNotMatch(place, /data-both|run-map|type="range"/);
  for (const map of [picture({ route }), picture({ route, scene: { id: 'a', place: 'A', photo } }, { src: null })]) { assert.match(map, /run-map/); assert.doesNotMatch(map, /data-both|run-photo/); }
  assert.equal(picture({ route: [[0, 0]], scene: null }), '');
  // While the photo is on its way its side is already there, so nothing jumps.
  const waiting = picture({ route, scene: { id: 'a', place: 'A', photo } }, { src: undefined });
  assert.match(waiting, /data-both.*Synthetic Park/); assert.doesNotMatch(waiting, /<img/);
});
