"use client";

import { useId } from "react";
import { useTheme } from "@/components/ThemeProvider";
import type { ThemePreference } from "@/lib/theme";

export function ThemeSwitch() {
  const { theme, ready, choose, saved } = useTheme();
  const hintId = useId();
  return <>
    <button type="button" className="theme-switch" role="switch" aria-checked={theme === "light"} aria-label="Light mode" aria-describedby={!saved ? hintId : undefined} disabled={!ready} title={theme === "light" ? "Switch to dark mode" : "Switch to light mode"} onClick={() => choose(theme === "light" ? "dark" : "light")}>
      <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" aria-hidden="true">
        {theme === "light" ? <><circle cx="12" cy="12" r="4" /><path d="M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.4 1.4m11.2 11.2L19 19M5 19l1.4-1.4M17.6 6.4 19 5" /></> : <path d="M20.5 13.3A8.7 8.7 0 0 1 10.7 3.5a8.7 8.7 0 1 0 9.8 9.8Z" />}
      </svg>
      <span>{theme === "light" ? "Light" : "Dark"}</span>
    </button>
    {!saved ? <span className="sr-only" id={hintId} role="status">Appearance changed for this visit. This browser could not save your choice.</span> : null}
  </>;
}

export function ThemeSettings() {
  const { theme, preference, ready, choose, saved } = useTheme();
  const name = useId();
  return <fieldset className="theme-settings" disabled={!ready}>
    <legend>Appearance</legend>
    <div className="theme-options">
      {([['system', 'Device'], ['light', 'Light'], ['dark', 'Dark']] as const).map(([value, label]) => <label key={value} className={preference === value ? "selected" : undefined}>
        <input type="radio" name={name} value={value} checked={preference === value} onChange={() => choose(value as ThemePreference)} />{label}
      </label>)}
    </div>
    <p className="more-hint" role="status">{!saved ? "Changed for this visit. Your browser could not save this preference." : preference === "system" ? `Following your device: ${theme} mode.` : "Saved on this browser. Choose Device to follow its appearance."}</p>
  </fieldset>;
}
