"use client";

import { useEffect, useRef, useState } from "react";
import { snapshotCache, SNAPSHOT_FRESH_AGE, type Snapshot } from "@/lib/snapshot-cache";

import { requestPath, withDeadline } from "@/lib/request-context";

const BASE = process.env.NEXT_PUBLIC_API_BASE || "";

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

async function authHeaders(headers?: HeadersInit, forceRefresh = false): Promise<Headers> {
  const result = new Headers(headers);
  const user = window.__trainingLabAuth?.currentUser;
  if (!user) throw new ApiError(401, "Sign in required.");
  result.set("Authorization", `Bearer ${await user.getIdToken(forceRefresh)}`);
  return result;
}

export async function authenticatedFetch(path: string, init: RequestInit = {}): Promise<Response> {
  const owner = window.__trainingLabAuth?.currentUser;
  const assertOwner = () => {
    if (!owner || window.__trainingLabAuth?.currentUser !== owner) throw new ApiError(401, "The signed-in account changed.");
  };
  const request = async (forceRefresh: boolean) => withDeadline(async signal => {
    assertOwner();
    const headers = await authHeaders(init.headers, forceRefresh);
    assertOwner();
    const response = await fetch(`${BASE}/api${requestPath(path)}`, { ...init, signal, cache: "no-store", headers });
    assertOwner();
    return response;
    // Coach writes a whole season in one answer, which can take two minutes.
    // Reading a batch of new runs is several Coach answers in a row. A sync asks
    // Garmin one thing a second; hanging up on it can leave it stuck halfway.
  }, path.split("?")[0] === "/sync" ? 280_000 : path.split("?")[0] === "/season" ? 170_000 : path.split("?")[0] === "/runs/read" ? 120_000 : path.split("?")[0].startsWith("/coach") ? 90_000 : init.method ? 90_000 : 30_000);
  let response = await request(false);
  if (response.status === 401) {
    // The gateway/backend auth guard rejects these before running the handler.
    // Retry once with an SDK-refreshed ID token; never discard a saved identity
    // just because an API request or refresh temporarily fails.
    try {
      response = await request(true);
    } catch (error) {
      if (window.__trainingLabAuth?.currentUser === owner) {
        snapshotCache.clear();
        window.dispatchEvent(new CustomEvent("training-lab-auth-error", { detail: { status: 401 } }));
      }
      throw error;
    }
  }
  if (response.status === 401 || response.status === 403) {
    snapshotCache.clear();
    window.dispatchEvent(new CustomEvent("training-lab-auth-error", { detail: { status: response.status } }));
  }
  if (response.ok && !path.split("?")[0].startsWith("/coach") && init.method && !["GET", "HEAD", "OPTIONS"].includes(init.method.toUpperCase())) snapshotCache.invalidate();
  return response;
}

// Upload-only exception: retain a local unsaved draft on a recoverable token
// failure. Reads and deletes must continue to use authenticatedFetch and gate.
export async function authenticatedMediaUpload(path: string, init: RequestInit): Promise<Response> {
  if (init.method !== "PUT" || !/^\/media\/[0-9a-f-]+\?/.test(path)) throw new Error("Expected a private media upload.");
  const owner = window.__trainingLabAuth?.currentUser;
  const gate = (status: number) => window.dispatchEvent(new CustomEvent("training-lab-auth-error", { detail: { status } }));
  const assertOwner = () => {
    if (!owner || window.__trainingLabAuth?.currentUser !== owner) {
      gate(403);
      throw new ApiError(403, "The signed-in account changed. The previous account's draft cannot be uploaded.");
    }
  };
  const retryMessage = "Your session could not be verified. Sign in again with the same account in another tab, then retry, or download your local draft before leaving.";
  const request = async (force: boolean) => {
    assertOwner();
    const token = await owner!.getIdToken(force);
    assertOwner();
    const headers = new Headers(init.headers);
    headers.set("Authorization", `Bearer ${token}`);
    const response = await fetch(`${BASE}/api${path}`, { ...init, cache: "no-store", headers });
    assertOwner();
    return response;
  };
  let response: Response;
  try {
    response = await request(false);
    if (response.status === 401) response = await request(true);
  } catch (error) {
    assertOwner();
    if (error instanceof ApiError && error.status === 403) throw error;
    throw new ApiError(401, retryMessage);
  }
  if (response.status === 403) gate(403);
  if (response.status === 401) throw new ApiError(401, retryMessage);
  return response;
}

async function payload<T>(response: Response): Promise<T> {
  const body = await withDeadline(() => response.json(), 30_000);
  if (!response.ok) {
    const detail = typeof body.detail === "string" ? body.detail : "The API rejected that.";
    throw new ApiError(response.status, detail);
  }
  return body as T;
}

// Deduplicate shared resources (Today + Coach, concurrent mounts, Strict Mode).
const requests = new Map<string, Promise<Snapshot>>();
let sessionCheck: { key: string; promise: Promise<void> } | undefined;

