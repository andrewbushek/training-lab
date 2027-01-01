export type FirebaseUser = {
  uid?: string;
  email: string | null;
  getIdToken: (forceRefresh?: boolean) => Promise<string>;
};

export type FirebaseAuth = {
  currentUser: FirebaseUser | null;
  onAuthStateChanged: (callback: (user: FirebaseUser | null) => void, error?: (error: unknown) => void) => () => void;
  getRedirectResult: () => Promise<{ user: FirebaseUser | null } | null>;
  signInWithPopup: (provider: unknown) => Promise<unknown>;
  signInWithRedirect: (provider: unknown) => Promise<void>;
  signOut: () => Promise<void>;
};

export function authErrorCode(error: unknown): string {
  return typeof error === "object" && error !== null && "code" in error
    ? String(error.code) : "";
}

export function authMessage(error: unknown): string {
  switch (authErrorCode(error)) {
    case "auth/popup-blocked":
    case "auth/operation-not-supported-in-this-environment":
      return "This browser could not open Google sign-in. Try the sign-in link below in Safari or your usual browser.";
    case "auth/popup-closed-by-user":
    case "auth/cancelled-popup-request":
      return "Sign-in was closed. You can try again when you are ready.";
    case "auth/web-storage-unsupported":
    case "auth/missing-initial-state":
      return "This browser could not save the sign-in session. Open the link below in regular Safari or your usual browser, then sign in there.";
    case "auth/network-request-failed":
      return "Google sign-in could not connect. Check your connection and try again.";
    case "auth/timeout":
      return "Google sign-in is taking too long. Close any sign-in window, then try again.";
    default:
      return "Google sign-in could not finish. Try again, or open the sign-in link in your usual browser.";
  }
}

// Observe first, without waiting for persistence or redirect helper requests.
// A deadline only changes the UI. The observer stays alive and can recover if
// Firebase finishes late; a timeout never means the user is signed out.
export function observeAuth(auth: FirebaseAuth, callbacks: {
  user: (user: FirebaseUser | null) => void;
  error: (error: unknown) => void;
  timeout: () => void;
}, timeoutMs = 12000): () => void {
  let active = true;
  const timer = setTimeout(() => { if (active) callbacks.timeout(); }, timeoutMs);
  let unsubscribe: () => void;
  try {
    unsubscribe = auth.onAuthStateChanged((user) => {
      if (!active) return;
      clearTimeout(timer);
      callbacks.user(user);
    }, (error) => {
      if (!active) return;
      clearTimeout(timer);
      callbacks.error(error);
    });
  } catch (error) {
    clearTimeout(timer);
    throw error;
  }
  return () => { active = false; clearTimeout(timer); unsubscribe(); };
}

export function isMobileBrowser(userAgent: string, maxTouchPoints = 0): boolean {
  return /Android|iPhone|iPad|iPod/i.test(userAgent) || (/Macintosh/i.test(userAgent) && maxTouchPoints > 1);
}

export function isInstalledApp(navigatorStandalone: boolean | undefined, displayModeStandalone = false): boolean {
  return navigatorStandalone === true || displayModeStandalone;
}

export function sameOriginAuth(authDomain: string, url: URL): boolean {
  return url.protocol === "https:" && url.hostname === authDomain && url.port === "";
}

// Only the project's existing Hosting URL is a valid sign-in handoff. Do not
// accept a return URL from query parameters or carry arbitrary query values.
export function canonicalAppUrl(projectId: string, authDomain: string, current: URL): string | null {
  const host = `${projectId}.firebaseapp.com`;
  if (!projectId || authDomain !== host) return null;
  const target = new URL(`https://${host}/`);
  const routes = /^\/(?:activities|activity|coach|fitness|load|notes|plan|recovery|settings)?\/?$/;
  if (routes.test(current.pathname)) target.pathname = current.pathname;
  if (/^\/activity\/?$/.test(target.pathname)) {
    const id = current.searchParams.get("id");
    if (id && /^[a-zA-Z0-9_-]{1,128}$/.test(id)) target.searchParams.set("id", id);
  }
  return target.href;
}

export function googleSignIn(auth: FirebaseAuth, redirect: boolean): Promise<unknown> {
  // Persistence is configured at initialization. Invoke the popup directly in
  // the click handler rather than losing user activation across an async wait.
  return redirect ? auth.signInWithRedirect(undefined) : auth.signInWithPopup(undefined);
}

export function withAuthDeadline<T>(operation: Promise<T>, timeoutMs = 15000): Promise<T> {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(Object.assign(new Error("Sign-in did not respond."), { code: "auth/timeout" })), timeoutMs);
    operation.then((value) => { clearTimeout(timer); resolve(value); }, (error) => { clearTimeout(timer); reject(error); });
  });
}
