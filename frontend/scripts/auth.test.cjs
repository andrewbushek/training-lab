// Isolated SDK/browser doubles only: never loads Firebase or real browser storage.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const test = require("node:test");
const ts = require("typescript");
const root = path.join(__dirname, "..");
const user = { email: "synthetic@example.test", getIdToken: async () => "synthetic-id-token" };
class FakeCustomEvent extends Event { constructor(type, init) { super(type); this.detail = init?.detail; } }

function load(file, globals = {}, overrides = {}) {
  const code = ts.transpileModule(fs.readFileSync(path.join(root, file), "utf8"), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020, jsx: ts.JsxEmit.ReactJSX },
  }).outputText;
  const module = { exports: {} };
  vm.runInNewContext(code, { module, exports: module.exports, require: (name) => overrides[name] || (name === "@/lib/snapshot-cache" ? snapshotModule : (name === '@/lib/request-context' ? {requestPath:p=>p,withDeadline:work=>work(new AbortController())} : require(name))),
    process: { env: { NEXT_PUBLIC_FIREBASE_API_KEY: "synthetic-key", NEXT_PUBLIC_FIREBASE_AUTH_DOMAIN: "synthetic-project.firebaseapp.com", NEXT_PUBLIC_FIREBASE_PROJECT_ID: "synthetic-project" } },
    URL, AbortController, Headers, Response, Event, CustomEvent: FakeCustomEvent, setTimeout, clearTimeout, ...globals }, { filename: file });
  return module.exports;
}
const snapshotModule = load("lib/snapshot-cache.ts");
const helper = load("lib/auth.ts");
function sdk(overrides = {}) {
  return { currentUser: user, setPersistence: async () => {}, getRedirectResult: async () => null,
    onAuthStateChanged(callback) { callback(this.currentUser); return () => {}; },
    signInWithPopup: async () => {}, signInWithRedirect: async () => {}, signOut: async () => {}, ...overrides };
}

test("sign-in starts synchronously without a second persistence probe", async () => {
  for (const redirect of [false, true]) {
    const calls = [];
    const auth = sdk({ setPersistence: () => assert.fail("persistence belongs to initialization"),
      signInWithPopup: async () => calls.push("popup"), signInWithRedirect: async () => calls.push("redirect") });
    const pending = helper.googleSignIn(auth, redirect);
    assert.deepEqual(calls, [redirect ? "redirect" : "popup"]);
    await pending;
  }
});

function clock() {
  let id = 0;
  const pending = new Map();
  return { setTimeout(fn, delay) { pending.set(++id, { fn, delay }); return id; },
    clearTimeout(key) { pending.delete(key); },
    elapse(delay) { for (const [key, timer] of [...pending]) if (timer.delay <= delay) { pending.delete(key); timer.fn(); } },
    get size() { return pending.size; } };
}

test("auth observer times out safely and accepts late recovery", () => {
  const timers = clock(), seen = [];
  const helpers = load("lib/auth.ts", timers);
  let observer;
  const auth = sdk({ onAuthStateChanged(next) { observer = next; return () => seen.push("unsubscribed"); } });
  const stop = helpers.observeAuth(auth, { user: value => seen.push(value), error: error => seen.push(error), timeout: () => seen.push("timeout") });
  timers.elapse(12000);
  assert.deepEqual(seen, ["timeout"]);
  assert.equal(auth.currentUser, user);
  observer(user);
  assert.deepEqual(seen, ["timeout", user]);
  stop(); observer(null);
  assert.deepEqual(seen, ["timeout", user, "unsubscribed"]);
});

test("observer success, error and cleanup cancel the startup watchdog", () => {
  for (const mode of ["success", "error", "cleanup"]) {
    const timers = clock(), helpers = load("lib/auth.ts", timers);
    let next, error;
    const auth = sdk({ onAuthStateChanged(n, e) { next = n; error = e; return () => {}; } });
    const stop = helpers.observeAuth(auth, { user() {}, error() {}, timeout: () => assert.fail("watchdog should be cancelled") });
    if (mode === "success") next(user);
    if (mode === "error") error(new Error("offline"));
    if (mode === "cleanup") stop();
    timers.elapse(12000);
    assert.equal(timers.size, 0);
  }
});

