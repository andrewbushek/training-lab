const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const test = require('node:test');
const ts = require('typescript');
const { performance } = require('node:perf_hooks');
const root = path.join(__dirname, '..');
class CustomEvent extends Event { constructor(type, options) { super(type); this.detail = options?.detail; } }
const settle = async () => { for (let i = 0; i < 10; i++) await new Promise(resolve => setImmediate(resolve)); };
const data = value => ({ meta: { sample: false }, value });
const response = (value, status = 200) => new Response(JSON.stringify(value), { status });

function harness(fetcher) {
  const map = new Map(), storage = { getItem: key => map.get(key), setItem: (key, value) => map.set(key, value), removeItem: key => map.delete(key), key: i => [...map.keys()][i], get length() { return map.size; } };
  const user = { uid: 'synthetic-a', email: 'synthetic@example.test', getIdToken: async () => 'synthetic-token' };
  const window = Object.assign(new EventTarget(), { __trainingLabAuth: { currentUser: user }, localStorage: storage });
  const document = Object.assign(new EventTarget(), { visibilityState: 'visible' });
  let context, cache;
  const react = {
    useState(initial) { const c = context, i = c.index++; if (!(i in c.slots)) c.slots[i] = initial; return [c.slots[i], value => { c.slots[i] = typeof value === 'function' ? value(c.slots[i]) : value; }]; },
    useRef(initial) { const c = context, i = c.index++; return c.slots[i] ||= { current: initial }; },
    useEffect(effect, deps) { const c = context, i = c.index++; const prior = c.slots[i]; if (!prior || deps.some((d,j) => d !== prior.deps[j])) { c.pending.push(() => { prior?.cleanup?.(); c.slots[i] = { deps, cleanup: effect() }; }); } },
  };
  function load(file) {
    const module = { exports: {} };
    vm.runInNewContext(ts.transpileModule(fs.readFileSync(path.join(root,file),'utf8'), { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 } }).outputText,
      { module, exports: module.exports, require: name => name === 'react' ? react : name === '@/lib/snapshot-cache' ? cache : (name === '@/lib/request-context' ? {requestPath:p=>p,withDeadline:work=>work(new AbortController())} : require(name)), window, document, fetch: fetcher, process: { env: {} }, AbortController, Headers, Response, Event, CustomEvent, Date });
    return module.exports;
  }
  cache = load('lib/snapshot-cache.ts');
  const store = cache.snapshotCache; store.setIdentity(user.uid);
  const api = load('lib/api.ts');
  function view(resource='/today') {
    const c={ slots:[], pending:[], index:0 }; let current=resource;
    return { render(next=current) { current=next;context=c;c.index=0;return api.useLab(current,data('sample')); }, effects() { const tasks=c.pending.splice(0); tasks.forEach(run=>run()); }, unmount() { c.slots.forEach(item=>item?.cleanup?.()); } };
  }
  const prime = (resource='/today', value='cached') => { store.authorize(user.uid,store.generation()); return store.write(resource,data(value),user.uid,store.generation()); };
  return { api, store, window, user, map, view, prime };
}

test('repeat navigation renders a fresh memory snapshot synchronously without a fetch', async () => {
  const t=harness(()=>assert.fail('fresh memory must not refetch'));t.prime();
  const page=t.view();const start=performance.now(), result=page.render();
  assert.equal(result.source,'api');assert.equal(result.data.value,'cached');
  assert.ok(performance.now()-start < 50);page.effects();await settle();
});

test('cold concurrent consumers deduplicate the request and retain no-store', async () => {
  let release, calls=0;
  const t=harness(async (url,init)=>{ calls++;assert.equal(init.cache,'no-store');await new Promise(resolve=>release=resolve);return response(data('live')); });
  const a=t.view(), b=t.view();assert.equal(a.render().source,'loading');a.effects();b.render();b.effects();await settle();assert.equal(calls,1);release();await settle();
  assert.equal(a.render().data.value,'live');assert.equal(b.render().data.value,'live');
});

