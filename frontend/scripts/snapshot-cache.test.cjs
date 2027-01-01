const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const test = require('node:test');
const ts = require('typescript');
const source = fs.readFileSync(path.join(__dirname, '../lib/snapshot-cache.ts'), 'utf8');
const moduleObject = { exports: {} };
vm.runInNewContext(ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 } }).outputText,
  { module: moduleObject, exports: moduleObject.exports, process: { env: {} } });
const { createSnapshotCache, SNAPSHOT_PREFIX, SNAPSHOT_MAX_AGE } = moduleObject.exports;
function setup() {
  const map = new Map(); let now = 1700000000000;
  const storage = { getItem: key => map.get(key), setItem: (key, value) => map.set(key, value), removeItem: key => map.delete(key), key: i => [...map.keys()][i], get length() { return map.size; } };
  const create = (scope = 'https://synthetic.test') => createSnapshotCache(() => storage, scope, () => now);
  const cache = create(); cache.setIdentity('synthetic-user-a');
  const authorize = (target = cache) => target.authorize(target.identity(), target.generation());
  const write = (path = '/today', target = cache) => target.write(path, { meta: { sample: false }, value: 'synthetic-training' }, target.identity(), target.generation());
  return { cache, create, map, storage, authorize, write, advance: ms => { now += ms; } };
}

test('private snapshots are memory-only until explicit device opt-in', () => {
  const t = setup(); assert.equal(t.cache.enabled(), false);
  assert.equal(t.cache.read('/today'), undefined); assert.equal(t.cache.setEnabled(true), false);
  t.authorize(); t.write(); assert.ok(t.cache.read('/today')); assert.equal(t.map.size, 0);
  assert.equal(t.cache.setEnabled(true), true); assert.equal(t.map.size, 1);
});

test('durable snapshots require successful server authorization in every new page session', () => {
  const t = setup(); t.authorize(); t.write(); t.cache.setEnabled(true);
  const reopened = t.create(); reopened.setIdentity('synthetic-user-a');
  assert.equal(reopened.enabled(), true); assert.equal(reopened.read('/today'), undefined);
  t.authorize(reopened); assert.equal(reopened.read('/today').data.value, 'synthetic-training');
});

test('UID and API origin namespaces cannot read another account or environment', () => {
  const t = setup(); t.authorize(); t.write(); t.cache.setEnabled(true);
  const other = t.create(); other.setIdentity('synthetic-user-b'); t.authorize(other);
  assert.equal(other.read('/today'), undefined); assert.equal(other.enabled(), false);
  const env = t.create('https://other.test'); env.setIdentity('synthetic-user-a'); t.authorize(env);
  assert.equal(env.read('/today'), undefined);
});

test('sign-out and account switch wipe durable data, memory and permission to restore', () => {
  for (const next of ['', 'synthetic-user-b']) {
    const t = setup(); t.authorize(); t.write(); t.cache.setEnabled(true);
    t.cache.setIdentity(next);
    assert.equal(t.map.size, 0); assert.equal(t.cache.read('/today'), undefined); assert.equal(t.cache.authorized(), false);
  }
});

test('denial/clear stops late responses from resurrecting private snapshots', () => {
  const t = setup(); t.authorize(); t.write(); t.cache.setEnabled(true);
  const generation = t.cache.generation(); t.cache.clear();
  assert.equal(t.cache.authorize('synthetic-user-a', generation), false);
  assert.equal(t.cache.write('/today', { private: true }, 'synthetic-user-a', generation), undefined);
  assert.equal(t.map.size, 0); assert.equal(t.cache.read('/today'), undefined);
});

test('mutations invalidate snapshots and reject pre-mutation in-flight requests while retaining opt-in', () => {
  const t = setup(); t.authorize(); t.write(); t.cache.setEnabled(true);
  const generation = t.cache.generation(); t.cache.invalidate();
  assert.equal(t.cache.read('/today'), undefined); assert.equal(t.cache.enabled(), true);
  assert.equal(t.cache.write('/today', { stale: true }, 'synthetic-user-a', generation), undefined);
});