test("canonical handoff cannot accept external return targets or carry credentials", () => {
  const link = helper.canonicalAppUrl("synthetic-project", "synthetic-project.firebaseapp.com", new URL("https://synthetic-project.web.app/activity/?id=123&returnTo=https://evil.test&token=secret#secret"));
  assert.equal(link, "https://synthetic-project.firebaseapp.com/activity/?id=123");
  assert.equal(helper.sameOriginAuth("synthetic-project.firebaseapp.com", new URL("https://synthetic-project.web.app/")), false);
  assert.equal(helper.sameOriginAuth("synthetic-project.firebaseapp.com", new URL(link)), true);
  assert.equal(helper.canonicalAppUrl("synthetic-project", "evil.test", new URL(link)), null);
});

function transport(statuses, tokenError = false) {
  const events = [], refreshes = [], requests = [];
  const auth = sdk({ currentUser: { ...user, getIdToken: async (force) => { refreshes.push(force); if (force && tokenError) throw new Error("offline"); return force ? "synthetic-refreshed-token" : "synthetic-token"; } }, signOut: async () => assert.fail("must preserve identity") });
  const api = load("lib/api.ts", { window: { __trainingLabAuth: auth, dispatchEvent: (event) => events.push(event.detail.status) },
    fetch: async (url, init) => { requests.push({ url, init }); return new Response("{}", { status: statuses.shift() }); } }, { react: {} });
  return { api, events, refreshes, requests, auth };
}

test("expired token refreshes once and preserves a successful session", async () => {
  const ctx = transport([401, 200]);
  const response = await ctx.api.authenticatedFetch("/notes", { method: "POST", body: '{"synthetic":true}' });
  assert.equal(response.status, 200);
  assert.deepEqual(ctx.refreshes, [false, true]);
  assert.equal(ctx.requests[1].init.headers.get("Authorization"), "Bearer synthetic-refreshed-token");
  assert.equal(ctx.requests[1].init.body, ctx.requests[0].init.body);
  assert.deepEqual(ctx.events, []);
});

test("repeated401 stops after one retry and gates UI without signing out", async () => {
  const ctx = transport([401, 401, 200]);
  assert.equal((await ctx.api.authenticatedFetch("/today")).status, 401);
  assert.deepEqual(ctx.refreshes, [false, true]);
  assert.deepEqual(ctx.events, [401]);
  assert.ok(ctx.auth.currentUser);
});

test("actual403 gates immediately with no refresh or signOut", async () => {
  const ctx = transport([403]);
  assert.equal((await ctx.api.authenticatedFetch("/today")).status, 403);
  assert.deepEqual(ctx.refreshes, [false]);
  assert.deepEqual(ctx.events, [403]);
  assert.ok(ctx.auth.currentUser);
});

test("transient token refresh failure gates private UI and preserves saved identity", async () => {
  const ctx = transport([401], true);
  await assert.rejects(ctx.api.authenticatedFetch("/today"), /offline/);
  assert.deepEqual(ctx.events, [401]);
  assert.ok(ctx.auth.currentUser);
});

