"use client";

import { useEffect, useRef } from "react";
import { autoRefreshIfStale } from "@/lib/refresh";
import { SNAPSHOT_FRESH_AGE } from "@/lib/snapshot-cache";
import type { Meta } from "@/lib/types";

// Starts one Garmin refresh when the app opens, or comes back to the front,
// and the last sync is more than three hours old. Pass meta only for a live,
// signed-in screen; pass undefined for sample data, loading and errors.
// The once-per-30-minutes limit lives in lib/refresh.ts.
export function useAutoRefresh(meta: Meta | undefined) {
  // Only trust a sync time the server reported moments ago. A screen restored
  // from the saved copy on this device may show an old one; the page is
  // already re-reading it, and this runs again when the fresh answer lands.
  const snapshot = meta?.clientSnapshot;
  const settled = Boolean(meta && snapshot && !snapshot.refreshing && !snapshot.failed);
  const savedAt = snapshot?.savedAt ?? 0;
  const lastSyncAt = meta?.lastSyncAt;
  const latest = useRef({ settled, savedAt, lastSyncAt });
  latest.current = { settled, savedAt, lastSyncAt };

  useEffect(() => {
    const check = () => {
      const current = latest.current;
      if (current.settled && Date.now() - current.savedAt < SNAPSHOT_FRESH_AGE) autoRefreshIfStale(current.lastSyncAt);
    };
    check();
    // Coming back to the app: give the page a moment to re-read first.
    let timer: ReturnType<typeof setTimeout> | undefined;
    const back = () => {
      if (document.visibilityState !== "visible") return;
      clearTimeout(timer);
      timer = setTimeout(check, 1500);
    };
    document.addEventListener("visibilitychange", back);
    return () => {
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", back);
    };
  }, [settled, savedAt, lastSyncAt]);
}
