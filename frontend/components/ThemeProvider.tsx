"use client";

import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import { applyTheme, readThemePreference, resolveTheme, saveThemePreference, themePreference, THEME_MEDIA_QUERY, THEME_STORAGE_KEY, type Theme, type ThemePreference } from "@/lib/theme";

type ThemeState = {
  theme: Theme;
  preference: ThemePreference;
  saved: boolean;
  ready: boolean;
  choose: (preference: ThemePreference) => void;
};
const ThemeContext = createContext<ThemeState | null>(null);

export function ThemeProvider({ children }: { children: React.ReactNode }) {
  const [theme, setTheme] = useState<Theme>("dark");
  const [preference, setPreference] = useState<ThemePreference>("system");
  const [saved, setSaved] = useState(true);
  const [ready, setReady] = useState(false);
  const preferenceRef = useRef<ThemePreference>("system");
  const mediaRef = useRef<MediaQueryList | null>(null);

  const update = useCallback((next: ThemePreference) => {
    preferenceRef.current = next;
    setPreference(next);
    const resolved = resolveTheme(next, mediaRef.current?.matches ?? false);
    setTheme(resolved);
    applyTheme(resolved);
  }, []);

  useEffect(() => {
    try { mediaRef.current = window.matchMedia(THEME_MEDIA_QUERY); } catch { /* Fall back to dark without blocking the app. */ }
    update(readThemePreference());
    setReady(true);
    const media = mediaRef.current;
    const onSystemChange = () => { if (preferenceRef.current === "system") update("system"); };
    const onStorage = (event: StorageEvent) => {
      // A different tab can reset the choice to the device default, including clear().
      if (event.key !== THEME_STORAGE_KEY && event.key !== null) return;
      try { if (event.storageArea && event.storageArea !== window.localStorage) return; } catch { return; }
      update(themePreference(event.newValue));
      setSaved(true);
    };
    media?.addEventListener?.("change", onSystemChange);
    window.addEventListener("storage", onStorage);
    return () => {
      media?.removeEventListener?.("change", onSystemChange);
      window.removeEventListener("storage", onStorage);
    };
  }, [update]);

  const choose = useCallback((next: ThemePreference) => {
    update(next);
    setSaved(saveThemePreference(next));
  }, [update]);

  return <ThemeContext.Provider value={{ theme, preference, saved, ready, choose }}>{children}</ThemeContext.Provider>;
}

export function useTheme() {
  const value = useContext(ThemeContext);
  if (!value) throw new Error("Theme controls must be inside ThemeProvider.");
  return value;
}
