// Web push helpers. Pure functions take what they need as arguments so they
// can be tested without a browser.

/** The server's public key arrives as base64url text; the browser wants bytes. */
export function base64UrlToBytes(value: string): Uint8Array {
  const base64 = value.trim().replace(/-/g, "+").replace(/_/g, "/");
  const raw = atob(base64 + "=".repeat((4 - (base64.length % 4)) % 4));
  const bytes = new Uint8Array(raw.length);
  for (let i = 0; i < raw.length; i++) bytes[i] = raw.charCodeAt(i);
  return bytes;
}

export type PushSupport = "ok" | "needs-install" | "unsupported";

/**
 * Whether this browser can receive notifications. An iPhone or iPad only offers
 * push to a web app that was added to the home screen.
 */
export function pushSupport(env: { serviceWorker: boolean; pushManager: boolean; notification: boolean; userAgent: string; touchMac: boolean; standalone: boolean }): PushSupport {
  if (env.serviceWorker && env.pushManager && env.notification) return "ok";
  const ios = /iPad|iPhone|iPod/.test(env.userAgent) || env.touchMac;
  return ios && !env.standalone ? "needs-install" : "unsupported";
}