function gateHarness(auth, href = "https://synthetic-project.firebaseapp.com/", ua = "Synthetic Desktop", installed = {}, factory) {
  const slots = [], events = new EventTarget(), timers = clock(), storage = new Map(installed.recovery ? [["training-lab-redirect-recovery", "1"]] : []);
  let cursor = 0, effects = [];
  const location = new URL(href);
  const navigations = [];
  location.assign = (url) => navigations.push(url);
  location.reload = () => navigations.push("reload");
  const window = Object.assign(events, { location, matchMedia: () => ({ matches: installed.displayMode === true }) });
  const react = {
    useState(initial) { const i = cursor++; if (!(i in slots)) slots[i] = initial; return [slots[i], next => { slots[i] = typeof next === "function" ? next(slots[i]) : next; }]; },
    useRef(initial) { const i = cursor++; if (!(i in slots)) slots[i] = { current: initial }; return slots[i]; },
    useEffect(effect, deps) { const i = cursor++; const old = slots[i]; if (!old || deps.some((value, n) => value !== old.deps[n])) effects.push(() => { old?.cleanup?.(); slots[i] = { deps, cleanup: effect() }; }); },
  };
  const jsx = (type, props, key) => ({ type, props, key });
  const localHelper = load("lib/auth.ts", timers);
  const component = load("components/AuthGate.tsx", { window, sessionStorage: { getItem: key => storage.get(key), setItem: (key, value) => storage.set(key, value), removeItem: key => storage.delete(key) }, navigator: { userAgent: ua, maxTouchPoints: 0, standalone: installed.navigatorStandalone, clipboard: { writeText: async () => {} } } },
    { react, "react/jsx-runtime": { jsx, jsxs: jsx, Fragment: "fragment" }, "@/lib/auth": localHelper,
      "@/lib/firebase-client": { createFirebaseClient: factory || (() => auth) }, "@/components/Logo": { Logo: () => null }, "./auth.css": {} });
  function render() { cursor = 0; const tree = component.AuthGate({ children: "PRIVATE-SYNTHETIC" }); const run = effects; effects = []; run.forEach(effect => effect()); return tree; }
  render();
  return { render, window, navigations, storage, elapse: timers.elapse, unmount: () => slots.forEach(slot => slot?.cleanup?.()) };
}
const settle = async () => { for (let i = 0; i < 8; i++) await new Promise((resolve) => setImmediate(resolve)); };
function find(node, text) {
  if (!node || typeof node !== "object") return null;
  if (node.props?.children === text) return node;
  for (const child of [node.props?.children].flat()) { const match = find(child, text); if (match) return match; }
  return null;
}

test("saved user renders even when browser redirect-result never responds", async () => {
  const auth = sdk({ getRedirectResult: () => new Promise(() => {}) });
  const gate = gateHarness(auth);
  await settle();
  assert.ok(find(gate.render(), "synthetic@example.test"));
  assert.ok(!find(gate.render(), "Continue with Google"));
});

test("popup-blocked fallback redirects only on the same auth host", async () => {
  let redirects = 0;
  const auth = sdk({ currentUser: null, signInWithPopup: async () => { throw { code: "auth/popup-blocked" }; }, signInWithRedirect: async () => { redirects++; } });
  const gate = gateHarness(auth); await settle();
  await find(gate.render(), "Continue with Google").props.onClick();
  assert.ok(find(gate.render(), "Continue in this tab"));
  await find(gate.render(), "Continue in this tab").props.onClick();
  assert.equal(redirects, 1);
});

test("mobile web.app sign-in hands off to canonical app before OAuth", async () => {
  const auth = sdk({ currentUser: null, signInWithPopup: async () => assert.fail("wrong-origin popup"), signInWithRedirect: async () => assert.fail("wrong-origin redirect") });
  const gate = gateHarness(auth, "https://synthetic-project.web.app/plan/?returnTo=https://evil.test", "iPhone");
  await settle(); await find(gate.render(), "Continue with Google").props.onClick();
  assert.deepEqual(gate.navigations, ["https://synthetic-project.firebaseapp.com/plan/"]);
});

