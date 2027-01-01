export type SyncResult = {
  sample?: boolean;
  live?: boolean;
  message?: string;
  skipped?: boolean;
  reason?: string;
  partial?: boolean;
  activities?: number;
  warnings?: string[];
  progress?: { coreComplete?: boolean; weatherRemaining?: number | null };
  retryAfterAt?: string | null;
};

export function retryMessage(retryAfterAt?: string | null): string {
  const parsed = retryAfterAt ? new Date(retryAfterAt) : null;
  return parsed && !Number.isNaN(parsed.getTime())
    ? ` Try again after ${parsed.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })}.`
    : "";
}

export function syncMessage(result: SyncResult): string {
  if (result.sample || result.live === false) return result.message || "Sample refreshed. Live Garmin is not connected.";
  const retry = retryMessage(result.retryAfterAt);
  if (result.skipped && result.partial) return `Garmin is cooling down after a partial sync.${retry}`;
  if (result.skipped) return result.reason || "Sync skipped; the latest cached data is shown.";
  const count = typeof result.activities === "number" ? ` ${result.activities} ${result.activities === 1 ? "activity was" : "activities were"} downloaded.` : "";
  if (result.partial && result.warnings?.includes("weather_backfill") && result.progress?.coreComplete) {
    const pending = result.progress.weatherRemaining;
    return `Garmin data is saved. Run-time weather is still being filled in${typeof pending === "number" ? ` for ${pending} activities` : ""}.${retry}`;
  }
  if (result.partial) return `Sync partially completed; some Garmin data is not available yet.${count}${retry}`;
  if (result.activities === 0) return "Nothing new from Garmin yet. Sync your watch in Garmin Connect, then try again.";
  return `Sync complete.${count}`;
}

const SYNC_STALE_MS = 3 * 60 * 60 * 1000;

/** The header's short line: "Synced just now", "Synced 12m ago", "Synced 3h ago", "Synced yesterday", "Synced 3d ago". Stale after three hours. */
export function syncedLabel(lastSyncAt: string | null | undefined, now = Date.now()): { text: string; stale: boolean } {
  const at = lastSyncAt ? Date.parse(lastSyncAt) : NaN;
  if (!Number.isFinite(at)) return { text: "Not synced yet", stale: true };
  const age = Math.max(0, now - at);
  const stale = age > SYNC_STALE_MS;
  const minutes = Math.floor(age / 60_000);
  if (minutes < 2) return { text: "Synced just now", stale };
  if (minutes < 60) return { text: `Synced ${minutes}m ago`, stale };
  const hours = Math.floor(minutes / 60);
  const midnight = (value: number) => { const day = new Date(value); day.setHours(0, 0, 0, 0); return day.getTime(); };
  const days = Math.round((midnight(now) - midnight(at)) / 86_400_000);
  if (hours < 12 || days < 1) return { text: `Synced ${hours}h ago`, stale };
  return { text: days === 1 ? "Synced yesterday" : `Synced ${days}d ago`, stale };
}