async function restoreSnapshots(): Promise<void> {
  if (snapshotCache.authorized() || !snapshotCache.enabled()) return;
  const uid = snapshotCache.identity(), generation = snapshotCache.generation();
  const key = `${uid}:${generation}`;
  if (sessionCheck?.key === key) return sessionCheck.promise;
  const promise = (async () => {
    // This endpoint performs the same revoked-token/allowlist guard as all
    // private routes, without loading the athlete's full history from Firestore.
    const response = await authenticatedFetch("/session");
    const session = await payload<{ authorized: boolean }>(response);
    if (session.authorized !== true || !snapshotCache.authorize(uid, generation)) throw new Error("Session changed.");
  })();
  sessionCheck = { key, promise };
  try { await promise; } finally { if (sessionCheck?.promise === promise) sessionCheck = undefined; }
}

function loadSnapshot(path: string): Promise<Snapshot> {
  const uid = snapshotCache.identity(), generation = snapshotCache.generation();
  const key = `${uid}:${generation}:${path}`;
  const current = requests.get(key);
  if (current) return current;
  const request = (async () => {
    const json = await payload<unknown>(await authenticatedFetch(path));
    if (!snapshotCache.authorize(uid, generation)) throw new Error("Session changed.");
    return snapshotCache.write(path, json, uid, generation) || { data: json, savedAt: Date.now() };
  })();
  requests.set(key, request);
  request.finally(() => { if (requests.get(key) === request) requests.delete(key); }).catch(() => {});
  return request;
}

function visibleSnapshot<T>(snapshot: Snapshot, refreshing: boolean, failed = false): T {
  const data = snapshot.data;
  if (typeof data !== "object" || data === null || !("meta" in data)) return data as T;
  return { ...data, meta: { ...(data as { meta: object }).meta,
    clientSnapshot: { savedAt: snapshot.savedAt, refreshing, failed } } } as T;
}

export function useLab<T>(path: string, fallback: T): { data: T; source: "loading" | "sample" | "api" | "error"; reload: () => void } {
  path = requestPath(path);
  const initial = snapshotCache.read(path);
  const [view, setView] = useState<{ path: string; data: T; source: "loading" | "sample" | "api" | "error" }>({
    path, data: initial ? visibleSnapshot<T>(initial, false) : fallback, source: initial ? "api" : "loading",
  });
  const [tick, setTick] = useState(0);
  const force = useRef(false);
  const visible = useRef(view);
  visible.current = view;

  useEffect(() => {
    const refresh = () => { force.current = true; setTick(value => value + 1); };
    const recheck = () => { if (document.visibilityState === "visible") setTick(value => value + 1); };
    window.addEventListener("training-lab-data-refresh", refresh);
    window.addEventListener("online", refresh);
    document.addEventListener("visibilitychange", recheck);
    return () => {
      window.removeEventListener("training-lab-data-refresh", refresh);
      window.removeEventListener("online", refresh);
      document.removeEventListener("visibilitychange", recheck);
    };
  }, []);

  useEffect(() => {
    let cancel = false;
    const prior = visible.current;
    const lastVisible = snapshotCache.authorized() && prior.path === path && prior.source === "api"
      ? { data: prior.data, savedAt: (prior.data as { meta?: { clientSnapshot?: { savedAt: number } } })?.meta?.clientSnapshot?.savedAt || Date.now() } : undefined;
    let cached = snapshotCache.read(path) || lastVisible;
    const forceRefresh = force.current;
    force.current = false;
    const publish = (data: T, source: "loading" | "sample" | "api" | "error") => { if (!cancel) setView({ path, data, source }); };
    async function run() {
      try {
        await restoreSnapshots();
        if (cancel) return;
        const stored = snapshotCache.read(path);
        cached = stored || lastVisible;
        const fresh = stored && Date.now() - stored.savedAt < SNAPSHOT_FRESH_AGE;
        if (cached) publish(visibleSnapshot<T>(cached, !fresh || forceRefresh), "api");
        else setView(previous => previous.path === path && previous.source === "api" ? previous : { path, data: fallback, source: "loading" });
        if (fresh && !forceRefresh) return;
        const snapshot = await loadSnapshot(path);
        publish(visibleSnapshot<T>(snapshot, false), "api");
      } catch (error) {
        if (cancel) return;
        if (error instanceof ApiError && [401,403].includes(error.status)) { publish(fallback,"error"); return; }
        if (cached) publish(visibleSnapshot<T>(cached, false, true), "api");
        else setView(previous => previous.path === path && previous.source === "api" ? previous : { path, data: fallback, source: "error" });
      }
    }
    run();
    return () => { cancel = true; };
  }, [path, tick]);

  // Never briefly render the prior activity/route while its effect catches up.
  return { data: view.path === path ? view.data : fallback, source: view.path === path ? view.source : "loading",
    reload: () => { force.current = true; setTick(value => value + 1); } };
}

async function send<T>(method: "POST" | "PUT" | "PATCH", path: string, body: unknown): Promise<T> {
  const response = await authenticatedFetch(path, {
    method,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  return payload<T>(response);
}

export function postJson<T>(path: string, body: unknown): Promise<T> {
  return send<T>("POST", path, body);
}

export function putJson<T>(path: string, body: unknown): Promise<T> {
  return send<T>("PUT", path, body);
}

export function patchJson<T>(path: string, body: unknown): Promise<T> {
  return send<T>("PATCH", path, body);
}
