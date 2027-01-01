"use client";

import { Fragment, useEffect, useRef, useState } from "react";
import { authErrorCode, authMessage, canonicalAppUrl, googleSignIn, isInstalledApp, isMobileBrowser, observeAuth, sameOriginAuth, withAuthDeadline, type FirebaseAuth } from "@/lib/auth";
import { createFirebaseClient } from "@/lib/firebase-client";
import { Logo } from "@/components/Logo";
import "./auth.css";
import { snapshotCache } from "@/lib/snapshot-cache";

declare global {
  interface Window {
    __trainingLabAuth?: FirebaseAuth;
  }
}

const CONFIG = {
  apiKey: process.env.NEXT_PUBLIC_FIREBASE_API_KEY || "",
  authDomain: process.env.NEXT_PUBLIC_FIREBASE_AUTH_DOMAIN || "",
  projectId: process.env.NEXT_PUBLIC_FIREBASE_PROJECT_ID || "",
};

let client: FirebaseAuth | undefined;
let redirectRecovery = false;
const RECOVERY_KEY = "training-lab-redirect-recovery";

function loadAuth(): FirebaseAuth {
  if (!client) {
    try { redirectRecovery = sessionStorage.getItem(RECOVERY_KEY) === "1"; } catch { /* Storage may be unavailable. */ }
    client = createFirebaseClient(CONFIG, runningAsInstalledApp(), redirectRecovery);
  }
  window.__trainingLabAuth = client;
  return client;
}

function runningAsInstalledApp() {
  return isInstalledApp(
    (navigator as Navigator & { standalone?: boolean }).standalone,
    window.matchMedia?.("(display-mode: standalone)").matches ?? false,
  );
}

async function clearPrivateCaches() {
  snapshotCache.clear();
  if (!("caches" in window)) return;
  const names = await caches.keys();
  await Promise.all(names.filter((name) => name.startsWith("training-lab-")).map((name) => caches.delete(name)));
}

