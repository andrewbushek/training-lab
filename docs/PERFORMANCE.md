# Faster loading and deliberate refresh

## Loading

- Reuse up to 24 authenticated response snapshots in memory across navigation. Concurrent requests for the same resource are deduplicated.
- Snapshots under one minute old can render without repeating the request. Older snapshots remain visible while an authenticated, `no-store` request refreshes them.
- The UI shows snapshot time, refresh status and a warning when a refresh fails. A manual Garmin sync invalidates all snapshots, including routes that are not mounted. Mutations also invalidate the cache.
- Photos load through the signed-in API and stay in page memory. Small thumbnails use the small size, under 30 KB each; the wide pictures on Today use the full one, each only as its card nears the screen. Map code and map squares load only once a route is on screen.
- Detailed sample activity routes/charts are split into an activity-only bundle instead of loading on every page. `app.export_catalog` maintains both generated JSON files.
- Settings form hydration now waits for server data and preserves dirty drafts instead of leaving sample preferences in the form. Writes are blocked while only bundled sample data is available.

## Device storage and privacy

Persistent browser storage is **off by default**. Settings offers “Remember training snapshots on this device” with a shared-device warning and removal control. The streets behind a route come from one outside service, OpenFreeMap; [PHOTOS.md](PHOTOS.md) says what it can see.

The application cache is separate from HTTP caches and the service worker. API requests retain `cache: no-store`; backend responses remain `no-store, private`; the service worker remains static-assets-only.

- Storage is scoped by API origin and Firebase UID, with a schema version, 24-hour expiry, 24-entry maximum and 2 MB encoded-size limit. Expired/invalid entries are purged on the next authorized restore. Closed browsers cannot delete storage on a timer.
- Only overview routes are persisted: Today, activities list, load, fitness and recovery. Plans (which may contain forecast location labels), private profiles/notes, Coach responses, attachments, settings and detailed activity routes remain out of durable snapshots.
- Start points, and the photo areas on Today, are removed before a snapshot is saved. Photos are never stored. Map squares never enter a snapshot, though the browser's own cache may keep them, as with any website.
- Every new page session checks the protected `/api/session` endpoint before persisted data is released. That endpoint executes the existing revoked-token, Google-provider and exact-email allowlist guard without fetching the full training history.
- A successful ordinary data response also proves authorization for that session. Firebase identity alone never unlocks a stored response.
- Sign-out, auth denial and account changes clear device snapshots and memory. Generation/owner checks discard late requests so they cannot resurrect cleared or another account's data.
- This is not encrypted storage and not offline sign-in. An unlocked, still-signed-in browser can show private data. Use only on a personal device; signing out removes snapshots and their opt-in.
- Clearing site data or private-browser quota restrictions fall back to memory/network. No token, password, media blob or secret is stored by the snapshot cache.

Deploy backend and regenerated gateway route before the frontend. If `/session` is unavailable, persisted data stays hidden. Never bypass authorization to improve perceived load time.

## Refresh and navigation

Refresh lives in More on desktop and phone. Touch users can pull down from the top of a page. Gestures exclude inputs, buttons, links, nested scrolling, horizontal swipes, multi-touch and active recording. The shared refresh operation prevents duplicates, retains the visible page and announces status. The More dialog has native focus containment and Escape/close behavior. Phone navigation has visible labels; Coach uses a microphone.

## Verification checklist

Run the backend, frontend and Coach unit suites, the TypeScript check, gateway
consistency check and production static build before releasing. Test both empty
and synthetic populated profiles without using private training data.

Check cached navigation, request deduplication, expiry, stale refresh, mutation
invalidation, signed-out and rejected identities, simultaneous account changes,
More focus recovery, pull gestures, voice recording interactions and device
storage opt-out. Browser mocks do not replace real touch/device checks.

Compare equivalent production builds and measure initial JavaScript size and
real navigation timing. Bundle size alone is not a network-latency measurement.
Use reviewed environment inputs for the deployable build; never publish a build
made with synthetic QA configuration. Keep environment-specific results and
release identifiers outside this reusable source guide.
