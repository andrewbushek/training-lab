const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const ts = require('typescript');
const source = fs.readFileSync(path.join(__dirname, '../lib/media-validation.ts'), 'utf8');
const code = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
const mod = { exports: {} };
new Function('exports', 'module', code)(mod.exports, mod);
const { validateMedia, baseMime, mediaExtension, contextForPath, MAX_AUDIO_BYTES, MAX_PHOTO_BYTES } = mod.exports;
test('audio accepts supported codec-bearing MIME types and exact limits', () => {
  assert.equal(validateMedia('audio', MAX_AUDIO_BYTES, 'audio/webm;codecs=opus', 300), null);
  assert.equal(validateMedia('audio', 128, 'audio/mp4', .5), null);
  assert.equal(baseMime(' AUDIO/OGG; codecs=opus'), 'audio/ogg');
});
test('audio rejects over-limit, empty and invalid duration drafts', () => {
  for (const seconds of [undefined, 0, -1, NaN, Infinity, 300.01]) assert.ok(validateMedia('audio', 100, 'audio/wav', seconds));
  assert.ok(validateMedia('audio', MAX_AUDIO_BYTES + 1, 'audio/webm', 1));
  assert.ok(validateMedia('audio', 0, 'audio/webm', 1));
  assert.ok(validateMedia('audio', 100, 'video/webm', 1));
});
test('photos accept only supported bounded image uploads', () => {
  for (const type of ['image/jpeg', 'image/png', 'image/webp']) assert.equal(validateMedia('photo', MAX_PHOTO_BYTES, type), null);
  for (const type of ['image/svg+xml', 'image/heic', 'image/gif', '']) assert.ok(validateMedia('photo', 100, type));
  assert.ok(validateMedia('photo', MAX_PHOTO_BYTES + 1, 'image/jpeg'));
  assert.ok(validateMedia('photo', NaN, 'image/jpeg'));
});
test('context and download extensions are bounded', () => {
  assert.equal(contextForPath('/notes/'), 'note');
  assert.equal(contextForPath('/health'), 'health');
  assert.equal(contextForPath('/activity/'), 'thought');
  assert.equal(mediaExtension('audio/mp4'), 'm4a');
  assert.equal(mediaExtension('audio/webm;codecs=opus'), 'webm');
  assert.equal(mediaExtension('image/jpeg'), 'jpg');
});

