// App-managed snapshots are deliberately separate from HTTP/Service Worker caches.
// Durable storage is opt-in and never grants authorization to render a record.
export const SNAPSHOT_PREFIX = "training-lab-snapshots-v1:";
export const SNAPSHOT_MAX_AGE = 24 * 60 * 60 * 1000;
export const SNAPSHOT_FRESH_AGE = 60 * 1000;
const MAX_BYTES = 2_000_000;
const MAX_ENTRIES = 24;
const VERSION = 1;
export type Snapshot = { savedAt: number; data: unknown };
type StorageLike = Pick<Storage, "getItem" | "setItem" | "removeItem" | "key" | "length">;
// No notes, Coach replies, media, settings, profiles, location-bearing plans or detailed activity routes
// are written to disk. Those can still be reused in memory during a session.
const PERSISTABLE = /^\/(today|activities|load|fitness|recovery)(\?(?:(?:days=\d+|sport=[a-z]+|clientTimezone=[A-Za-z0-9_%+./-]+|clientDay=[0-9%/-]+)(&|$))+)?$/;
// Lists carry where each run started, for its map, and the area the athlete trains in. Both stay in memory.
// A race's own scene is only the city in its name, so that one may stay.
const LOCATIONS = new Set(["startLat", "startLon", "trainingScene"]);
const forDisk = (value: unknown) => JSON.stringify(value, function (this: object, key, item) {
  return LOCATIONS.has(key) || (key === "scene" && "startLat" in this) ? undefined : item;
});

export function createSnapshotCache(storage: () => StorageLike | undefined, scope: string, now = Date.now) {
  let identity = "", authorized = false, generation = 0;
  let memory = new Map<string, Snapshot>();
  const key = () => SNAPSHOT_PREFIX + encodeURIComponent(scope) + ":" + encodeURIComponent(identity);
  function removeDisk() {
    try {
      const store = storage();
      if (!store) return;
      const keys: string[] = [];
      for (let i = 0; i < store.length; i++) { const name = store.key(i); if (name?.startsWith(SNAPSHOT_PREFIX)) keys.push(name); }
      keys.forEach(name => store.removeItem(name));
    } catch { /* Storage disabled: memory remains usable. */ }
  }
  function disk(): { version: number; enabled: true; entries: Record<string, Snapshot> } | undefined {
    if (!identity) return;
    try {
      const value = storage()?.getItem(key());
      if (!value) return;
      if (value.length > MAX_BYTES) { storage()?.removeItem(key()); return; }
      const parsed = JSON.parse(value);
      if (parsed.version !== VERSION || parsed.enabled !== true || !parsed.entries || typeof parsed.entries !== "object" || Array.isArray(parsed.entries)) {
        storage()?.removeItem(key()); return;
      }
      return parsed;
    } catch { return; }
  }
  function valid(item: Snapshot | undefined) {
    return item && typeof item.savedAt === "number" && Number.isFinite(item.savedAt) && item.savedAt <= now() && now() - item.savedAt < SNAPSHOT_MAX_AGE && item.data != null;
  }
  function persist() {
    const entries: Record<string, Snapshot> = {};
    [...memory].filter(([path, item]) => PERSISTABLE.test(path) && valid(item)).sort((a, b) => b[1].savedAt - a[1].savedAt).slice(0, MAX_ENTRIES).forEach(([path, item]) => {
      entries[path] = item;
      if (forDisk(entries).length > MAX_BYTES - 100) delete entries[path];
    });
    try { storage()?.setItem(key(), forDisk({ version: VERSION, enabled: true, entries })); } catch { /* Quota/private mode: do not break the page. */ }
  }
  return {
    setIdentity(uid: string) {
      if (!uid) { removeDisk(); memory.clear(); authorized = false; generation++; identity = ""; return; }
      if (uid === identity) return;
      // An initial login may restore its own opted-in snapshots. An account
      // switch or sign-out removes all prior-device snapshots before rendering.
      if (identity || !uid) removeDisk();
      identity = uid; authorized = false; generation++; memory = new Map();
      try {
        const store = storage();
        const others: string[] = [];
        if (store) for (let i = 0; i < store.length; i++) { const name = store.key(i); if (name?.startsWith(SNAPSHOT_PREFIX) && name !== key()) others.push(name); }
        others.forEach(name => store?.removeItem(name));
      } catch {}
    },
    identity: () => identity,
    generation: () => generation,
    authorized: () => authorized,
    authorize(uid: string, expectedGeneration: number) {
      if (!uid || uid !== identity || generation !== expectedGeneration) return false;
      authorized = true;
      const stored = disk();
      if (stored) {
        for (const [path, item] of Object.entries(stored.entries).slice(0, MAX_ENTRIES)) {
          if (PERSISTABLE.test(path) && valid(item) && (!memory.has(path) || memory.get(path)!.savedAt < item.savedAt)) memory.set(path, item);
        }
        persist(); // Purge expired and invalid persisted entries on restore.
      }
      return true;
    },
    enabled: () => Boolean(disk()),
    setEnabled(enabled: boolean) {
      if (!identity || !authorized) return false;
      if (!enabled) { try { storage()?.removeItem(key()); } catch {} return true; }
      persist();
      return Boolean(disk());
    },
    read(path: string): Snapshot | undefined {
      if (!authorized || !identity) return;
      const item = memory.get(path);
      if (!valid(item)) { memory.delete(path); return; }
      return item;
    },
    write(path: string, data: unknown, uid: string, expectedGeneration: number) {
      if (!authorized || uid !== identity || expectedGeneration !== generation) return;
      const item = { data, savedAt: now() };
      memory.delete(path); memory.set(path, item);
      while (memory.size > MAX_ENTRIES) memory.delete(memory.keys().next().value!);
      if (disk()) persist();
      return item;
    },
    invalidate() {
      const enabled = Boolean(disk());
      memory.clear(); generation++;
      if (enabled) persist();
    },
    clear() {
      removeDisk(); memory.clear(); authorized = false; generation++;
    },
  };
}

export const snapshotCache = createSnapshotCache(() => {
  try { return typeof window === "undefined" ? undefined : window.localStorage; } catch { return; }
}, process.env.NEXT_PUBLIC_API_BASE || "same-origin");
