const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const ts = require('typescript');

const read = file => fs.readFileSync(path.join(__dirname, '..', file), 'utf8');
function load(file, context = {}, requireFn) {
  const module = { exports: {} };
  const code = ts.transpileModule(read(file), { compilerOptions: { module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX, target: ts.ScriptTarget.ES2020 } }).outputText;
  vm.runInNewContext(code, { module, exports: module.exports, require: requireFn, ...context });
  return module.exports;
}
const settle = async () => { for (let i = 0; i < 5; i++) await new Promise(resolve => setImmediate(resolve)); };

const notes = load('lib/coach-notes.ts', { Date, Number });
const push = load('lib/push.ts', { atob, Uint8Array });

test('the brief byline gives the local time and says when sleep had not arrived', () => {
  assert.equal(notes.briefByline('2026-12-10T11:31:00Z', true, 'en-US', 'America/New_York'), 'Coach, 6:31 AM');
  assert.equal(notes.briefByline('2026-12-10T11:31:00Z', false, 'en-US', 'America/New_York'), 'Coach, 6:31 AM · written before last night’s sleep arrived');
  assert.equal(notes.briefByline('not a date', true), 'Coach');
});

test('grades read as plain words and a week reads as its date range', () => {
  assert.deepEqual({ ...notes.GRADE_LABEL }, { ahead: 'Ahead of plan', 'on-track': 'On plan', behind: 'Behind plan' });
  assert.equal(notes.weekRange('2026-12-07', 'en-US'), 'Dec 7 – 13');
  assert.equal(notes.weekRange('2026-11-30', 'en-US'), 'Nov 30 – Dec 6');
  assert.equal(notes.weekRange('soon'), 'soon');
});

test('a base64url server key becomes the bytes the browser asks for', () => {
  assert.deepEqual([...push.base64UrlToBytes('-_8A')], [251, 255, 0]);
  assert.deepEqual([...push.base64UrlToBytes('AQID')], [1, 2, 3]);
  assert.deepEqual([...push.base64UrlToBytes('AQ')], [1]);
  // A real VAPID public key is 65 bytes and starts with 0x04.
  const key = Buffer.concat([Buffer.from([4]), Buffer.alloc(64, 7)]).toString('base64url');
  const bytes = push.base64UrlToBytes(key);
  assert.equal(bytes.length, 65); assert.equal(bytes[0], 4);
});

test('an iPhone outside the home screen is told to install; other browsers are just unsupported', () => {
  const iphone = 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X)';
  const base = { serviceWorker: true, pushManager: false, notification: false, userAgent: iphone, touchMac: false, standalone: false };
  assert.equal(push.pushSupport(base), 'needs-install');
  assert.equal(push.pushSupport({ ...base, standalone: true }), 'unsupported');
  assert.equal(push.pushSupport({ ...base, userAgent: 'Mozilla/5.0 (Macintosh)', touchMac: true }), 'needs-install');
  assert.equal(push.pushSupport({ ...base, userAgent: 'Mozilla/5.0 (Windows NT 10.0)' }), 'unsupported');
  assert.equal(push.pushSupport({ ...base, pushManager: true, notification: true }), 'ok');
});

// ── Service worker ─────────────────────────────────────────────────────────
function serviceWorker(windows = []) {
  const handlers = {}, shown = [], opened = [];
  const self = {
    location: { origin: 'https://lab.example' },
    addEventListener: (name, fn) => { handlers[name] = fn; },
    registration: { showNotification: async (title, options) => { shown.push({ title, ...options }); } },
    clients: { matchAll: async () => windows, openWindow: async url => { opened.push(url); }, claim: async () => {} },
    skipWaiting: async () => {},
  };
  vm.runInNewContext(read('public/sw.js'), { self, URL, caches: {}, fetch: () => {} });
  const fire = async (name, event) => { let work; handlers[name]({ ...event, waitUntil: promise => { work = promise; } }); await work; };
  return { fire, shown, opened };
}

test('every push shows a notification, even with no payload or a broken one', async () => {
  const sw = serviceWorker();
  await sw.fire('push', { data: { json: () => ({ title: 'Easy day', body: 'Legs are fresh.', url: '/plan/' }) } });
  await sw.fire('push', { data: null });
  await sw.fire('push', { data: { json: () => { throw new Error('not json'); } } });
  await sw.fire('push', { data: { json: () => ({ title: '  ', url: 'https://evil.example/' }) } });
  assert.equal(sw.shown.length, 4);
  assert.deepEqual(JSON.parse(JSON.stringify(sw.shown[0])), { title: 'Easy day', body: 'Legs are fresh.', icon: '/icons/icon-192.png', badge: '/icons/icon-192.png', data: { url: '/plan/' } });
  for (const fallback of sw.shown.slice(1)) { assert.equal(fallback.title, 'Training Lab'); assert.equal(fallback.data.url, '/'); }
});

