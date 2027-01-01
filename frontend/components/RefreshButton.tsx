"use client";

import { refreshTrainingData, useRefresh } from "@/lib/refresh";

export function RefreshButton() {
  const { busy } = useRefresh();
  return (
    <button type="button" className="refresh-btn" onClick={() => void refreshTrainingData()} disabled={busy}>
      <svg aria-hidden="true" width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round"><path d="M20 7v5h-5"/><path d="M4 17v-5h5"/><path d="M5.6 9a7 7 0 0 1 11.6-2L20 12M4 12l2.8 5a7 7 0 0 0 11.6-2"/></svg>
      {busy ? "Refreshing…" : "Refresh Garmin data"}
    </button>
  );
}
