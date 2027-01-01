const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const test = require('node:test');
const ts = require('typescript');
const source = fs.readFileSync(path.join(__dirname, '../lib/theme.ts'), 'utf8');
const code = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
function setup({ saved = null, systemLight = false, blocked = false } = {}) {
  const root = { dataset: {}, style: {} }, meta = {}, extra = {}, writes = [];
  const storage = { getItem() { if (blocked) throw Error('blocked'); return saved; }, setItem(key, value) { if (blocked) throw Error('blocked'); writes.push([key, value]); }, removeItem(key) { if (blocked) throw Error('blocked'); writes.push([key, null]); } };
  const context = vm.createContext({ exports: {}, window: { localStorage: storage, matchMedia: () => ({ matches: systemLight }) }, localStorage: storage, document: { documentElement: root, querySelector: () => ({ setAttribute: (key, value) => { meta[key] = value; } }), querySelectorAll: () => [meta, extra].map(target => ({ setAttribute: (key, value) => { target[key] = value; } })) } });
  vm.runInContext(code, context);
  return { context, api: context.exports, root, meta, extra, writes };
}
test('a theme change updates every theme-color tag, including one added during hydration', () => {
  const { api, meta, extra } = setup();
  api.applyTheme('light');
  assert.equal(meta.content, api.THEME_COLORS.light);
  assert.equal(extra.content, api.THEME_COLORS.light);
  api.applyTheme('dark');
  assert.equal(extra.content, api.THEME_COLORS.dark);
});
test('saved choice wins over device default, while missing/invalid preferences follow the device', () => {
  const { api } = setup();
  for (const light of [false, true]) {
    assert.equal(api.resolveTheme('dark', light), 'dark');
    assert.equal(api.resolveTheme('light', light), 'light');
    assert.equal(api.resolveTheme('system', light), light ? 'light' : 'dark');
  }
  for (const value of [null, undefined, 'blue', '{}', 'system']) assert.equal(api.themePreference(value), 'system');
});
test('pre-paint script resolves the theme and browser chrome before React starts', () => {
  for (const saved of [null, 'invalid', 'dark', 'light']) for (const systemLight of [false, true]) {
    const { context, api, root, meta } = setup({ saved, systemLight });
    vm.runInContext(api.THEME_INIT_SCRIPT, context);
    const expected = api.resolveTheme(api.themePreference(saved), systemLight);
    assert.equal(root.dataset.theme, expected);
    assert.equal(root.style.colorScheme, expected);
    assert.equal(meta.content, api.THEME_COLORS[expected]);
  }
});
test('blocked storage neither breaks first paint nor prevents an in-memory change', () => {
  const { context, api, root } = setup({ blocked: true, systemLight: true });
  vm.runInContext(api.THEME_INIT_SCRIPT, context);
  assert.equal(root.dataset.theme, 'light');
  assert.equal(api.readThemePreference(), 'system');
  assert.equal(api.saveThemePreference('dark'), false);
  api.applyTheme('dark');
  assert.equal(root.dataset.theme, 'dark');
});
test('device default clears only the cosmetic preference key', () => {
  const { api, writes } = setup();
  assert.equal(api.saveThemePreference('light'), true);
  assert.equal(api.saveThemePreference('system'), true);
  assert.deepEqual(writes, [[api.THEME_STORAGE_KEY, 'light'], [api.THEME_STORAGE_KEY, null]]);
});
test('script tolerates unavailable media queries without interrupting startup', () => {
  const { context, api, root } = setup(); context.window.matchMedia = undefined;
  vm.runInContext(api.THEME_INIT_SCRIPT, context);
  assert.equal(root.dataset.theme, 'dark');
});
function luminance(hex) {
  return hex.replace('#', '').match(/\w\w/g).map(x => parseInt(x, 16) / 255).map(x => x <= .04045 ? x / 12.92 : ((x + .055) / 1.055) ** 2.4).reduce((sum, value, i) => sum + value * [.2126, .7152, .0722][i], 0);
}
function contrast(a, b) { const [high, low] = [luminance(a), luminance(b)].sort((x, y) => y - x); return (high + .05) / (low + .05); }
test('light palette passes WCAG AA text and chart contrast on all principal surfaces', () => {
  const css = fs.readFileSync(path.join(__dirname, '../app/theme.css'), 'utf8');
  const light = css.match(/:root\[data-theme="light"\]\s*\{([\s\S]*?)\}/)[1];
  const colors = Object.fromEntries([...light.matchAll(/(--[\w-]+):\s*(#[0-9a-f]{6});/g)].map(match => [match[1], match[2]]));
  for (const surface of ['--bg', '--bg-2', '--surface']) for (const ink of ['--ink', '--muted', '--faint', '--heat', '--bone', '--olive', '--gold', '--steel', '--danger', '--chart-blue', '--success']) assert.ok(contrast(colors[surface], colors[ink]) >= 4.5, `${ink} on ${surface}`);
  assert.ok(contrast(colors['--surface'], colors['--control-line']) >= 3, 'control outlines');
  for (const fill of ['--chart-blue', '--olive', '--bone']) assert.ok(contrast(colors[fill], colors['--calendar-ink']) >= 4.5, `calendar numerals on ${fill}`);
});
test('the palette the app ends up with passes WCAG AA in light and dark', () => {
  const css = fs.readFileSync(path.join(__dirname, '../app/clean.css'), 'utf8');
  for (const theme of ['light', 'dark']) {
    const block = css.match(new RegExp(`:root\\[data-theme="${theme}"\\]\\s*\\{([\\s\\S]*?)\\}`))[1];
    const colors = Object.fromEntries([...block.matchAll(/(--[\w-]+):\s*(#[0-9a-f]{6});/g)].map(match => [match[1], match[2]]));
    const reads = (surface, ink, least = 4.5) => assert.ok(contrast(colors[surface], colors[ink]) >= least, `${theme}: ${ink} on ${surface}`);
    for (const surface of ['--bg', '--bg-2', '--surface', '--surface-2']) for (const ink of ['--ink', '--muted', '--faint']) reads(surface, ink);
    for (const surface of ['--bg', '--surface', '--surface-2']) for (const ink of ['--easy', '--long', '--hard', '--strength', '--rest', '--amber', '--danger', '--signal']) reads(surface, ink);
    reads('--brand', '--on-brand'); reads('--segment', '--ink'); reads('--surface', '--control-line', 3); reads('--bg', '--focus', 3);
  }
});
test('chart colors use theme tokens so already-mounted charts change without reloading', () => {
  for (const file of ['Charts.tsx', 'TrainingCharts.tsx', 'Course.tsx']) assert.doesNotMatch(fs.readFileSync(path.join(__dirname, '../components', file), 'utf8'), /#[\da-f]{6}/i, file);
});

function providerHarness({ saved = null, systemLight = false, blocked = false } = {}) {
  const fixture = setup({ saved, systemLight, blocked });
  const hooks = [], effects = [], listeners = new Map(), mediaListeners = new Map();
  const media = { matches: systemLight, addEventListener: (key, fn) => mediaListeners.set(key, fn), removeEventListener: key => mediaListeners.delete(key) };
  const window = fixture.context.window;
  window.matchMedia = () => media;
  window.addEventListener = (key, fn) => listeners.set(key, fn);
  window.removeEventListener = key => listeners.delete(key);
  let slot = 0;
  const react = {
    createContext: () => ({ Provider: 'Provider' }),
    useState: initial => { const i = slot++; if (!(i in hooks)) hooks[i] = initial; return [hooks[i], value => { hooks[i] = typeof value === 'function' ? value(hooks[i]) : value; }]; },
    useRef: initial => { const i = slot++; if (!(i in hooks)) hooks[i] = { current: initial }; return hooks[i]; },
    useCallback: callback => callback,
    useEffect: effect => { const i = slot++; if (!(i in hooks)) { hooks[i] = true; effects.push(effect); } },
  };
  const module = { exports: {} };
  const providerCode = ts.transpileModule(fs.readFileSync(path.join(__dirname, '../components/ThemeProvider.tsx'), 'utf8'), { compilerOptions: { module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX } }).outputText;
  vm.runInNewContext(providerCode, { module, exports: module.exports, window, require: name => name === 'react' ? react : name === '@/lib/theme' ? fixture.api : { jsx: (type, props) => ({ type, props }) } });
  const render = () => { slot = 0; return module.exports.ThemeProvider({ children: null }).props.value; };
  render(); const cleanup = effects[0]();
  return { ...fixture, window, render, media, listeners, mediaListeners, cleanup };
}
test('provider follows live device changes until an explicit choice, then restores device mode', () => {
  const h = providerHarness({ systemLight: true });
  assert.equal(h.render().theme, 'light');
  assert.equal(h.render().ready, true);
  h.media.matches = false; h.mediaListeners.get('change')();
  assert.equal(h.render().theme, 'dark');
  h.render().choose('light');
  h.media.matches = false; h.mediaListeners.get('change')();
  assert.equal(h.render().theme, 'light');
  h.render().choose('system');
  assert.equal(h.render().theme, 'dark');
  h.cleanup(); assert.equal(h.listeners.size, 0); assert.equal(h.mediaListeners.size, 0);
});
test('provider synchronizes changes and resets from other tabs without writing unrelated storage', () => {
  const h = providerHarness({ saved: 'light' });
  h.listeners.get('storage')({ key: 'unrelated', newValue: 'dark' });
  assert.equal(h.render().theme, 'light');
  h.listeners.get('storage')({ key: h.api.THEME_STORAGE_KEY, newValue: 'dark', storageArea: h.window.localStorage });
  assert.equal(h.render().theme, 'dark');
  h.media.matches = true;
  h.listeners.get('storage')({ key: null, newValue: null, storageArea: h.window.localStorage });
  assert.equal(h.render().preference, 'system'); assert.equal(h.render().theme, 'light');
  assert.deepEqual(h.writes, []);
});
test('provider keeps an explicit choice during storage failure and reports that it could not be saved', () => {
  const h = providerHarness({ blocked: true });
  h.render().choose('light');
  assert.equal(h.render().theme, 'light'); assert.equal(h.render().saved, false);
  h.media.matches = false; h.mediaListeners.get('change')();
  assert.equal(h.render().theme, 'light');
});