test("mobile canonical app uses redirect and an existing web.app session stays put", async () => {
  let redirects = 0;
  const auth = sdk({ currentUser: null, signInWithPopup: async () => assert.fail("mobile uses redirect"), signInWithRedirect: async () => { redirects++; } });
  const gate = gateHarness(auth, "https://synthetic-project.firebaseapp.com/", "iPhone");
  await settle(); await find(gate.render(), "Continue with Google").props.onClick();
  assert.equal(redirects, 1);
  const saved = gateHarness(sdk(), "https://synthetic-project.web.app/", "iPhone");
  await settle();
  assert.ok(find(saved.render(), "synthetic@example.test"));
  assert.deepEqual(saved.navigations, []);
});

test("installed app detection supports iOS and the standalone display-mode standard", () => {
  assert.equal(helper.isInstalledApp(true, false), true);
  assert.equal(helper.isInstalledApp(undefined, true), true);
  assert.equal(helper.isInstalledApp(false, false), false);
  assert.equal(helper.isInstalledApp(undefined), false);
});

test("Home Screen sign-in keeps either Hosting origin and uses a popup", async () => {
  for (const host of ["web.app", "firebaseapp.com"]) {
    for (const installed of [{ navigatorStandalone: true }, { displayMode: true }]) {
      const calls = [];
      const auth = sdk({ currentUser: null, setPersistence: async (value) => calls.push(value),
        signInWithPopup: async () => calls.push("popup"),
        signInWithRedirect: async () => assert.fail("must not navigate the installed app") });
      const gate = gateHarness(auth, `https://synthetic-project.${host}/plan/`, "iPhone", installed);
      await settle();
      calls.length = 0;
      assert.ok(!find(gate.render(), "Open Training Lab sign-in"));
      await find(gate.render(), "Continue with Google").props.onClick();
      assert.deepEqual(calls, ["popup"]);
      assert.deepEqual(gate.navigations, []);
    }
  }
});

test("blocked Home Screen popup remains retryable without an external redirect fallback", async () => {
  for (const host of ["web.app", "firebaseapp.com"]) {
    const auth = sdk({ currentUser: null, signInWithPopup: async () => { throw { code: "auth/popup-blocked" }; },
      signInWithRedirect: async () => assert.fail("must not leave installed scope") });
    const gate = gateHarness(auth, `https://synthetic-project.${host}/`, "iPhone", { navigatorStandalone: true });
    await settle();
    await find(gate.render(), "Continue with Google").props.onClick();
    assert.ok(find(gate.render(), "Continue with Google"));
    assert.ok(!find(gate.render(), "Continue in this tab"));
    assert.ok(find(gate.render(), "Open Training Lab sign-in"));
    assert.deepEqual(gate.navigations, []);
  }
});

test("saved Home Screen session restores without popup, redirect or handoff", async () => {
  const auth = sdk({ signInWithPopup: async () => assert.fail("must restore without signing in"),
    signInWithRedirect: async () => assert.fail("must restore without redirecting") });
  const gate = gateHarness(auth, "https://synthetic-project.web.app/", "iPhone", { navigatorStandalone: true });
  await settle();
  assert.ok(find(gate.render(), "synthetic@example.test"));
  assert.deepEqual(gate.navigations, []);
});

test("repeated401 offers explicit saved-session retry without signOut", async () => {
  const refreshes = [];
  const auth = sdk({ currentUser: { ...user, getIdToken: async (force) => { refreshes.push(force); return "synthetic-token"; } }, signOut: async () => assert.fail("must preserve identity") });
  const gate = gateHarness(auth); await settle();
  gate.window.dispatchEvent(new FakeCustomEvent("training-lab-auth-error", { detail: { status: 401 } }));
  assert.ok(find(gate.render(), "Reconnect your session"));
  assert.ok(!find(gate.render(), "synthetic@example.test"));
  await find(gate.render(), "Retry saved session").props.onClick();
  assert.deepEqual(refreshes, [true]);
  assert.ok(find(gate.render(), "synthetic@example.test"));
});