test('tapping a notification only ever opens a page of this app', async () => {
  for (const [url, expected] of [['/plan/', '/plan/'], ['https://evil.example/x', '/'], ['//evil.example/x', '/'], ['/\\evil.example', '/'], ['plan', '/'], [undefined, '/']]) {
    const sw = serviceWorker();
    let closed = false;
    await sw.fire('notificationclick', { notification: { close: () => { closed = true; }, data: { url } } });
    assert.equal(closed, true);
    assert.deepEqual(sw.opened, [expected]);
  }
});

test('tapping a notification reuses the open app window when it can', async () => {
  const moved = [];
  const client = { url: 'https://lab.example/', focus: async () => client, navigate: async url => { moved.push(url); } };
  const sw = serviceWorker([{ url: 'https://other.example/' }, client]);
  await sw.fire('notificationclick', { notification: { close() {}, data: { url: '/plan/' } } });
  assert.deepEqual(moved, ['/plan/']); assert.deepEqual(sw.opened, []);
  // A window that cannot be moved falls back to opening the page.
  const stuck = { url: 'https://lab.example/', focus: async () => stuck, navigate: async () => { throw new Error('not controlled'); } };
  const second = serviceWorker([stuck]);
  await second.fire('notificationclick', { notification: { close() {}, data: { url: '/plan/' } } });
  assert.deepEqual(second.opened, ['/plan/']);
});

test('the service worker keeps its cache name and fetch rules', () => {
  const source = read('public/sw.js');
  assert.match(source, /const CACHE = "training-lab-v5-static";/);
  assert.match(source, /url\.pathname\.startsWith\("\/_next\/static\/"\)/);
});

// ── Sunday review on Plan ──────────────────────────────────────────────────
const plan = require('../data/catalog.json').plan;
const review = { id: 'r1', weekStart: '2026-11-30', grade: 'behind', summary: 'Two runs were missed.', next: 'Hold mileage steady.', createdAt: '2026-12-06T23:00:00Z', accepted: false, acceptedAt: null, weekOffset: 0, proposal: { ...plan, requestConflict: false } };
function reviewHarness(lab, send) {
  const slots = []; let cursor = 0;
  const calls = [], events = []; let reloads = 0;
  class ApiError extends Error { constructor(status, message) { super(message); this.status = status; } }
  const react = {
    useState(initial) { const i = cursor++; if (!(i in slots)) slots[i] = initial; return [slots[i], value => { slots[i] = typeof value === 'function' ? value(slots[i]) : value; }]; },
    useRef(initial) { const i = cursor++; return slots[i] ||= { current: initial }; },
  };
  const jsx = (type, props) => ({ type, props });
  const exports = load('components/WeekReview.tsx', { Event, window: { dispatchEvent: e => events.push(e.type) } }, name => {
    if (name === 'react') return react;
    if (name === 'react/jsx-runtime') return { jsx, jsxs: jsx };
    if (name === 'next/link') return { __esModule: true, default: 'a' };
    if (name === '@/components/WeekSchedule') return { WeekSchedule: 'WeekSchedule' };
    if (name === '@/lib/coach-notes') return notes;
    if (name === '@/lib/api') return { ApiError, useLab: (route, fallback) => ({ ...lab(route, fallback), reload: () => { reloads++; } }), postJson: async (...args) => { calls.push(JSON.parse(JSON.stringify(args))); return send(...args); } };
    throw new Error(`Unexpected test dependency: ${name}`);
  });
  const render = () => { cursor = 0; return exports.WeekReview(); };
  const nodes = (tree, predicate) => Array.isArray(tree) ? tree.flatMap(n => nodes(n, predicate)) : !tree || typeof tree !== 'object' ? [] : [...(predicate(tree) ? [tree] : []), ...nodes(tree.props?.children, predicate)];
  return { render, calls, events, ApiError, reloads: () => reloads, text: () => JSON.stringify(render()), all: predicate => nodes(render(), predicate) };
}

test('no review, or a review that failed to load, shows nothing on Plan', () => {
  assert.equal(reviewHarness((_, fallback) => ({ data: fallback, source: 'error' })).render(), null);
  assert.equal(reviewHarness(() => ({ data: { review: null }, source: 'api' })).render(), null);
  assert.equal(reviewHarness(() => ({ data: { review }, source: 'loading' })).render(), null);
});

