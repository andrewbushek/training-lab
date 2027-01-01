const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const ts = require('typescript');
const transpile = file => ts.transpileModule(fs.readFileSync(path.join(__dirname, file), 'utf8'), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX, target: ts.ScriptTarget.ES2020 },
}).outputText;
const health = { exports: {} };
new Function('exports', 'module', transpile('../lib/health-log.ts'))(health.exports, health);
const { healthLogPayload, hasHealthContent, HEALTH_KINDS } = health.exports;
const empty = () => ({ kind: 'meal', title: '', notes: '', mediaIds: [], favorite: false, activityId: '',
  calories: '', protein: '', carbs: '', fat: '', hydration: '', recovery: '', soreness: '', mood: '' });

test('a photo-only meal needs no title or manually entered nutrients', () => {
  const draft = { ...empty(), mediaIds: ['a'.repeat(32)] };
  const payload = healthLogPayload(draft, new Date('2026-11-07T17:00:00Z'));
  assert.equal(payload.title, 'Meal'); assert.equal(payload.occurredAt, '2026-11-07T17:00:00.000Z');
  assert.equal(payload.calories, undefined); assert.equal(payload.proteinG, undefined);
  assert.deepEqual(payload.mediaIds, draft.mediaIds);
  assert.equal('analysis' in payload, false);
});
test('optional fields preserve values, true zero, all entry types and attachment IDs', () => {
  for (const kind of HEALTH_KINDS) {
    const payload = healthLogPayload({ ...empty(), kind, title: ' Custom ', notes: 'Original notes',
      calories: '0', protein: '24.5', carbs: '65', fat: '12', hydration: '650', recovery: '77', soreness: '2', mood: '4',
      favorite: true, activityId: 'run-123', mediaIds: ['b'.repeat(32)] });
    assert.equal(payload.kind, kind); assert.equal(payload.title, 'Custom'); assert.equal(payload.notes, 'Original notes');
    assert.equal(payload.calories, 0); assert.equal(payload.proteinG, 24.5); assert.equal(payload.carbsG, 65);
    assert.equal(payload.fatG, 12); assert.equal(payload.hydrationMl, 650); assert.equal(payload.recoveryScore, 77);
    assert.equal(payload.soreness, 2); assert.equal(payload.mood, 4); assert.equal(payload.favorite, true);
    assert.equal(payload.activityId, 'run-123');
  }
});
test('empty and whitespace-only entries are blocked; notes and a genuine zero are valid', () => {
  assert.equal(hasHealthContent(empty()), false);
  assert.equal(hasHealthContent({ ...empty(), title: ' ', notes: '\n' }), false);
  assert.throws(() => healthLogPayload(empty()), /Choose a photo/);
  assert.equal(hasHealthContent({ ...empty(), notes: 'Dinner' }), true);
  assert.equal(hasHealthContent({ ...empty(), calories: '0' }), true);
});

