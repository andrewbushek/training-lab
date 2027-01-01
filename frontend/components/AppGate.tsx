"use client";

import { Fragment, useEffect, useState } from "react";
import { AuthGate } from "@/components/AuthGate";
import type { FirebaseAuth } from "@/lib/auth";
import { snapshotCache } from "@/lib/snapshot-cache";

// On your own computer only: no sign-in, with the sample or your own data.
// NODE_ENV is fixed when the app is built, so a production build always uses
// the real sign-in gate regardless of any environment variable.
const LOCAL_PREVIEW = process.env.NODE_ENV === "development" && process.env.NEXT_PUBLIC_LOCAL_PREVIEW === "1";

function LocalPreview({ children }: { children: React.ReactNode }) {
  const [ready, setReady] = useState(false);
  useEffect(() => {
    if (!["localhost", "127.0.0.1"].includes(window.location.hostname)) return;
    window.__trainingLabAuth = { currentUser: { uid: "local-preview", getIdToken: async () => "local-preview" } } as unknown as FirebaseAuth;
    snapshotCache.setIdentity("local-preview");
    setReady(true);
  }, []);
  return ready ? <Fragment>{children}</Fragment> : null;
}

export function AppGate({ children }: { children: React.ReactNode }) {
  return LOCAL_PREVIEW ? <LocalPreview>{children}</LocalPreview> : <AuthGate>{children}</AuthGate>;
}
