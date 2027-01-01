"use client";

import { useSyncExternalStore } from "react";
import { authenticatedFetch } from "@/lib/api";
import { syncMessage, type SyncResult } from "@/lib/sync-message";

const initial = { busy: false, note: "", backfilling: false };
let backfilling = false;
let cancelWait: (() => void) | null = null;
let state = initial;
let stateOwner: unknown = null;
let pending: Promise<void> | null = null;
// The sync's own message, and a line about Coach reading new runs. While Coach
// is reading, its line shows; the sync message comes back if nothing was read.
let syncNote = "";
let readNote = "";
let reading = false;
const listeners = new Set<() => void>();
function emit(busy: boolean) {
  state = { busy, note: readNote || syncNote, backfilling };
  listeners.forEach(listener => listener());
}
function publish(busy: boolean, note: string) {
  syncNote = note;
  emit(busy);
}
export function useRefresh() {
  return useSyncExternalStore(listener => { listeners.add(listener); return () => { listeners.delete(listener); }; }, () => window.__trainingLabAuth?.currentUser === stateOwner ? state : initial, () => initial);
}

// What starts on its own, and what never does:
// - A Garmin refresh starts by itself when the app opens or comes back to the
//   front and the last sync is more than three hours old (see
//   components/useAutoRefresh.ts): at most once per 30 minutes, never in sample
//   mode, never signed out, never while one is already running.
// - After any sync that worked, Coach reads new runs in the background.
// - The weather backfill below stays strictly opt-in. Nothing starts it but a tap.
export const STALE_SYNC_MS = 3 * 60 * 60 * 1000;
export const AUTO_REFRESH_GAP_MS = 30 * 60 * 1000;
let lastAutoRefresh = 0;

/** Pure rule for the automatic refresh, so it can be tested without a browser. */
export function shouldAutoRefresh(input: { lastSyncAt?: string | null; now: number; lastAutoAt: number; live: boolean; signedIn: boolean; busy: boolean; visible: boolean }): boolean {
  if (!input.live || !input.signedIn || input.busy || !input.visible) return false;
  if (input.lastAutoAt && input.now - input.lastAutoAt < AUTO_REFRESH_GAP_MS) return false;
  const synced = input.lastSyncAt ? Date.parse(input.lastSyncAt) : NaN;
  return !Number.isFinite(synced) || input.now - synced > STALE_SYNC_MS;
}

/** Starts one refresh if the data is stale. Call only for a live, signed-in screen. */
export function autoRefreshIfStale(lastSyncAt: string | null | undefined): boolean {
  const now = Date.now();
  if (!shouldAutoRefresh({ lastSyncAt, now, lastAutoAt: lastAutoRefresh, live: true, signedIn: Boolean(window.__trainingLabAuth?.currentUser), busy: Boolean(pending), visible: document.visibilityState === "visible" })) return false;
  lastAutoRefresh = now;
  void refreshTrainingData();
  return true;
}

