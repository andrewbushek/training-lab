// Synthetic requests and DOM doubles only. Never contacts Garmin/Firebase.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const test = require('node:test');
const ts = require('typescript');
const root = path.join(__dirname, '..');
function load(file, globals = {}, overrides = {}) {
  const code = ts.transpileModule(fs.readFileSync(path.join(root, file), 'utf8'), { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020, jsx: ts.JsxEmit.ReactJSX } }).outputText;
  const module = { exports: {} };
  vm.runInNewContext(code, { module, exports: module.exports, require: name => overrides[name] || (name === '@/components/Logo' ? load('components/Logo.tsx') : require(name)), Event, ...globals });
  return module.exports;
}
const settle = async () => { for (let i = 0; i < 5; i++) await new Promise(resolve => setImmediate(resolve)); };
function setup(fetcher) {
  const window = new EventTarget();
  window.__trainingLabAuth = { currentUser: { uid: 'synthetic' } };
  let events = 0;
  window.addEventListener('training-lab-data-refresh', () => events++);
  const refresh = load('lib/refresh.ts', { window }, { react: { useSyncExternalStore: (_subscribe, snapshot) => snapshot() }, '@/lib/api': { authenticatedFetch: fetcher }, '@/lib/sync-message': { syncMessage: () => 'Updated.' } });
  return { window, refresh, events: () => events };
}
test('simultaneous refresh requests share one operation and notify once', async () => {
  let resolve, calls = 0;
  const s = setup(async (path, options) => { calls++; assert.equal(path, '/sync?force=true'); assert.equal(options.method, 'POST'); return new Promise(r => { resolve = r; }); });
  const first = s.refresh.refreshTrainingData();
  assert.equal(s.refresh.refreshTrainingData(), first);
  assert.equal(s.refresh.useRefresh().busy, true);
  await Promise.resolve();
  assert.equal(calls, 1);
  resolve(new Response('{}'));
  await first;
  assert.equal(s.events(), 1);
  assert.equal(s.refresh.useRefresh().busy, false);
  await settle(); // the background run read (rejected by this double) has finished
  assert.equal(s.refresh.useRefresh().note, 'Updated.');
});
test('after a sync Coach reads new runs in the background and reports only when it read some', async () => {
  let finishRead; const paths = [];
  const s = setup(async (path, options) => {
    paths.push(path);
    if (path === '/sync?force=true') return new Response('{}');
    assert.equal(options.method, 'POST'); assert.equal(options.body, '{}');
    return new Promise(r => { finishRead = r; });
  });
  await s.refresh.refreshTrainingData();
  assert.deepEqual(paths, ['/sync?force=true', '/runs/read']);
  assert.equal(s.refresh.useRefresh().busy, false); // the sync never waits for the read
  assert.match(s.refresh.useRefresh().note, /Coach is reading your new runs/);
  assert.equal(s.events(), 1);
  finishRead(new Response(JSON.stringify({ read: 2, remaining: 0 })));
  await settle();
  assert.equal(s.refresh.useRefresh().note, 'Coach read 2 new runs.');
  assert.equal(s.events(), 2);
  for (const reply of [() => new Response(JSON.stringify({ read: 0, remaining: 0 })), () => new Response('{}', { status: 500 }), () => { throw Error('offline'); }]) {
    const quiet = setup(async path => path === '/sync?force=true' ? new Response('{}') : reply());
    await quiet.refresh.refreshTrainingData(); await settle();
    assert.equal(quiet.refresh.useRefresh().note, 'Updated.');
    assert.equal(quiet.events(), 1);
  }
});
test('sample sync never asks Coach to read runs', async () => {
  const paths = [];
  const s = setup(async path => { paths.push(path); return new Response(JSON.stringify({ sample: true })); });
  await s.refresh.refreshTrainingData(); await settle();
  assert.deepEqual(paths, ['/sync?force=true']);
});
test('automatic refresh only for stale live data, at most once per half hour', () => {
  const s = setup(async () => new Response('{}'));
  const now = Date.parse('2026-11-24T12:00:00Z');
  const base = { now, lastAutoAt: 0, live: true, signedIn: true, busy: false, visible: true };
  const hoursAgo = h => new Date(now - h * 3600000).toISOString();
  assert.equal(s.refresh.shouldAutoRefresh({ ...base, lastSyncAt: hoursAgo(4) }), true);
  assert.equal(s.refresh.shouldAutoRefresh({ ...base, lastSyncAt: null }), true);
  assert.equal(s.refresh.shouldAutoRefresh({ ...base, lastSyncAt: hoursAgo(2) }), false);
  for (const off of [{ live: false }, { signedIn: false }, { busy: true }, { visible: false }, { lastAutoAt: now - 29 * 60000 }])
    assert.equal(s.refresh.shouldAutoRefresh({ ...base, ...off, lastSyncAt: hoursAgo(4) }), false);
  assert.equal(s.refresh.shouldAutoRefresh({ ...base, lastAutoAt: now - 31 * 60000, lastSyncAt: hoursAgo(4) }), true);
});
test('network failure clears busy and permits retry', async () => {
  let fail = true;
  const s = setup(async () => { if (fail) throw Error('offline'); return new Response('{}'); });
  await s.refresh.refreshTrainingData();
  assert.match(s.refresh.useRefresh().note, /could not reach/);
  assert.equal(s.refresh.useRefresh().busy, false);
  assert.equal(s.events(), 0);
  fail = false;
  await s.refresh.refreshTrainingData();
  assert.equal(s.events(), 1);
});
test('sample and API errors do not dispatch successful refresh', async () => {
  for (const detail of ['Sample mode', 'Slow down', 'No Garmin key is configured on the server.']) {
    const s = setup(async () => new Response(JSON.stringify({ detail }), { status: 429 }));
    await s.refresh.refreshTrainingData();
    assert.equal(s.events(), 0);
    // Raw server wording is never shown; unknown errors get a plain next step.
    assert.match(s.refresh.useRefresh().note, detail === 'Sample mode' ? /not connected/ : /^Couldn’t refresh\. Try again in a minute\.$/);
  }
});
test('account change suppresses previous refresh result and data notification', async () => {
  let resolve;
  const s = setup(() => new Promise(r => { resolve = r; }));
  const pending = s.refresh.refreshTrainingData();
  await Promise.resolve();
  s.window.__trainingLabAuth.currentUser = { uid: 'different' };
  resolve(new Response('{}'));
  await pending;
  assert.equal(s.events(), 0);
  assert.equal(s.refresh.useRefresh().note, '');
});
const pull = load('lib/pull-refresh.ts');
test('pull requires deliberate downward distance and abandons horizontal/upward intent', () => {
  const initial = { x: 0, y: 0, distance: 0, locked: false };
  assert.equal(pull.movePull(initial, 40, 10), null);
  assert.equal(pull.movePull(initial, 0, -10), null);
  assert.equal(pull.movePull(initial, 2, 8).locked, false);
  assert.ok(pull.movePull(initial, 2, 100).distance < pull.PULL_THRESHOLD);
  assert.ok(pull.movePull(initial, 2, 140).distance >= pull.PULL_THRESHOLD);
  assert.equal(pull.movePull(initial, 2, 1000).distance, 110);
});
test('pull excludes interactive targets, nested scrollers and pages away from top', () => {
  class Element { constructor(parent = null) { this.parentElement = parent; this.scrollTop = 0; this.scrollHeight = this.clientHeight = 100; this.scrollWidth = this.clientWidth = 100; this.css = {}; } closest() { return this.interactive; } contains() { return true; } }
  const window = { scrollY: 0 };
  const helper = load('lib/pull-refresh.ts', { Element, window, getComputedStyle: node => node.css });
  const page = new Element(); const child = new Element(page);
  assert.equal(helper.canStartPull(child, page), true);
  child.interactive = true;
  assert.equal(helper.canStartPull(child, page), false);
  // Links, buttons, summaries and icons cover most of a screen: a pull may start on them.
  const source = fs.readFileSync(path.join(root, 'lib/pull-refresh.ts'), 'utf8');
  const blocked = source.match(/target\.closest\("([^"]+)"\)/)[1].split(',');
  for (const allowed of ['a', 'button', 'summary', 'svg']) assert.ok(!blocked.includes(allowed), allowed);
  for (const kept of ['input', 'textarea', 'select', '[data-no-pull-refresh]']) assert.ok(blocked.includes(kept), kept);
  child.interactive = false; child.css.overflowX = 'auto'; child.scrollWidth = 200;
  assert.equal(helper.canStartPull(child, page), false);
  child.scrollWidth = 100; page.scrollTop = 1;
  assert.equal(helper.canStartPull(child, page), false);
  page.scrollTop = 0; window.scrollY = 1;
  assert.equal(helper.canStartPull(child, page), false);
});
const syncText = load('lib/sync-message.ts');
function renderShell(props, pullState = {}) {
  const React = require('react');
  const { renderToStaticMarkup } = require('react-dom/server');
  const { Shell } = load('components/Shell.tsx', { Date, setInterval: () => 0, clearInterval() {} }, {
    'next/link': { default: ({ children, ...rest }) => React.createElement('a', rest, children) },
    'next/navigation': { usePathname: () => '/' },
    '@/lib/format': { longDate: () => 'test date' },
    '@/components/ThemeSwitch': { ThemeSettings: () => null },
    '@/components/RefreshButton': { RefreshButton: () => null },
    '@/components/usePullRefresh': { usePullRefresh: () => ({ ref: null, distance: 0, ready: false, busy: false, note: '', ...pullState }) },
    '@/components/useAutoRefresh': { useAutoRefresh() {} },
    '@/lib/refresh': { refreshTrainingData() {} },
    '@/lib/sync-message': syncText,
  });
  return renderToStaticMarkup(React.createElement(Shell, props, 'Synthetic page'));
}
test('header says when Garmin last synced, as a button, and warns after three hours', () => {
  const now = Date.parse('2026-11-24T18:00:00');
  const ago = minutes => new Date(now - minutes * 60000).toISOString();
  assert.deepEqual({ ...syncText.syncedLabel(ago(1), now) }, { text: 'Synced just now', stale: false });
  assert.deepEqual({ ...syncText.syncedLabel(ago(12), now) }, { text: 'Synced 12m ago', stale: false });
  assert.deepEqual({ ...syncText.syncedLabel(ago(179), now) }, { text: 'Synced 2h ago', stale: false });
  assert.deepEqual({ ...syncText.syncedLabel(ago(200), now) }, { text: 'Synced 3h ago', stale: true });
  assert.deepEqual({ ...syncText.syncedLabel(ago(20 * 60), now) }, { text: 'Synced yesterday', stale: true });
  assert.deepEqual({ ...syncText.syncedLabel(ago(3 * 24 * 60), now) }, { text: 'Synced 3d ago', stale: true });
  assert.deepEqual({ ...syncText.syncedLabel(null, now) }, { text: 'Not synced yet', stale: true });
  const live = { athleteName: 'Synthetic', asOf: '2026-01-01', sample: false };
  const fresh = renderShell({ source: 'api', meta: { ...live, lastSyncAt: new Date().toISOString() } });
  assert.match(fresh, /<button type="button" class="status-dot" data-state="live"[^>]*>Synced just now<\/button>/);
  assert.doesNotMatch(fresh, /Up to date/);
  const old = renderShell({ source: 'api', meta: { ...live, lastSyncAt: new Date(Date.now() - 5 * 3600000).toISOString() } });
  assert.match(old, /<button type="button" class="status-dot" data-state="stale"[^>]*>Synced 5h ago<\/button>/);
  // The other states stay plain text.
  assert.match(renderShell({ source: 'api', meta: { ...live, sample: true } }), /<span class="status-dot" data-state="sample">Sample data<\/span>/);
  assert.match(renderShell({ source: 'loading' }), /<span class="status-dot" data-state="loading">Loading<\/span>/);
  assert.match(renderShell({ source: 'error' }), /<span class="status-dot" data-state="error">Offline<\/span>/);
  assert.match(renderShell({ source: 'api', meta: { ...live, clientSnapshot: { savedAt: 1, refreshing: true } } }), /data-state="live">Updating<\/span>/);
  assert.doesNotMatch(renderShell({ source: 'error' }), /No sample data has been substituted/);
});
test('a running refresh shows under the header, not only inside More', () => {
  const meta = { athleteName: 'Synthetic', asOf: '2026-01-01', sample: false, lastSyncAt: new Date().toISOString() };
  assert.match(renderShell({ source: 'api', meta }, { busy: true, note: 'Refreshing Garmin data…' }), /<p class="sync-status" role="status" aria-live="polite">Refreshing Garmin data…<\/p>/);
  // A message left over from another page is not repeated here.
  assert.match(renderShell({ source: 'api', meta }, { note: 'Old result.' }), /<p class="sync-status" role="status" aria-live="polite"><\/p>/);
  const css = fs.readFileSync(path.join(root, 'app/design-system.css'), 'utf8');
  assert.match(css, /\.sync-status \{[^}]*font-size: 1[3-9]px/);
});
test('navigation renders visible phone labels and accessible header More control', () => {
  const React = require('react');
  const { renderToStaticMarkup } = require('react-dom/server');
  const { Shell } = load('components/Shell.tsx', { Date, setInterval: () => 0, clearInterval() {} }, {
    '@/components/useAutoRefresh': { useAutoRefresh() {} },
    '@/lib/refresh': { refreshTrainingData() {} },
    'next/link': { default: ({ children, ...props }) => React.createElement('a', props, children) },
    'next/navigation': { usePathname: () => '/coach' },
    '@/lib/format': { longDate: () => 'test date' },
    '@/components/ThemeSwitch': { ThemeSwitch: () => null, ThemeSettings: () => null },
    '@/components/RefreshButton': { RefreshButton: () => React.createElement('button', null, 'Refresh Garmin data') },
    '@/components/usePullRefresh': { usePullRefresh: () => ({ ref: null, distance: 0, ready: false, note: '' }) },
    '@/lib/sync-message': { syncMessage: () => 'Sync status.', syncedLabel: () => ({ text: 'Synced just now', stale: false }) },
    '@/components/MediaCapture': { VoiceCapture: () => null, MicIcon: () => null },
    '@/lib/media-validation': { contextForPath: () => 'coach' },
  });
  const html = renderToStaticMarkup(React.createElement(Shell, { source: 'api', meta: { athleteName: 'Synthetic', asOf: '2026-01-01' } }, 'Synthetic page'));
  for (const label of ['Today', 'Plan', 'Coach', 'Training', 'Meals']) assert.ok(html.includes(`<span>${label}</span>`));
  for (const label of ['Energy', 'Load', 'Fitness', 'Recovery', 'Notes', 'Settings']) assert.ok(html.includes(`>${label}</a>`));
  assert.equal((html.match(/aria-haspopup="dialog"/g) || []).length, 1);
  assert.match(html, /<dialog[^>]*aria-labelledby="more-title"/);
  assert.match(html, /aria-label="Close More"/);
  assert.match(html, /Refresh Garmin data/);
  assert.match(html, /class="tab-coach active"[^>]*aria-label="Coach"/); // Coach is the raised centre tab
  assert.match(html, /M5 10v2a7 7 0 0 0 14 0v-2/); // microphone: talking is the main action
});
test('touch hook releases once, cancels multi-touch and cancelled gestures, and cleans up', () => {
  const handlers = new Map(); let cleanup, refreshes = 0, distance = 0;
  const page = { scrollTop: 0, addEventListener: (name, fn) => handlers.set(name, fn), removeEventListener: name => handlers.delete(name) };
  const { usePullRefresh } = load('components/usePullRefresh.ts', { window: { scrollY: 0 } }, {
    react: { useRef: () => ({ current: page }), useState: () => [0, value => { distance = value; }], useEffect: fn => { cleanup = fn(); } },
    '@/lib/pull-refresh': { ...pull, canStartPull: () => true },
    '@/lib/refresh': { useRefresh: () => ({ busy: false, note: '' }), refreshTrainingData: () => { refreshes++; } },
  });
  usePullRefresh(false);
  const touch = (y, count = 1) => ({ touches: Array.from({ length: count }, () => ({ clientX: 0, clientY: y })), cancelable: true, preventDefault() { this.prevented = true; } });
  handlers.get('touchstart')(touch(0));
  const move = touch(150); handlers.get('touchmove')(move);
  assert.equal(move.prevented, true); assert.ok(distance >= 72);
  handlers.get('touchend')(); handlers.get('touchend')(); assert.equal(refreshes, 1);
  handlers.get('touchstart')(touch(0)); handlers.get('touchmove')(touch(150)); handlers.get('touchcancel')(); handlers.get('touchend')(); assert.equal(refreshes, 1);
  handlers.get('touchstart')(touch(0)); handlers.get('touchmove')(touch(150, 2)); handlers.get('touchend')(); assert.equal(refreshes, 1);
  cleanup(); assert.equal(handlers.size, 0);
});