test("redirect startup error shows a retryable sign-in screen without looping", async () => {
  const auth = sdk({ currentUser: null, getRedirectResult: async () => { throw { code: "auth/missing-initial-state" }; }, signInWithRedirect: async () => assert.fail("must not automatically redirect") });
  const gate = gateHarness(auth); await settle();
  assert.ok(find(gate.render(), "Sign in to continue"));
  assert.ok(find(gate.render(), "Continue with Google"));
  assert.ok(find(gate.render(), "This browser could not save the sign-in session. Open the link below in regular Safari or your usual browser, then sign in there."));
});

test("403 gates private content until an explicit account switch", async () => {
  let signouts = 0;
  const auth = sdk({ signOut: async () => { signouts++; } });
  const gate = gateHarness(auth); await settle();
  gate.window.dispatchEvent(new FakeCustomEvent("training-lab-auth-error", { detail: { status: 403 } }));
  assert.ok(find(gate.render(), "Account not authorized"));
  assert.ok(!find(gate.render(), "synthetic@example.test"));
  assert.equal(signouts, 0);
  await find(gate.render(), "Use another Google account").props.onClick();
  assert.equal(signouts, 1);
});

test("media upload retries401 once but preserves local draft UI on recoverable failure", async () => {
  const ctx = transport([401, 401]);
  await assert.rejects(ctx.api.authenticatedMediaUpload('/media/abc123?context=thought', { method: 'PUT', body: 'audio' }), /another tab.*download/);
  assert.deepEqual(ctx.refreshes, [false, true]);
  assert.deepEqual(ctx.events, []);
  assert.equal(ctx.requests[1].init.body, 'audio');
});

test("media upload token refresh failure keeps same-account local draft", async () => {
  const ctx = transport([401], true);
  await assert.rejects(ctx.api.authenticatedMediaUpload('/media/abc123?context=thought', { method: 'PUT', body: 'audio' }), /download your local draft/);
  assert.deepEqual(ctx.events, []);
  assert.ok(ctx.auth.currentUser);
});

test("media upload403 still gates private content", async () => {
  const ctx = transport([403]);
  const response = await ctx.api.authenticatedMediaUpload('/media/abc123?context=thought', { method: 'PUT', body: 'audio' });
  assert.equal(response.status, 403);
  assert.deepEqual(ctx.events, [403]);
  assert.deepEqual(ctx.refreshes, [false]);
});

test("media upload never sends a draft after the current account changes during token acquisition", async () => {
  const ctx = transport([200]);
  ctx.auth.currentUser.getIdToken = async () => { ctx.auth.currentUser = { ...user, email: 'other@example.test' }; return 'old-account-token'; };
  await assert.rejects(ctx.api.authenticatedMediaUpload('/media/abc123?context=thought', { method: 'PUT', body: 'audio' }), /account changed/);
  assert.equal(ctx.requests.length, 0);
  assert.ok(ctx.events.includes(403));
});

test("media upload-only exception cannot be used for reads or unrelated writes", async () => {
  const ctx = transport([200]);
  await assert.rejects(ctx.api.authenticatedMediaUpload('/media/abc123/content', { method: 'GET' }), /Expected a private media upload/);
  await assert.rejects(ctx.api.authenticatedMediaUpload('/athlete', { method: 'PUT' }), /Expected a private media upload/);
  assert.equal(ctx.requests.length, 0);
});

test("account switching gives the protected subtree a new key to clear cached media and drafts", async () => {
  let observer;
  const auth = sdk({ currentUser: { ...user, uid: 'account-a' }, onAuthStateChanged(callback) { observer = callback; callback(this.currentUser); return () => {}; } });
  const gate = gateHarness(auth); await settle();
  assert.equal(gate.render().key, 'account-a');
  auth.currentUser = { ...user, uid: 'account-b', email: 'other@example.test' };
  observer(auth.currentUser);
  assert.equal(gate.render().key, 'account-b');
});