// Coach reads runs it has not seen yet. Runs beside the sync, never inside it:
// the sync does not wait for this, and nothing here can fail it.
async function readNewRuns(owner: unknown): Promise<void> {
  if (reading || !owner) return;
  reading = true;
  const mine = () => window.__trainingLabAuth?.currentUser === owner && stateOwner === owner;
  readNote = "Coach is reading your new runs…";
  emit(state.busy);
  try {
    const response = await authenticatedFetch("/runs/read", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
    const body = response.ok ? await response.json().catch(() => ({})) : {};
    const count = Number.isInteger(body.read) ? body.read as number : 0;
    if (count > 0 && mine()) {
      syncNote = `Coach read ${count} new ${count === 1 ? "run" : "runs"}.`;
      window.dispatchEvent(new Event("training-lab-data-refresh"));
    }
  } catch {
    // Stay silent: the sync itself worked, and the next refresh tries again.
  } finally {
    reading = false;
    readNote = "";
    if (mine()) emit(state.busy);
  }
}

export function startWeatherBackfill(): Promise<void> {
  if (pending) return pending;
  backfilling = true;
  return refreshTrainingData();
}

export function pauseWeatherBackfill(): void {
  backfilling = false;
  cancelWait?.();
  publish(state.busy, "Weather backfill paused. Saved batches are kept; an in-flight batch may still finish.");
}

function waitForNextBatch(delay: number): Promise<void> {
  return new Promise(resolve => {
    const timer = setTimeout(done, delay);
    function done() { clearTimeout(timer); cancelWait = null; resolve(); }
    cancelWait = done;
  });
}

// One sync operation across navigation, the More menu and pull gestures.
export function refreshTrainingData(): Promise<void> {
  if (pending) return pending;
  const owner = window.__trainingLabAuth?.currentUser;
  stateOwner = owner;
  let stopped = false;
  let readStarted = false; // One read per refresh, not one per weather batch.
  const stopForAuth = () => { stopped = true; backfilling = false; cancelWait?.(); readNote = ""; publish(state.busy, ""); };
  window.addEventListener("training-lab-sign-out", stopForAuth);
  window.addEventListener("training-lab-auth-error", stopForAuth);
  publish(true, "Refreshing Garmin data…");
  pending = Promise.resolve().then(async () => {
    try {
      let previousRemaining: number | null = null;
      let stalled = 0;
      for (let batch = 0; batch < 100; batch++) {
        if (stopped || !owner || window.__trainingLabAuth?.currentUser !== owner) return;
        const response = await authenticatedFetch(backfilling ? "/sync" : "/sync?force=true", { method: "POST" });
        const body = await response.json().catch(() => ({}));
        if (stopped || window.__trainingLabAuth?.currentUser !== owner) return;
        if (!response.ok) {
          const detail = typeof body.detail === "string" ? body.detail : "";
          // Server wording is for engineers. Say what to do next instead.
          publish(true, /demo|sample/i.test(detail) ? "Sample refreshed. Live Garmin is not connected." : "Couldn’t refresh. Try again in a minute.");
          return;
        }
        publish(true, syncMessage(body as SyncResult));
        window.dispatchEvent(new Event("training-lab-data-refresh"));
        if (!readStarted && !body.sample && body.live !== false) { readStarted = true; void readNewRuns(owner); }
        if (!backfilling || body.sample || body.live === false || !body.partial) return;
        const weatherQueue = body.warnings?.includes("weather_backfill") && body.progress?.coreComplete;
        const coolingDown = body.skipped && Number.isFinite(Date.parse(body.retryAfterAt));
        if (!weatherQueue && !coolingDown) return; // Stop on provider/budget/core-data problems.
        const remaining = body.progress?.weatherRemaining;
        if (Number.isInteger(remaining) && remaining >= 0) {
          stalled = previousRemaining !== null && remaining >= previousRemaining ? stalled + 1 : 0;
          previousRemaining = remaining;
          if (stalled >= 3) {
            publish(true, "Weather backfill paused because the queue is not making progress. Saved data is kept.");
            return;
          }
        }
        if (batch === 99) {
          publish(true, "Weather backfill paused after 100 batches. Start again to continue from the saved checkpoint.");
          return;
        }
        const retry = Date.parse(body.retryAfterAt);
        if (!Number.isFinite(retry)) return; // Never guess through an unknown provider cooldown.
        const delay = Math.max(61_000, retry - Date.now() + 1_000);
        if (delay > 2_147_000_000) return; // Avoid browser timer overflow causing an immediate retry.
        const queue = previousRemaining === null ? "" : ` ${previousRemaining} activities remain.`;
        const estimate = previousRemaining === null ? "" : ` About ${Math.ceil(previousRemaining / 3 * delay / 60_000)} minutes at this rate, excluding request time or new throttling.`;
        publish(true, `Weather backfill is running.${queue} Next batch after ${new Date(Date.now() + delay).toLocaleTimeString()}.${estimate} Keep this app open.`);
        await waitForNextBatch(delay);
        if (!backfilling) return;
      }

    } catch {
      if (window.__trainingLabAuth?.currentUser === owner) publish(true, "Refresh could not reach the server.");
    } finally {
      window.removeEventListener("training-lab-sign-out", stopForAuth);
      window.removeEventListener("training-lab-auth-error", stopForAuth);
      backfilling = false;
      publish(false, !stopped && window.__trainingLabAuth?.currentUser === owner ? syncNote : "");
      pending = null;
    }
  });
  return pending;
}
