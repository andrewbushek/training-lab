const CACHE = "training-lab-v5-static";

self.addEventListener("install", (event) => {
  event.waitUntil(self.skipWaiting());
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((names) =>
        Promise.all(
          names
            .filter((name) => name.startsWith("training-lab-") && name !== CACHE)
            .map((name) => caches.delete(name)),
        ),
      )
      .then(() => self.clients.claim()),
  );
});

self.addEventListener("fetch", (event) => {
  const request = event.request;
  const url = new URL(request.url);
  if (
    request.method !== "GET" ||
    url.origin !== self.location.origin ||
    (url.pathname === "/api" || url.pathname.startsWith("/api/"))
  ) {
    return;
  }

  // Only versioned Next assets may be served from the offline cache. HTML and
  // route payloads must revalidate so a new deployment gets a fresh bootstrap.
  if (!url.pathname.startsWith("/_next/static/")) {
    event.respondWith(fetch(request, { cache: "no-cache" }));
    return;
  }

  event.respondWith(
    fetch(request)
      .then((response) => {
        if (response.ok && response.type === "basic") {
          const copy = response.clone();
          event.waitUntil(caches.open(CACHE).then((cache) => cache.put(request, copy)));
        }
        return response;
      })
      .catch(() => caches.match(request)),
  );
});

// A notification may only open a page of this app: a path that starts with one
// "/". Anything else (another site, "//host", a backslash trick) opens Today.
function appPath(value) {
  if (typeof value !== "string" || !value.startsWith("/") || value.startsWith("//") || value.includes("\\")) return "/";
  try {
    const url = new URL(value, self.location.origin);
    return url.origin === self.location.origin ? url.pathname + url.search + url.hash : "/";
  } catch {
    return "/";
  }
}

// Every push shows a notification, even one that cannot be read. iPhone
// withdraws the subscription from an app that receives a push and stays silent.
self.addEventListener("push", (event) => {
  let data = null;
  try {
    data = event.data ? event.data.json() : null;
  } catch {
    data = null;
  }
  if (!data || typeof data !== "object") data = {};
  const title = typeof data.title === "string" && data.title.trim() ? data.title : "Training Lab";
  const body = typeof data.body === "string" ? data.body : "";
  event.waitUntil(
    self.registration.showNotification(title, {
      body,
      icon: "/icons/icon-192.png",
      badge: "/icons/icon-192.png",
      data: { url: appPath(data.url) },
    }),
  );
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const path = appPath(event.notification.data && event.notification.data.url);
  event.waitUntil(
    (async () => {
      const windows = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
      const open = windows.find((client) => {
        try {
          return new URL(client.url).origin === self.location.origin;
        } catch {
          return false;
        }
      });
      if (open) {
        try {
          const focused = (await open.focus()) || open;
          const here = new URL(focused.url);
          if (here.pathname + here.search + here.hash === path) return;
          if (typeof focused.navigate === "function") {
            await focused.navigate(path);
            return;
          }
        } catch {
          // This window cannot be focused or moved. Open a new one instead.
        }
      }
      await self.clients.openWindow(path);
    })(),
  );
});