const navigationSource = fs.readFileSync(path.join(__dirname, '../lib/media-navigation.ts'), 'utf8');
const navigationCode = ts.transpileModule(navigationSource, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
const navigationModule = { exports: {} };
new Function('exports', 'module', navigationCode)(navigationModule.exports, navigationModule);
function navigationHarness(confirm = false) {
  const listeners = {}, windows = {}, nav = {};
  let prompts = 0;
  const target = bucket => ({ addEventListener: (name, fn) => bucket[name] = fn, removeEventListener: name => delete bucket[name] });
  const win = { ...target(windows), location: { href: 'https://example.test/notes/' }, confirm: () => { prompts++; return confirm; }, navigation: target(nav) };
  const cleanup = navigationModule.exports.protectDraftNavigation(win, target(listeners));
  const click = (href, options = {}) => {
    let prevented = false, stopped = false;
    listeners.click({ button: 0, target: { closest: () => ({ href, target: options.target || '', hasAttribute: name => name === 'download' && options.download }) }, preventDefault: () => prevented = true, stopImmediatePropagation: () => stopped = true, ...options });
    return { prevented, stopped };
  };
  return { click, cleanup, listeners, windows, nav, prompts: () => prompts };
}
test('unsaved draft blocks canceled internal navigation before Next handles the link', () => {
  const h = navigationHarness(false);
  assert.deepEqual(h.click('https://example.test/health/'), { prevented: true, stopped: true });
  assert.equal(h.prompts(), 1);
  h.cleanup();
  assert.equal(Object.keys(h.listeners).length + Object.keys(h.windows).length + Object.keys(h.nav).length, 0);
});
test('confirmed navigation proceeds and download/new-tab/hash links do not discard drafts', () => {
  const h = navigationHarness(true);
  assert.deepEqual(h.click('https://example.test/health/'), { prevented: false, stopped: false });
  h.click('https://example.test/download', { download: true });
  h.click('https://example.test/health/', { target: '_blank' });
  h.click('https://example.test/notes/#attachments');
  h.click('https://example.test/health/', { ctrlKey: true });
  assert.equal(h.prompts(), 1);
});
test('supported browser history navigation and document unload are guarded', () => {
  const h = navigationHarness(false);
  let prevented = 0;
  h.nav.navigate({ navigationType: 'traverse', cancelable: true, preventDefault: () => prevented++ });
  const event = { preventDefault: () => prevented++, returnValue: undefined };
  h.windows.beforeunload(event);
  assert.equal(prevented, 2);
  assert.equal(event.returnValue, '');
});

test('pending microphone permission cannot start recording after page hiding or pagehide', async () => {
  const captureCode = ts.transpileModule(fs.readFileSync(path.join(__dirname, '../components/MediaCapture.tsx'), 'utf8'), { compilerOptions: { module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX, target: ts.ScriptTarget.ES2020 } }).outputText;
  for (const mode of ['visibilitychange', 'pagehide', 'hidden-before-resolution']) {
    const listeners = {}, windowListeners = {};
    const doc = { visibilityState: 'visible', addEventListener: (name, fn) => listeners[name] = fn, removeEventListener: name => delete listeners[name] };
    const win = { addEventListener: (name, fn) => windowListeners[name] = fn, removeEventListener: name => delete windowListeners[name] };
    let resolvePermission, stopped = 0, constructed = 0;
    const input = { getTracks: () => [{ stop: () => stopped++ }] };
    const nav = { mediaDevices: { getUserMedia: () => new Promise(resolve => resolvePermission = resolve) } };
    class Recorder { constructor() { constructed++; } static isTypeSupported() { return true; } }
    const react = { useState: initial => [initial, () => {}], useRef: current => ({ current }), useEffect: effect => { effect(); } };
    const jsx = (type, props) => ({ type, props });
    const requires = { react, 'react/jsx-runtime': { jsx, jsxs: jsx }, '@/lib/media': {}, '@/lib/media-validation': mod.exports, '@/lib/media-navigation': { protectDraftNavigation: () => () => {} } };
    const capture = { exports: {} };
    new Function('exports', 'module', 'require', 'navigator', 'document', 'window', 'MediaRecorder', captureCode)(capture.exports, capture, name => requires[name], nav, doc, win, Recorder);
    const tree = capture.exports.VoiceCapture({});
    const button = tree.props.children.find(child => child?.type === 'button');
    const pending = button.props.onClick();
    assert.equal(typeof resolvePermission, 'function');
    if (mode !== 'pagehide') doc.visibilityState = 'hidden';
    if (mode === 'visibilitychange') listeners.visibilitychange();
    if (mode === 'pagehide') windowListeners.pagehide();
    resolvePermission(input);
    await pending;
    assert.equal(constructed, 0, mode);
    assert.equal(stopped, 1, mode);
  }
});

// Synthetic hook/media doubles exercise the actual component handlers without
// microphone access, browser storage, an upload, or any external AI request.
function voiceHarness({ save = async id => ({ id }), permission } = {}) {
  let active;
  function host() {
    const state = [], refs = [], effects = [];
    let cursor = 0, effectCursor = 0, queue = [];
    return {
      useState(initial) { const i = cursor++; if (!(i in state)) state[i] = initial; return [state[i], next => state[i] = typeof next === 'function' ? next(state[i]) : next]; },
      useRef(initial) { const i = cursor++; return refs[i] || (refs[i] = { current: initial }); },
      useEffect(fn, deps) { const i = effectCursor++; const prev = effects[i]; if (!prev || !deps || deps.some((d, n) => !Object.is(d, prev.deps?.[n]))) queue.push(() => { prev?.cleanup?.(); effects[i] = { deps, cleanup: fn() }; }); },
      render(component, props) { active = this; cursor = effectCursor = 0; const tree = component(props); const pending = queue; queue = []; pending.forEach(fn => fn()); return tree; },
      unmount() { effects.forEach(effect => effect.cleanup?.()); },
    };
  }
  const react = Object.fromEntries(['useState', 'useRef', 'useEffect'].map(name => [name, (...args) => active[name](...args)]));
  const jsx = (type, props, key) => ({ type, props, key });
  const document = { visibilityState: 'visible', addEventListener(name, fn) { this[name] = fn; }, removeEventListener(name) { delete this[name]; } };
  const window = { addEventListener(name, fn) { this[name] = fn; }, removeEventListener(name) { delete this[name]; } };
  const tracks = [{ stopCount: 0, stop() { this.stopCount++; }, onended: null }];
  const stream = { getTracks: () => tracks };
  let requests = 0, guards = 0, now = 1000, ids = 0;
  const recorded = [], saves = [], pendingStates = [], attached = [], urls = [], revoked = [];
  class Recorder {
    static isTypeSupported() { return true; }
    constructor(input, opts) { this.mimeType = opts.mimeType; this.state = 'inactive'; recorded.push(this); }
    start() { this.state = 'recording'; }
    stop() { this.state = 'inactive'; }
    finish() { this.ondataavailable({ data: new Blob(['synthetic-audio']) }); this.onstop(); }
  }
  const capture = { exports: {} };
  const requires = { react, 'react/jsx-runtime': { jsx, jsxs: jsx }, '@/lib/media-validation': mod.exports,
    '@/lib/media': { saveMedia: (...args) => { saves.push(args); return save(...args); } },
    '@/lib/media-navigation': { protectDraftNavigation: () => { guards++; return () => guards--; } } };
  const code = ts.transpileModule(fs.readFileSync(path.join(__dirname, '../components/MediaCapture.tsx'), 'utf8'), { compilerOptions: { module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX, target: ts.ScriptTarget.ES2020 } }).outputText;
  new Function('exports', 'module', 'require', 'navigator', 'document', 'window', 'MediaRecorder', 'performance', 'crypto', 'URL', 'setInterval', 'clearInterval', code)(capture.exports, capture, name => requires[name],
    { mediaDevices: { getUserMedia: () => { requests++; return permission ? permission : Promise.resolve(stream); } } }, document, window, Recorder,
    { now: () => now }, { randomUUID: () => `synthetic-${++ids}` }, { createObjectURL: blob => { urls.push(blob); return 'blob:synthetic'; }, revokeObjectURL: url => revoked.push(url) }, () => 1, () => {});
  const root = host();
  const props = { context: 'coach', onPendingChange: value => pendingStates.push(value) };
  let previewHost, previewNode;
  const render = () => root.render(capture.exports.VoiceCapture, props);
  function preview() { previewNode = findVoice(render(), node => node.type?.name === 'VoiceDraftPreview'); assert.ok(previewNode, 'recording is available to review'); previewHost ||= host(); previewHost.render(previewNode.type, previewNode.props); return previewHost.render(previewNode.type, previewNode.props); }
  return { render, preview, saves, recorded, tracks, stream, document, window, pendingStates, attached, urls, revoked,
    requests: () => requests, guards: () => guards, advance: () => now += 2000,
    async record() { await findVoice(render(), node => node.type === 'button').props.onClick(); now += 2000; findVoice(render(), node => node.props['aria-label'] === 'Stop recording and preview').props.onClick(); recorded.at(-1).finish(); return preview(); },
    attachMode() { props.onSaved = id => attached.push(id); },
    discard() { findVoice(preview(), node => node.props['aria-label'] === 'Discard voice note').props.onClick(); previewHost.unmount(); previewHost = null; render(); },
    unmount() { previewHost?.unmount(); root.unmount(); },
  };
}
function findVoice(node, predicate) {
  if (!node || typeof node !== 'object') return null;
  if (predicate(node)) return node;
  for (const child of [node.props?.children].flat(Infinity)) { const found = findVoice(child, predicate); if (found) return found; }
  return null;
}
const sendButton = tree => findVoice(tree, node => node.type === 'button' && /Send.*voice note|Sending voice note/.test(node.props['aria-label'] || ''));

test('voice record and preview never upload; send is explicit, locked and resets the composer', async () => {
  let finish;
  const h = voiceHarness({ save: id => new Promise(resolve => finish = () => resolve({ id })) });
  assert.equal(h.requests(), 0);
  await h.record();
  assert.equal(h.requests(), 1); assert.equal(h.saves.length, 0); assert.equal(h.guards(), 1);
  const action = sendButton(h.preview()).props.onClick;
  const sent = action(); await action();
  assert.equal(h.saves.length, 1); assert.equal(h.saves[0][2], 'coach');
  assert.equal(findVoice(h.preview(), node => node.props['aria-label'] === 'Discard voice note').props.disabled, true);
  finish(); await sent;
  assert.ok(findVoice(h.render(), node => typeof node.props.children === 'string' && node.props.children.includes('Recording saved privately. Coach has not received it.')));
  assert.equal(h.pendingStates.at(-1), false); assert.equal(h.guards(), 0);
  h.unmount(); assert.deepEqual(h.revoked, ['blob:synthetic']);
});

test('failed voice send keeps the same blob and id for an idempotent retry', async () => {
  let failed = true;
  const h = voiceHarness({ save: async id => { if (failed) throw new Error('Private storage is unavailable.'); return { id }; } });
  h.attachMode(); await h.record();
  await sendButton(h.preview()).props.onClick();
  assert.ok(findVoice(h.preview(), node => node.props.role === 'alert' && /unavailable/.test(node.props.children)));
  assert.equal(h.guards(), 1); assert.equal(h.attached.length, 0);
  failed = false; await sendButton(h.preview()).props.onClick();
  assert.equal(h.saves.length, 2); assert.equal(h.saves[0][0], h.saves[1][0]); assert.equal(h.saves[0][1], h.saves[1][1]);
  assert.deepEqual(h.attached, ['synthetic-1']);
  assert.ok(findVoice(h.render(), node => /Save this entry/.test(typeof node.props.children === 'string' ? node.props.children : '')));
  h.unmount();
});

test('discard releases the voice draft, URL and navigation guard without sending', async () => {
  const h = voiceHarness(); await h.record(); h.discard();
  assert.equal(h.saves.length, 0); assert.equal(h.guards(), 0); assert.equal(h.pendingStates.at(-1), false);
  assert.deepEqual(h.revoked, ['blob:synthetic']);
  h.unmount();
});

test('cancel during microphone permission ignores late approval and prevents repeated prompts', async () => {
  let approve;
  const h = voiceHarness({ permission: new Promise(resolve => approve = resolve) });
  const first = findVoice(h.render(), node => node.type === 'button').props.onClick;
  const pending = first(); await first();
  assert.equal(h.requests(), 1);
  findVoice(h.render(), node => node.props['aria-label'] === 'Cancel recording').props.onClick();
  approve(h.stream); await pending;
  assert.equal(h.recorded.length, 0); assert.equal(h.tracks[0].stopCount, 1); assert.equal(h.saves.length, 0);
  h.render(); assert.equal(h.pendingStates.at(-1), false); h.unmount();
});

test('hidden page stops a recording for preview, and cancel while stopping discards it', async () => {
  for (const cancel of [false, true]) {
    const h = voiceHarness(); await findVoice(h.render(), node => node.type === 'button').props.onClick();
    h.advance(); h.document.visibilityState = 'hidden'; h.document.visibilitychange();
    assert.equal(h.recorded[0].state, 'inactive'); assert.equal(h.tracks[0].stopCount, 1);
    if (cancel) findVoice(h.render(), node => node.props['aria-label'] === 'Cancel recording').props.onClick();
    h.recorded[0].finish();
    if (cancel) assert.ok(findVoice(h.render(), node => node.props.className === 'voice-start'));
    else assert.ok(h.preview());
    assert.equal(h.saves.length, 0); h.unmount();
  }
});

test('voice send completion after unmount never attaches into a different page', async () => {
  let finish;
  const h = voiceHarness({ save: id => new Promise(resolve => finish = () => resolve({ id })) });
  h.attachMode(); await h.record(); const request = sendButton(h.preview()).props.onClick(); h.unmount(); finish(); await request;
  assert.equal(h.attached.length, 0);
});