export function AuthGate({ children }: { children: React.ReactNode }) {
  const configured = Boolean(CONFIG.apiKey && CONFIG.authDomain && CONFIG.projectId);
  const [state, setState] = useState<"loading" | "signing-in" | "signed-out" | "signed-in" | "error" | "expired" | "forbidden">(
    configured ? "loading" : "error",
  );
  const [message, setMessage] = useState(
    configured ? "" : "Google sign-in is not configured for this build.",
  );
  const [email, setEmail] = useState("");
  const [identity, setIdentity] = useState("");
  const [browserLink, setBrowserLink] = useState("");
  const [sameAuthHost, setSameAuthHost] = useState(false);
  const [installedApp, setInstalledApp] = useState(false);
  const [popupFallback, setPopupFallback] = useState(false);
  const [copied, setCopied] = useState(false);
  const [checkAttempt, setCheckAttempt] = useState(0);
  const action = useRef(0);

  useEffect(() => {
    if (!configured) return;
    let unsubscribe: (() => void) | undefined;
    let live = true;
    const current = new URL(window.location.href);
    setBrowserLink(canonicalAppUrl(CONFIG.projectId, CONFIG.authDomain, current) || current.origin + current.pathname);
    setSameAuthHost(sameOriginAuth(CONFIG.authDomain, current));
    setInstalledApp(runningAsInstalledApp());
    try {
      const auth = loadAuth();
      unsubscribe = observeAuth(auth, {
        user: (user) => {
          if (!live) return;
          action.current++;
          // Only a stable provider UID may address persistent device snapshots.
          snapshotCache.setIdentity(user?.uid || "");
          setIdentity(user?.uid || user?.email || "");
          setEmail(user?.email || "");
          setMessage("");
          setState(user ? "signed-in" : "signed-out");
        },
        error: () => {
          if (!live) return;
          setMessage("Your saved session could not be checked. Retry the check or reload the app. Your saved sign-in has not been cleared.");
          setState("error");
        },
        timeout: () => {
          if (!live) return;
          setMessage("Your saved session is taking too long to respond. Retry the check or reload the app. Your saved sign-in has not been cleared.");
          setState("error");
        },
      });
      // Popup-only Home Screen startup has no redirect result to consume.
      // Browser redirects remain supported, but never block the state observer.
      if (!runningAsInstalledApp() || redirectRecovery) auth.getRedirectResult()
        .then((result) => { if (result?.user) { try { sessionStorage.removeItem(RECOVERY_KEY); } catch { /* No credential data is stored here. */ } } })
        .catch((error) => { if (live && !auth.currentUser) setMessage(authMessage(error)); });
    } catch {
      setMessage("Secure sign-in could not start. Retry the check or reload the app.");
      setState("error");
    }
    const rejected = (event: Event) => {
      action.current++;
      const forbidden = (event as CustomEvent<{ status: number }>).detail?.status === 403;
      setMessage(forbidden
        ? "This Google account is not allowed to access this lab. Use the allowed Google account."
        : "Your saved session could not be verified. Retry it when you are connected, or sign in again.");
      setState(forbidden ? "forbidden" : "expired");
      clearPrivateCaches().catch(() => {});
    };
    const requestedSignOut = () => { signOut().catch(() => {}); };
    window.addEventListener("training-lab-auth-error", rejected);
    window.addEventListener("training-lab-sign-out", requestedSignOut);
    return () => {
      live = false;
      action.current++;
      unsubscribe?.();
      window.removeEventListener("training-lab-auth-error", rejected);
      window.removeEventListener("training-lab-sign-out", requestedSignOut);
    };
  }, [configured, checkAttempt]);

  async function signIn(forceRedirect = false) {
    const attempt = ++action.current;
    setState("signing-in");
    setMessage("");
    try {
      const auth = loadAuth();
      const current = new URL(window.location.href);
      const mobile = isMobileBrowser(navigator.userAgent, navigator.maxTouchPoints);
      const installed = runningAsInstalledApp();
      const canonical = canonicalAppUrl(CONFIG.projectId, CONFIG.authDomain, current);
      if (forceRedirect && (installed || !sameOriginAuth(CONFIG.authDomain, current))) throw new Error("Same-origin browser sign-in is required.");
      // A Home Screen app's scope cannot span the two Hosting origins. Moving
      // its top-level page to firebaseapp.com opens an external Safari sheet and
      // leaves the saved session outside the installed app. Firebase's popup
      // flow returns the sign-in result to this app without moving its origin.
      if (mobile && !installed && !sameOriginAuth(CONFIG.authDomain, current) && current.hostname === `${CONFIG.projectId}.web.app` && canonical) {
        window.location.assign(canonical);
        return;
      }
      await withAuthDeadline(googleSignIn(auth, forceRedirect || (mobile && !installed && sameOriginAuth(CONFIG.authDomain, current))), 90000);
      if (attempt === action.current && !auth.currentUser) {
        setMessage("Google sign-in did not return a saved session. Please try again.");
        setState("signed-out");
      } else if (attempt === action.current && auth.currentUser) {
        snapshotCache.setIdentity(auth.currentUser.uid || "");
        setIdentity(auth.currentUser.uid || auth.currentUser.email || "");
        setEmail(auth.currentUser.email || "");
        setState("signed-in");
      }
    } catch (error) {
      if (attempt !== action.current) return;
      setMessage(authMessage(error));
      setPopupFallback(["auth/popup-blocked", "auth/operation-not-supported-in-this-environment"].includes(authErrorCode(error)));
      setState("signed-out");
    }
  }

  async function signOut() {
    const attempt = ++action.current;
    // Remove private UI and snapshots before waiting for the auth SDK/network.
    setState("loading");
    snapshotCache.clear();
    try {
      const auth = loadAuth();
      await withAuthDeadline(clearPrivateCaches());
      await withAuthDeadline(auth.signOut());
      if (attempt !== action.current) return;
      setMessage("");
      setState("signed-out");
    } catch {
      if (attempt !== action.current) return;
      setMessage("Sign-out could not finish. Please try again.");
      setState("expired");
    }
  }

  async function retrySession() {
    const attempt = ++action.current;
    setState("loading");
    try {
      const auth = loadAuth();
      if (!auth.currentUser) { setState("signed-out"); return; }
      const owner = auth.currentUser;
      await withAuthDeadline(owner.getIdToken(true));
      if (attempt !== action.current || auth.currentUser !== owner) return;
      // Mounting private pages checks the saved account with the API again.
      setState("signed-in");
      setMessage("");
    } catch {
      if (attempt !== action.current) return;
      setState("expired");
      setMessage("Your saved session could not be refreshed. Check your connection or use another account.");
    }
  }

  function retryCheck() {
    setState("loading");
    setMessage("");
    setCheckAttempt((value) => value + 1);
  }

  function cancelSignIn() {
    action.current++;
    setState("signed-out");
    setMessage("If a Google sign-in window is open, close it before trying again.");
  }

  function reloadAuth() {
    // A legacy interrupted redirect may still need Firebase's startup resolver.
    // A user-requested reload enables that supported compatibility path without
    // reading, rewriting or deleting Firebase's stored credentials.
    try { sessionStorage.setItem(RECOVERY_KEY, "1"); } catch { /* Reload is still useful if storage is unavailable. */ }
    window.location.reload();
  }

  async function copyLink() {
    try {
      await navigator.clipboard.writeText(browserLink);
      setCopied(true);
    } catch {
      setMessage("Touch and hold the sign-in link, then choose Copy Link and paste it into Safari or your usual browser.");
    }
  }

  if (state !== "signed-in") {
    return (
      <main className="auth-screen">
        <section className="auth-card">
          <p className="auth-mark"><Logo />Training Lab</p>
          <h1>{state === "loading" ? "Checking your session" : state === "signing-in" ? "Complete Google sign-in" : state === "error" ? "Connection needs a retry" : state === "forbidden" ? "Account not authorized" : state === "expired" ? "Reconnect your session" : "Sign in to continue"}</h1>
          <p className="quiet">
            Training data is available only to the Google account allowed by the server.
          </p>
          {message ? <p className="auth-error" role="alert">{message}</p> : null}
          {state === "loading" ? <p className="quiet" role="status">Restoring the saved sign-in on this device…</p> : null}
          {state === "signing-in" ? <p className="quiet" role="status">Finish in the Google sign-in window. If no window appeared, go back and try again.</p> : null}
          {state !== "loading" && configured ? (
            <div className="auth-actions">
              {state === "error" ? (
                <Fragment>
                  <button type="button" className="btn" onClick={retryCheck}>Retry session check</button>
                  <button type="button" className="btn" onClick={reloadAuth}>Reload app</button>
                </Fragment>
              ) : state === "signing-in" ? (
                <button type="button" className="btn" onClick={cancelSignIn}>Back to sign-in</button>
              ) : (
                <Fragment>
              {state === "expired" ? <button type="button" className="btn" onClick={retrySession}>Retry saved session</button> : null}
              {state === "expired" || state === "forbidden" ? (
                <button type="button" className="btn" onClick={signOut}>Use another Google account</button>
              ) : <button type="button" className="btn" onClick={() => signIn()}>Continue with Google</button>}
              {popupFallback && sameAuthHost && !installedApp ? <button type="button" className="btn" onClick={() => signIn(true)}>Continue in this tab</button> : null}
                </Fragment>
              )}
            </div>
          ) : null}
          {state !== "loading" && browserLink ? (
            <div className="auth-browser-help">
              {installedApp ? (
                <p className="quiet">Training Lab saves your sign-in inside this Home Screen app. Sign in here once. Google may briefly open a sign-in window, then return you here.</p>
              ) : (
                <Fragment>
                  <p className="quiet">Training Lab saves your sign-in in this browser. On iPhone, open the link below in Safari, then use Share → Add to Home Screen with Open as Web App enabled.</p>
                  <p className="quiet">Your Home Screen app keeps its own session, so you may need to sign in once after adding it. Private and in-app browsers can forget sessions.</p>
                </Fragment>
              )}
              {!installedApp || message ? (
                <Fragment>
                  <a href={browserLink}>Open Training Lab sign-in</a>
                  <button type="button" onClick={copyLink}>{copied ? "Link copied" : "Copy link"}</button>
                </Fragment>
              ) : null}
            </div>
          ) : null}
        </section>
      </main>
    );
  }

  return <Fragment key={identity}><span className="sr-only" data-auth-email>{email}</span>{children}</Fragment>;
}