test("weather backfill is distinguished from missing Garmin core data", () => {
  const { syncMessage } = load("lib/sync-message.ts");
  assert.match(syncMessage({ partial: true, warnings: ["weather_backfill"], progress: { coreComplete: true, weatherRemaining: 2 } }), /Garmin data is saved.*2 activities/);
  assert.match(syncMessage({ partial: true, warnings: ["upstream_unavailable"], progress: { coreComplete: false } }), /some Garmin data is not available/);
});

test("Home Screen startup skips persistence and redirect requests entirely", async () => {
  const auth = sdk({ setPersistence: () => assert.fail("must not probe persistence twice"),
    getRedirectResult: () => assert.fail("popup-only startup must not open auth iframe") });
  const gate = gateHarness(auth, "https://synthetic-project.web.app/", "iPhone", { navigatorStandalone: true });
  await settle();
  assert.ok(find(gate.render(), "synthetic@example.test"));
});

test("stalled startup exposes retry and reload without exposing private data or clearing identity", async () => {
  let callback, subscriptions = 0, unsubscriptions = 0;
  const auth = sdk({ onAuthStateChanged(next) { callback = next; subscriptions++; return () => unsubscriptions++; },
    signOut: () => assert.fail("timeout must preserve credentials") });
  const gate = gateHarness(auth, "https://synthetic-project.web.app/", "iPhone", { navigatorStandalone: true });
  assert.ok(find(gate.render(), "Checking your session"));
  gate.elapse(12000);
  assert.ok(find(gate.render(), "Connection needs a retry"));
  assert.ok(!find(gate.render(), "PRIVATE-SYNTHETIC"));
  assert.equal(auth.currentUser, user);
  await find(gate.render(), "Retry session check").props.onClick();
  gate.render();
  assert.equal(subscriptions, 2);
  assert.equal(unsubscriptions, 1);
  gate.elapse(12000);
  await find(gate.render(), "Reload app").props.onClick();
  assert.deepEqual(gate.navigations, ["reload"]);
  callback(user);
  assert.ok(find(gate.render(), "synthetic@example.test"));
});

test("synchronous SDK startup failure can retry without deleting saved data", () => {
  let attempts = 0;
  const auth = sdk();
  const gate = gateHarness(auth, undefined, undefined, {}, () => { if (++attempts === 1) throw Error("synthetic startup failure"); return auth; });
  assert.ok(find(gate.render(), "Connection needs a retry"));
  find(gate.render(), "Retry session check").props.onClick();
  gate.render();
  assert.ok(find(gate.render(), "synthetic@example.test"));
  assert.equal(attempts, 2);
});

test("a pending popup has a distinct screen and can be cancelled without signing out", async () => {
  let rejectPopup;
  const auth = sdk({ currentUser: null, signInWithPopup: () => new Promise((_, reject) => { rejectPopup = reject; }), signOut: () => assert.fail("cancel must not clear identity") });
  const gate = gateHarness(auth, "https://synthetic-project.web.app/", "iPhone", { navigatorStandalone: true });
  const pending = find(gate.render(), "Continue with Google").props.onClick();
  assert.ok(find(gate.render(), "Complete Google sign-in"));
  assert.ok(!find(gate.render(), "Checking your session"));
  find(gate.render(), "Back to sign-in").props.onClick();
  const message = "If a Google sign-in window is open, close it before trying again.";
  assert.ok(find(gate.render(), message));
  rejectPopup({ code: "auth/popup-closed-by-user" }); await pending;
  assert.ok(find(gate.render(), message));
  assert.deepEqual(gate.navigations, []);
});

test("pending popup timeout is retryable and does not navigate out of Home Screen app", async () => {
  const auth = sdk({ currentUser: null, signInWithPopup: () => new Promise(() => {}) });
  const gate = gateHarness(auth, "https://synthetic-project.web.app/", "iPhone", { navigatorStandalone: true });
  const pending = find(gate.render(), "Continue with Google").props.onClick();
  gate.elapse(90000); await pending;
  assert.ok(find(gate.render(), "Continue with Google"));
  assert.ok(find(gate.render(), "Google sign-in is taking too long. Close any sign-in window, then try again."));
  assert.deepEqual(gate.navigations, []);
});

