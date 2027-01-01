export type Theme = "light" | "dark";
export type ThemePreference = Theme | "system";
export const THEME_STORAGE_KEY = "training-lab-theme-v1";
export const THEME_MEDIA_QUERY = "(prefers-color-scheme: light)";
export const THEME_COLORS: Record<Theme, string> = { light: "#f3f3f3", dark: "#0f0f10" };

export function themePreference(value: unknown): ThemePreference {
  return value === "light" || value === "dark" ? value : "system";
}

export function resolveTheme(preference: ThemePreference, prefersLight: boolean): Theme {
  return preference === "system" ? (prefersLight ? "light" : "dark") : preference;
}

export function readThemePreference(): ThemePreference {
  try { return themePreference(window.localStorage.getItem(THEME_STORAGE_KEY)); }
  catch { return "system"; }
}

// A cosmetic preference only. Never touch authentication or training-data storage.
export function saveThemePreference(preference: ThemePreference): boolean {
  try {
    if (preference === "system") window.localStorage.removeItem(THEME_STORAGE_KEY);
    else window.localStorage.setItem(THEME_STORAGE_KEY, preference);
    return true;
  } catch { return false; }
}

export function applyTheme(theme: Theme) {
  document.documentElement.dataset.theme = theme;
  document.documentElement.style.colorScheme = theme;
  // Hydration can add a second theme-color tag; keep every copy on the current theme.
  document.querySelectorAll<HTMLMetaElement>('meta[name="theme-color"]').forEach((meta) => meta.setAttribute("content", THEME_COLORS[theme]));
}

// Runs before content paints, so a saved preference never flashes the other theme.
// Keep this self-contained and test its real browser script as well as the helpers.
export const THEME_INIT_SCRIPT = `(function(){var p='system';try{var s=localStorage.getItem('${THEME_STORAGE_KEY}');if(s==='light'||s==='dark')p=s;}catch(e){}var light=false;try{light=window.matchMedia('${THEME_MEDIA_QUERY}').matches;}catch(e){}var t=p==='system'?(light?'light':'dark'):p;var root=document.documentElement;root.dataset.theme=t;root.style.colorScheme=t;var meta=document.querySelector('meta[name="theme-color"]');if(meta)meta.setAttribute('content',t==='light'?'${THEME_COLORS.light}':'${THEME_COLORS.dark}');})();`;
