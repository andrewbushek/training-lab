"use client";

import { useEffect } from "react";
import { Logo } from "@/components/Logo";

const RELOAD_KEY = "training-lab-chunk-reload-at";

export default function AppError({ error, reset }: { error: Error & { digest?: string }; reset: () => void }) {
  const chunkError = error.name === "ChunkLoadError" || /loading (?:css )?chunk [^ ]+ failed|chunkloaderror/i.test(error.message);

  useEffect(() => {
    if (!chunkError) return;
    try {
      const now = Date.now();
      const previous = Number(sessionStorage.getItem(RELOAD_KEY) || 0);
      if (now - previous < 60_000) return;
      sessionStorage.setItem(RELOAD_KEY, String(now));
      window.location.reload();
    } catch {
      // Without session storage, do not risk an automatic reload loop.
    }
  }, [chunkError]);

  return (
    <main className="auth-screen">
      <section className="auth-card">
        <p className="auth-mark"><Logo />Training Lab</p>
        <h1>Could not load this page</h1>
        <p className="quiet">{chunkError ? "An update may have interrupted loading. Reload to try again." : "Please try again."}</p>
        <button className="btn" type="button" onClick={chunkError ? () => window.location.reload() : reset}>
          {chunkError ? "Reload page" : "Try again"}
        </button>
      </section>
    </main>
  );
}
