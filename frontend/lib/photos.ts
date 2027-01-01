"use client";

import { useEffect, useState } from "react";
import { authenticatedFetch } from "@/lib/api";
import type { AreaPhoto } from "@/lib/types";

const loaded = new Map<string, Promise<string>>();

/** The photos show where the athlete trains, so they sit behind sign-in and a plain <img> cannot fetch them. */
function loadPhoto(path: string): Promise<string> {
  const kept = loaded.get(path);
  if (kept) return kept;
  const picture = authenticatedFetch(path).then(async (response) => {
    if (!response.ok) throw new Error("No photo");
    return URL.createObjectURL(await response.blob());
  });
  loaded.set(path, picture);
  picture.catch(() => loaded.delete(path));
  return picture;
}

/** The photo's address once it is here, undefined while it loads, null when there is none to show. */
export function usePhoto(photo: AreaPhoto | null | undefined, small = false): string | null | undefined {
  const path = photo ? `/photos/${encodeURIComponent(photo.id)}${small ? "?small=true" : ""}` : "";
  const [result, setResult] = useState<{ path: string; src: string | null }>();
  useEffect(() => {
    if (!path) return;
    let current = true;
    const show = (src: string | null) => { if (current) setResult({ path, src }); };
    loadPhoto(path).then(show, () => show(null));
    return () => { current = false; };
  }, [path]);
  return !path ? null : result?.path === path ? result.src : undefined;
}