function find(node, predicate) {
  if (!node || typeof node !== 'object') return null;
  if (predicate(node)) return node;
  for (const child of [node.props?.children].flat(Infinity)) { const found = find(child, predicate); if (found) return found; }
  return null;
}
function all(node, predicate, result = []) {
  if (!node || typeof node !== 'object') return result;
  if (predicate(node)) result.push(node);
  for (const child of [node.props?.children].flat(Infinity)) all(child, predicate, result);
  return result;
}
function harness(post = async () => ({})) {
  const state = [], refs = [], effects = [];
  let cursor = 0, effectCursor = 0, queue = [], reloads = 0, guards = 0;
  const react = {
    useState(initial) { const i = cursor++; if (!(i in state)) state[i] = initial; return [state[i], next => state[i] = typeof next === 'function' ? next(state[i]) : next]; },
    useRef(initial) { const i = cursor++; return refs[i] || (refs[i] = { current: initial }); },
    useMemo(fn) { return fn(); },
    useEffect(fn, deps) { const i = effectCursor++; const previous = effects[i]; if (!previous || deps.some((d, n) => !Object.is(d, previous.deps[n]))) queue.push(() => { previous?.cleanup?.(); effects[i] = { deps, cleanup: fn() }; }); },
  };
  function DailyMealPhotos() {} function WeeklyEnergy() {} function Shell() {} function TrainingFuelIdeas() {} function PhotoCapture() {} function VoiceCapture() {} function MediaLibrary() {} function InlineMediaAttachments() {}
  const jsx = (type, props, key) => ({ type, props, key });
  const posts = [];
  const notes = [{ id: 'old', kind: 'meal', title: 'Existing breakfast', body: 'Keep me', date: '2026-11-06', starred: true, data: { calories: 600, proteinG: 22, mediaIds: ['c'.repeat(32)] } }];
  const imports = {
    '@/components/DailyMealPhotos': {DailyMealPhotos}, '@/components/WeeklyEnergy': {WeeklyEnergy},
    react, 'react/jsx-runtime': { jsx, jsxs: jsx }, '@/components/Shell': { Shell }, '@/components/TrainingFuelIdeas': { TrainingFuelIdeas },
    '@/lib/api': { useLab: () => ({ data: { notes, meta: {} }, source: 'api', reload: () => reloads++ }),
      postJson: async (...args) => { posts.push(args); return post(...args); }, patchJson: async () => ({}) },
    '@/lib/catalog': { catalog: { notes: {} } }, '@/lib/health-log': health.exports,
    '@/lib/media-navigation': { protectDraftNavigation: () => { guards++; return () => guards--; } },
    '@/components/MediaCapture': { PhotoCapture, VoiceCapture }, '@/components/MediaLibrary': { MediaLibrary, InlineMediaAttachments },
    './health.css': {},
  };
  const page = { exports: {} };
  new Function('exports', 'module', 'require', transpile('../app/health/page.tsx'))(page.exports, page, name => {
    assert.ok(name in imports, `unexpected dependency ${name}`); return imports[name];
  });
  const render = () => { cursor = effectCursor = 0; const tree = page.exports.default(); const pending = queue; queue = []; pending.forEach(fn => fn()); return tree; };
  return { render, posts, guards: () => guards, reloads: () => reloads,
    photo: () => find(render(), node => node.type === VoiceCapture),
    submit: () => find(render(), node => node.type === 'form').props.onSubmit({ preventDefault() {} }),
    save: () => find(render(), node => node.props.className === 'btn health-save'),
    detail: () => find(render(), node => node.props.className === 'health-details'),
    unmount: () => effects.forEach(effect => effect.cleanup?.()),
  };
}
test('default screen is photo-first with every manual field inside one closed disclosure', () => {
  const h = harness(), tree = h.render(), detail = h.detail();
  assert.equal(detail.props.open, false);
  assert.equal(all(tree, node => ['input', 'select', 'textarea'].includes(node.type)).length,
    all(detail, node => ['input', 'select', 'textarea'].includes(node.type)).length);
  assert.ok(h.photo()); assert.equal(h.save().props.disabled, true);
  assert.ok(find(tree, node => node.type?.name === 'DailyMealPhotos'));
  assert.ok(find(tree, node => node.type === 'strong' && node.props.children === 'Existing breakfast'));
  assert.equal(all(tree, node => node.type === 'input' && node.props.required).length, 0);
  assert.equal(h.posts.length, 0); h.unmount();
});
test('manual attachment save preserves attachment, default title, locks repeated submit and clears on success', async () => {
  let finish;
  const h = harness(() => new Promise(resolve => finish = resolve));
  h.photo().props.onSaved('d'.repeat(32)); h.render();
  assert.equal(h.guards(), 1); assert.equal(h.save().props.disabled, false);
  const first = h.submit(); await h.submit(); assert.equal(h.posts.length, 1);
  assert.equal(h.posts[0][0], '/health-log'); assert.equal(h.posts[0][1].title, 'Meal');
  assert.deepEqual(h.posts[0][1].mediaIds, ['d'.repeat(32)]); assert.equal(h.posts[0][1].calories, undefined);
  assert.equal(h.save().props.disabled, true); finish({}); await first;
  const tree = h.render(); assert.equal(h.guards(), 0); assert.equal(h.reloads(), 1);
  assert.equal(h.save().props.disabled, true); assert.equal(h.detail().props.open, false);
  assert.ok(find(tree, node => node.props.role === 'status' && node.props.children === 'Meal saved privately without a photo estimate.'));
  h.unmount();
});
test('pending voice attachment is never submitted and failed entry save retains the ready attachment', async () => {
  const h = harness(async () => { throw new Error('Synthetic save failure'); });
  h.photo().props.onPendingChange(true); await h.submit(); assert.equal(h.posts.length, 0);
  h.photo().props.onPendingChange(false); h.photo().props.onSaved('e'.repeat(32)); await h.submit();
  assert.equal(h.posts.length, 1); assert.equal(h.save().props.disabled, false);
  assert.ok(find(h.render(), node => node.props.role === 'alert' && node.props.children === 'Synthetic save failure'));
  assert.ok(find(h.render(), node => node.props.className === 'health-attachment-receipt'));
  h.unmount();
});
test('manual details expand and collapse without clearing values', async () => {
  const h = harness(); h.detail().props.onToggle({ currentTarget: { open: true } });
  const detail = h.detail(); assert.equal(detail.props.open, true);
  const label = find(detail, node => node.type === 'label' && node.props.children?.[0] === 'Approx calories');
  find(label, node => node.type === 'input').props.onChange({ target: { value: '525' } });
  h.detail().props.onToggle({ currentTarget: { open: false } }); assert.equal(h.detail().props.open, false);
  await h.submit(); assert.equal(h.posts[0][1].calories, 525); h.unmount();
});