test("Firebase adapter preserves durable stores and defers resolver only for installed mode", async () => {
  for (const installed of [true, false]) {
    const calls = [], native = { currentUser: user };
    const resolver = {}, idb = {}, local = {};
    const module = load("lib/firebase-client.ts", {}, {
      "./auth": helper,
      "firebase/app": { getApps: () => [], initializeApp: config => ({ config }) },
      "firebase/auth": {
        indexedDBLocalPersistence: idb, browserLocalPersistence: local, browserPopupRedirectResolver: resolver,
        initializeAuth: (app, options) => { calls.push({ app, options }); return native; },
        getAuth: () => assert.fail("must initialize with explicit dependencies"),
        onAuthStateChanged: (auth, next) => { assert.equal(auth, native); next(auth.currentUser); return () => {}; },
        getRedirectResult: async (auth, selected) => { assert.equal(auth, native); assert.equal(selected, resolver); return null; },
        GoogleAuthProvider: class {},
        signInWithPopup: async (auth, provider, selected) => { assert.equal(auth, native); assert.equal(selected, resolver); calls.push("popup"); },
        signInWithRedirect: async (auth, provider, selected) => { assert.equal(auth, native); assert.equal(selected, resolver); calls.push("redirect"); },
        signOut: async auth => assert.equal(auth, native),
      },
    });
    const auth = module.createFirebaseClient({ projectId: "synthetic-project" }, installed);
    assert.equal(calls[0].options.persistence[0], idb);
    assert.equal(calls[0].options.persistence[1], local);
    assert.equal(calls[0].options.popupRedirectResolver, installed ? undefined : resolver);
    assert.equal(auth.currentUser, user);
    await auth.signInWithPopup();
    assert.equal(calls.at(-1), "popup");
    native.currentUser = null;
    assert.equal(auth.currentUser, null);
  }
});

test("Reload app requests legacy redirect recovery without touching credentials", () => {
  const auth = sdk({ onAuthStateChanged() { return () => {}; } });
  const gate = gateHarness(auth, "https://synthetic-project.web.app/", "iPhone", { navigatorStandalone: true });
  gate.elapse(12000);
  find(gate.render(), "Reload app").props.onClick();
  assert.equal(gate.storage.get("training-lab-redirect-recovery"), "1");
  assert.equal(auth.currentUser, user);
  assert.deepEqual(gate.navigations, ["reload"]);
});

test("legacy recovery consumes redirect result and removes only its non-secret flag", async () => {
  let redirectChecks = 0;
  const auth = sdk({ getRedirectResult: async () => { redirectChecks++; return { user }; } });
  const gate = gateHarness(auth, "https://synthetic-project.web.app/", "iPhone", { navigatorStandalone: true, recovery: true }, (config, installed, recovery) => {
    assert.equal(installed, true); assert.equal(recovery, true); return auth;
  });
  await settle();
  assert.equal(redirectChecks, 1);
  assert.ok(!gate.storage.has("training-lab-redirect-recovery"));
  assert.ok(find(gate.render(), "synthetic@example.test"));
});

test("late token retry cannot remount private UI after a forbidden response", async () => {
  let finish;
  const auth = sdk({ currentUser: { ...user, getIdToken: () => new Promise(resolve => { finish = resolve; }) } });
  const gate = gateHarness(auth);
  gate.window.dispatchEvent(new FakeCustomEvent("training-lab-auth-error", { detail: { status: 401 } }));
  const pending = find(gate.render(), "Retry saved session").props.onClick();
  gate.window.dispatchEvent(new FakeCustomEvent("training-lab-auth-error", { detail: { status: 403 } }));
  finish("synthetic-token"); await pending;
  assert.ok(find(gate.render(), "Account not authorized"));
  assert.ok(!find(gate.render(), "synthetic@example.test"));
});
