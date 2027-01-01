import { getApps, initializeApp } from "firebase/app";
import {
  browserLocalPersistence,
  browserPopupRedirectResolver,
  getAuth,
  getRedirectResult,
  GoogleAuthProvider,
  indexedDBLocalPersistence,
  initializeAuth,
  onAuthStateChanged,
  signInWithPopup,
  signInWithRedirect,
  signOut,
} from "firebase/auth";
import { authErrorCode, type FirebaseAuth } from "./auth";

export function createFirebaseClient(config: Record<string, string>, installed: boolean, recoverRedirect = false) {
  const app = getApps().find((candidate) => candidate.name === "[DEFAULT]") || initializeApp(config);
  let nativeAuth;
  try {
    nativeAuth = initializeAuth(app, {
      // Keep Firebase's existing durable stores and migration behavior. Session
      // restoration never copies credentials into application-owned storage.
      persistence: [indexedDBLocalPersistence, browserLocalPersistence],
      // A popup-only Home Screen app does not need an external auth iframe at
      // startup. Resolve it only for an explicit sign-in. Browser redirects
      // retain their resolver so an in-flight redirect can finish normally.
      ...(installed && !recoverRedirect ? {} : { popupRedirectResolver: browserPopupRedirectResolver }),
    });
  } catch (error) {
    if (authErrorCode(error) !== "auth/already-initialized") throw error;
    nativeAuth = getAuth(app);
  }
  const auth: FirebaseAuth = {
    get currentUser() { return nativeAuth.currentUser; },
    onAuthStateChanged: (next, error) => onAuthStateChanged(nativeAuth, next, error),
    getRedirectResult: () => getRedirectResult(nativeAuth, browserPopupRedirectResolver),
    signInWithPopup: () => signInWithPopup(nativeAuth, new GoogleAuthProvider(), browserPopupRedirectResolver),
    signInWithRedirect: () => signInWithRedirect(nativeAuth, new GoogleAuthProvider(), browserPopupRedirectResolver),
    signOut: () => signOut(nativeAuth),
  };
  return auth;
}