test('expired and future-dated snapshots are rejected and purged at restore', () => {
  const t = setup(); t.authorize(); t.write(); t.cache.setEnabled(true); t.advance(SNAPSHOT_MAX_AGE);
  assert.equal(t.cache.read('/today'), undefined);
  const reopened = t.create(); reopened.setIdentity('synthetic-user-a'); t.authorize(reopened);
  assert.equal(reopened.read('/today'), undefined); assert.equal(Object.keys(JSON.parse([...t.map.values()][0]).entries).length, 0);
  t.write(); t.advance(-1000); assert.equal(t.cache.read('/today'), undefined);
});

test('notes, settings, detailed activities, media and Coach answers never persist', () => {
  const t = setup(); t.authorize(); t.cache.setEnabled(true);
  for (const path of ['/notes', '/settings', '/profile', '/plan', '/activities/private-id', '/media', '/coach']) { t.write(path); assert.ok(t.cache.read(path)); }
  assert.deepEqual(Object.keys(JSON.parse([...t.map.values()][0]).entries), []);
  t.write('/load?days=126'); assert.ok(JSON.parse([...t.map.values()][0]).entries['/load?days=126']);
});

test('query/range keys are independent and retention is bounded', () => {
  const t = setup(); t.authorize(); t.cache.setEnabled(true);
  for (let i = 1; i <= 40; i++) t.write(`/load?days=${i}`);
  const entries = JSON.parse([...t.map.values()][0]).entries;
  assert.equal(Object.keys(entries).length, 24); assert.equal(entries['/load?days=1'], undefined); assert.ok(entries['/load?days=40']);
});

test('corrupt, oversized and disabled storage cannot break loading', () => {
  const t = setup(); t.authorize(); t.cache.setEnabled(true);
  const key = [...t.map.keys()][0]; t.map.set(key, '{bad'); assert.equal(t.cache.enabled(), false);
  t.map.set(key, 'x'.repeat(2000001)); assert.equal(t.cache.enabled(), false); assert.equal(t.map.size, 0);
  const unavailable = createSnapshotCache(() => { throw Error('blocked'); }, 'test'); unavailable.setIdentity('u'); unavailable.authorize('u', unavailable.generation());
  assert.equal(unavailable.setEnabled(true), false); unavailable.write('/today', {}, 'u', unavailable.generation()); assert.ok(unavailable.read('/today'));
});

test('opting out removes persisted data without destroying current in-memory navigation', () => {
  const t = setup(); t.authorize(); t.write(); t.cache.setEnabled(true); t.cache.setEnabled(false);
  assert.equal(t.map.size, 0); assert.ok(t.cache.read('/today'));
});

test('where runs started and the training area stay in memory, never on the device', () => {
  const t = setup(); t.authorize();
  const save = (path, data) => t.cache.write(path, data, 'synthetic-user-a', t.cache.generation());
  save('/activities', { activities: [{ id: 'run', route: [[0, 0], [5, 5]], startLat: 12.34567, startLon: 76.54321 }] });
  save('/today', { raceBoard: { races: [{ id: 'race', scene: { place: 'Race City' } }], trainingScene: { place: 'Synthetic Park' } }, trainingScene: { place: 'Synthetic Park' }, recent: [{ id: 'run', startLat: 12.34567, scene: { place: 'Synthetic Park' } }] });
  t.cache.setEnabled(true);
  const stored = [...t.map.values()].join();
  assert.ok(stored.includes('"run"') && stored.includes('"race"') && stored.includes('Race City'));
  for (const secret of ['12.34567', '76.54321', 'Synthetic Park', 'startLat', 'trainingScene']) assert.ok(!stored.includes(secret), secret);
  assert.equal(t.cache.read('/activities').data.activities[0].startLat, 12.34567);
});