test('persistent restore stays hidden until /session authorizes, then shows stale data while refreshing', async () => {
  let auth, live;const calls=[];
  const t=harness(async url=>{calls.push(url);if(url.endsWith('/session')){await new Promise(r=>auth=r);return response({authorized:true});}await new Promise(r=>live=r);return response(data('new'));});
  t.prime();t.store.setEnabled(true);const key=[...t.map.keys()][0], saved=JSON.parse(t.map.get(key));saved.entries['/today'].savedAt-=120000;t.map.set(key,JSON.stringify(saved));
  // Simulate a new JS page lifetime by forcing the authorization state to reset,
  // preserving only the exact serialized opted-in record.
  t.store.clear();t.map.set(key,JSON.stringify(saved));
  const page=t.view();assert.equal(page.render().source,'loading');page.effects();await settle();assert.deepEqual(calls,['/api/session']);assert.equal(page.render().source,'loading');
  auth();await settle();assert.equal(page.render().data.value,'cached');assert.equal(page.render().data.meta.clientSnapshot.refreshing,true);
  live();await settle();assert.equal(page.render().data.value,'new');assert.equal(page.render().data.meta.clientSnapshot.refreshing,false);
});

test('403 on restore never reveals persisted health data and clears it', async () => {
  const t=harness(async ()=>response({detail:'denied'},403));t.prime();t.store.setEnabled(true);const saved=[...t.map];t.store.clear();for(const[k,v]of saved)t.map.set(k,v);
  let gated=false;t.window.addEventListener('training-lab-auth-error',()=>gated=true);
  const page=t.view();page.render();page.effects();await settle();assert.equal(page.render().source,'error');assert.equal(page.render().data.value,'sample');assert.equal(t.map.size,0);assert.equal(gated,true);
});

test('refresh failure retains the last valid snapshot and labels it as saved data', async () => {
  const t=harness(async()=>{throw Error('offline')});t.prime();const page=t.view();page.render();page.effects();await settle();page.render().reload();page.render();page.effects();await settle();
  const result=page.render();assert.equal(result.source,'api');assert.equal(result.data.value,'cached');assert.equal(result.data.meta.clientSnapshot.failed,true);
});

test('different path never displays the previous activity during the effect gap', async () => {
  const t=harness(async()=>response(data('next')));t.prime('/activities/a');const page=t.view('/activities/a');assert.equal(page.render().source,'api');assert.equal(page.render('/activities/b').source,'loading');assert.equal(page.render().data.value,'sample');
});

test('successful writes invalidate cached routes and explicit refresh bypasses freshness', async () => {
  let calls=0;const t=harness(async()=>{calls++;return response(data('changed'))});t.prime();
  await t.api.postJson('/plan',{});assert.equal(t.store.read('/today'),undefined);
  t.prime();const page=t.view();page.render();page.effects();await settle();page.render().reload();page.render();page.effects();await settle();assert.equal(page.render().data.value,'changed');assert.equal(calls,2);
});

test('general API reads cannot publish an old-account response after identity changes', async () => {
  let resolve;const t=harness(async()=>{await new Promise(r=>resolve=r);return response(data('private-a'))});
  const pending=t.api.authenticatedFetch('/today');await settle();t.window.__trainingLabAuth.currentUser={...t.user,uid:'synthetic-b'};resolve();await assert.rejects(pending,/account changed/);
});

test('a failed first live request is an error, never a sample athlete, and retry can recover', async () => {
  let failed=true; const t=harness(async()=>{if(failed)throw Error('offline');return response(data('real'));});
  const page=t.view();page.render();page.effects();await settle();
  assert.equal(page.render().source,'error');
  failed=false;page.render().reload();page.render();page.effects();await settle();
  assert.equal(page.render().source,'api');assert.equal(page.render().data.value,'real');
});
