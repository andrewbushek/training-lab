const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const ts = require('typescript');
const { PbfWriter } = require('pbf');

function load(file, extra = {}) {
  const code = ts.transpileModule(fs.readFileSync(path.join(__dirname, '../lib', file), 'utf8'), { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
  const exports = {};
  new Function('exports', 'require', 'fetch', code)(exports, (name) => (name === '@/lib/route-fit' ? load('route-fit.ts') : require(name)), extra.fetch);
  return exports;
}
const { fitRoute, startPoint } = load('route-fit.ts');
const map = load('street-map.ts');
const LANDMARK = { lat: -34.6037, lon: -58.3816 }; // A public monument.

// A tiny map square, written the way the service writes them.
const zigzag = (value) => (value << 1) ^ (value >> 31);
function shape(lines, close) {
  const out = []; let x = 0, y = 0;
  for (const line of lines) line.forEach(([px, py], index) => {
    if (index < 2) out.push(index === 0 ? 9 : ((line.length - 1) << 3) | 2);
    out.push(zigzag(px - x), zigzag(py - y)); x = px; y = py;
    if (close && index === line.length - 1) out.push(15);
  });
  return out;
}
function square(layers) {
  const pbf = new PbfWriter();
  for (const [name, features] of Object.entries(layers)) pbf.writeMessage(3, (_, layer) => {
    const keys = [], values = [];
    layer.writeVarintField(15, 2); layer.writeStringField(1, name);
    for (const [type, lines, properties] of features) layer.writeMessage(2, (_unused, feature) => {
      const tags = Object.entries(properties).flatMap(([key, value]) => {
        if (!keys.includes(key)) keys.push(key);
        return [keys.indexOf(key), values.push(value) - 1];
      });
      feature.writePackedVarint(2, tags); feature.writeVarintField(3, type); feature.writePackedVarint(4, shape(lines, type === 3));
    });
    for (const key of keys) layer.writeStringField(3, key);
    for (const value of values) layer.writeMessage(4, (_unused, item) => (typeof value === 'number' ? item.writeVarintField(5, value) : item.writeStringField(1, value)));
    layer.writeVarintField(5, 4096);
  });
  return pbf.finish();
}

test('a route is centered with north up, and streets use the same placement', () => {
  const fit = fitRoute([[0, 0], [1000, 500]], 300, 200, 20);
  assert.deepEqual(fit.project([500, 250]).map(Math.round), [150, 100]);
  assert.ok(fit.project([0, 500])[1] < fit.project([0, 0])[1]);
  const [a, , , d, e, f] = fit.matrix;
  const [x, y] = fit.project([700, 400]);
  assert.ok(Math.abs(a * 700 + e - x) < 1e-9 && Math.abs(d * -400 + f - y) < 1e-9);
  assert.ok(fit.box.west < 0 && fit.box.north > 500);
  assert.ok(Number.isFinite(fitRoute([[5, 5], [5, 5]], 100, 100, 16, 400).scale));
});

test('a start point needs two real coordinates', () => {
  assert.deepEqual(startPoint(0, 0), { lat: 0, lon: 0 });
  for (const [lat, lon] of [[null, null], [undefined, 1], [NaN, 0], ['-34', '-58'], [89, 0], [0, 181]]) assert.equal(startPoint(lat, lon), null);
});

test('map squares land where the runner was', () => {
  const [tile, ...rest] = map.tilesFor(LANDMARK, { west: -1, east: 1, south: -1, north: 1 }, 14);
  assert.equal(rest.length, 0);
  const [a, , , d, e, f] = map.tileMatrix(LANDMARK, tile, 4096);
  // The start is 0,0 in meters. Turn its spot in the square back into degrees with the standard web map formula.
  const column = tile.x + -e / a / 4096, row = tile.y + -f / d / 4096, world = 2 ** 14;
  assert.ok(Math.abs((column / world) * 360 - 180 - LANDMARK.lon) < 1e-6);
  const north = (Math.atan(Math.exp(Math.PI * (1 - (2 * row) / world))) * 360) / Math.PI - 90;
  assert.ok(Math.abs(north - LANDMARK.lat) * 111320 < 2, 'within two meters');
  const beside = map.tileMatrix(LANDMARK, { ...tile, x: tile.x + 1 }, 4096);
  assert.ok(Math.abs(e + a * 4096 - beside[4]) < 1e-6, 'neighbors share an edge');
});

test('detail follows the size of the run, and never asks for more than exists', () => {
  assert.equal(map.tileLevel(LANDMARK.lat, 5), 14);
  assert.ok(map.tileLevel(LANDMARK.lat, 300 / 20000) < map.tileLevel(LANDMARK.lat, 300 / 5000));
  const small = fitRoute([[0, 0], [8000, 6000]], 100, 100, 16, 400);
  assert.ok(map.tilesFor(LANDMARK, small.box, map.tileLevel(LANDMARK.lat, small.scale)).length <= 4);
  const large = fitRoute([[0, 0], [8000, 6000]], 350, 262, 36, 300);
  assert.ok(map.tilesFor(LANDMARK, large.box, map.tileLevel(LANDMARK.lat, large.scale, 0.4)).length <= 12);
});

test('a square becomes streets, water, parks and names, without tunnels', () => {
  const drawing = map.readTile(square({
    water: [[3, [[[0, 0], [100, 0], [100, 100], [0, 100]], [[20, 20], [20, 60], [60, 60]]], { class: 'ocean' }]],
    park: [[3, [[[10, 10], [20, 10], [20, 20]]], { class: 'public_park' }], [3, [[[0, 0], [9, 0], [9, 9]]], { class: 'protected_area' }]],
    transportation: [[2, [[[0, 5], [50, 5], [50, 90]]], { class: 'minor' }], [2, [[[0, 0], [9, 9]]], { class: 'minor', brunnel: 'tunnel' }], [2, [[[1, 1], [2, 2]]], { class: 'primary' }]],
    place: [[1, [[[40, 60]]], { class: 'suburb', name: 'Barrio', 'name:latin': 'Synthetic Park', rank: 12 }], [1, [[[1, 1]]], { class: 'country', name: 'Elsewhere' }]],
  }));
  assert.equal(drawing.extent, 4096);
  assert.equal(drawing.paths.water, 'M0 0l100 0 0 100 -100 0 zM20 20l0 40 40 0 z');
  assert.equal(drawing.paths.street, 'M0 5l50 0 0 85 ');
  assert.equal(drawing.paths.avenue, 'M1 1l1 1 ');
  assert.equal(drawing.paths.green, 'M10 10l10 0 0 10 z');
  assert.deepEqual(drawing.labels, [{ x: 40, y: 60, text: 'Synthetic Park', rank: 12 }]);
});

test('each square loads once, is retried after a failure, and never comes from anywhere else', async () => {
  const data = square({ water: [[3, [[[0, 0], [9, 0], [9, 9]]], { class: 'lake' }]] });
  const asked = []; let up = true, host = 'https://tiles.openfreemap.org/planet/1/{z}/{x}/{y}.pbf';
  const service = () => load('street-map.ts', { fetch: async (url, options) => {
    asked.push(url); assert.deepEqual(options, { credentials: 'omit', referrerPolicy: 'no-referrer' });
    if (url.endsWith('/planet')) return { ok: true, json: async () => ({ tiles: [host] }) };
    return { ok: up, arrayBuffer: async () => data.slice().buffer };
  } });
  const good = service(), id = { z: 3, x: 1, y: 2 };
  await Promise.all([good.loadTile(id), good.loadTile(id)]); await good.loadTile(id);
  assert.deepEqual(asked, ['https://tiles.openfreemap.org/planet', 'https://tiles.openfreemap.org/planet/1/3/1/2.pbf']);
  up = false; await assert.rejects(good.loadTile({ ...id, x: 2 }));
  up = true; assert.ok((await good.loadTile({ ...id, x: 2 })).paths.water);
  asked.length = 0; host = 'https://elsewhere.invalid/{z}/{x}/{y}.pbf';
  await assert.rejects(service().loadTile(id)); assert.equal(asked.length, 1);
});

test('place names keep clear of the route, of each other and of the edges', () => {
  const { placeLabels } = load('map-labels.ts');
  const down = [[100, 0], [100, 200]];
  // Clear of the route: stays put.
  assert.deepEqual(placeLabels([{ x: 200, y: 100, text: 'Harbour', rank: 1 }], down, 350, 260), [{ x: 200, y: 100, text: 'Harbour' }]);
  // Crossed by the route: steps just beside it, with the line outside its letters.
  const [beside] = placeLabels([{ x: 100, y: 100, text: 'Harbour', rank: 1 }], down, 350, 260);
  assert.ok(Math.abs(beside.x - 100) >= 7 * 3.6 && Math.abs(beside.x - 100) <= 44, `moved to ${beside.x}`);
  assert.equal(beside.y, 100);
  // Too long to step aside: left out rather than cut by the line.
  assert.deepEqual(placeLabels([{ x: 100, y: 100, text: 'A Very Long Neighbourhood Name', rank: 1 }], [[100, -500], [100, 700]], 350, 260), []);
  // On the start: clears the dot drawn there, not only the thin line leaving it.
  const [clear] = placeLabels([{ x: 100, y: 100, text: 'Harbour', rank: 1 }], [[100, 100], [300, 100]], 350, 260);
  assert.ok(Math.abs(clear.y - 4.5 - 100) >= 9 + 12, `moved to ${clear.y}`);
  // Long straight stretches count even when none of their ends is near the name.
  const lengths = Array.from({ length: 12 }, (_, index) => [[index % 2 ? 900 : -900, 40 + index * 16], [index % 2 ? -900 : 900, 40 + index * 16]]).flat();
  assert.deepEqual(placeLabels([{ x: 175, y: 130, text: 'Harbour', rank: 1 }], lengths, 350, 260), []);
  // The better known name wins the spot, a repeated name shows once, and none leave the frame.
  const crowd = placeLabels([
    { x: 200, y: 100, text: 'Second', rank: 9 }, { x: 200, y: 100, text: 'First', rank: 1 }, { x: 60, y: 200, text: 'First', rank: 2 }, { x: 349, y: 100, text: 'Edge of the map', rank: 0 },
  ], [], 350, 260);
  assert.deepEqual(crowd[0], { x: 200, y: 100, text: 'First' });
  assert.equal(crowd.filter(({ text }) => text === 'First').length, 1);
  assert.ok(crowd.every(({ x, text }) => x - text.length * 3.6 > 0 && x + text.length * 3.6 < 350));
  assert.ok(placeLabels(Array.from({ length: 30 }, (_, index) => ({ x: 60 + (index % 5) * 60, y: 30 + Math.floor(index / 5) * 34, text: `P${index}`, rank: index })), [], 350, 260).length <= 5);
});