test('the review reads in plain words and its proposal is saved only on request', async () => {
  const accepted = { ...review, accepted: true, acceptedAt: '2026-12-07T08:00:00Z' };
  const h = reviewHarness(route => { assert.equal(route, '/review'); return { data: { review }, source: 'api' }; }, async () => ({ review: accepted, plan }));
  assert.match(h.text(), /Your week in review/); assert.match(h.text(), /Behind plan/);
  assert.match(h.text(), /Two runs were missed\./); assert.match(h.text(), /Hold mileage steady\./);
  assert.equal(h.all(n => n.type === 'WeekSchedule')[0].props.plan, review.proposal);
  assert.deepEqual(h.all(n => n.type === 'a').map(n => n.props.href), ['/coach']);
  const button = h.all(n => n.type === 'button')[0];
  assert.equal(button.props.children, 'Use this plan'); assert.equal(button.props.className, 'btn-ghost'); assert.equal(button.props.disabled, false);
  button.props.onClick(); button.props.onClick();
  assert.equal(h.all(n => n.type === 'button')[0].props.disabled, true);
  await settle();
  assert.deepEqual(h.calls, [['/review/accept', { id: 'r1' }]]);
  assert.deepEqual(h.events, ['training-lab-data-refresh']);
  assert.equal(h.all(n => n.type === 'button').length, 0);
  assert.equal(h.all(n => n.type === 'WeekSchedule').length, 0);
  assert.match(h.text(), /Saved to your plan/);
});

test('a conflicting proposal cannot be accepted, and an accepted one offers no button', async () => {
  const h = reviewHarness(() => ({ data: { review: { ...review, proposal: { ...review.proposal, requestConflict: true } } }, source: 'api' }), async () => ({}));
  const button = h.all(n => n.type === 'button')[0];
  assert.equal(button.props.disabled, true);
  button.props.onClick(); await settle();
  assert.equal(h.calls.length, 0);
  assert.match(h.text(), /Talk it through with Coach before accepting/);
  const done = reviewHarness(() => ({ data: { review: { ...review, accepted: true } }, source: 'api' }));
  assert.equal(done.all(n => n.type === 'button').length, 0);
  assert.match(done.text(), /Saved to your plan/);
  const none = reviewHarness(() => ({ data: { review: { ...review, proposal: null } }, source: 'api' }));
  assert.equal(none.all(n => n.type === 'button').length, 0);
  assert.doesNotMatch(none.text(), /Saved to your plan/);
});

test('a review that changed shows the server’s words and reloads; other failures claim nothing', async () => {
  let fail;
  const h = reviewHarness(() => ({ data: { review }, source: 'api' }), async () => { throw fail; });
  fail = new h.ApiError(409, 'This review was replaced by a newer one.');
  h.all(n => n.type === 'button')[0].props.onClick(); await settle();
  assert.match(h.text(), /This review was replaced by a newer one\./);
  assert.equal(h.reloads(), 1); assert.deepEqual(h.events, []);
  fail = new Error('network lost');
  h.all(n => n.type === 'button')[0].props.onClick(); await settle();
  assert.match(h.text(), /Could not confirm the plan was saved/);
  assert.doesNotMatch(h.text(), /Saved to your plan/);
  assert.equal(h.reloads(), 1);
  assert.equal(h.all(n => n.type === 'button')[0].props.disabled, false);
});

test('Today, Plan and Settings wire the new pieces in', () => {
  const today = read('app/page.tsx');
  assert.match(today, /canReview\(data\) \? <TodayCall today=\{data\}/);
  assert.match(today, /!info\.stale \? <Brief brief=\{data\.brief\} \/> : null\}\s*<Hero data=\{data\} done=\{today\} \/>/);
  assert.doesNotMatch(today, /morning brief/i);
  assert.match(read('components/PlanEditor.tsx'), /<WeekReview \/>\s*<h2 className="plan-days-title">/);
  assert.match(read('app/settings/page.tsx'), /<SnapshotSettings \/>\s*\{source === "api" \? <PushSettings \/> : null\}/);
  const settings = read('components/PushSettings.tsx');
  // Permission is asked before anything else is awaited, so the tap still counts on iPhone.
  assert.match(settings, /async function turnOn\(\) \{\s*(\/\/[^\n]*\s*)*const permission = await Notification\.requestPermission\(\);/);
  for (const route of ['"/push"', '"/push/subscribe"', '"/push/unsubscribe"', '"/push/test"']) assert.ok(settings.includes(route), route);
});
