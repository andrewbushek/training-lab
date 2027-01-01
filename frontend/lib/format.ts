const MILE = 1609.344;

export function miles(meters?: number | null, digits = 1): string {
  if (meters == null) return "--";
  return (meters / MILE).toFixed(digits);
}

export function km(meters?: number | null, digits = 1): string {
  if (meters == null) return "--";
  return (meters / 1000).toFixed(digits);
}

export function clock(seconds?: number | null): string {
  if (seconds == null || seconds <= 0) return "--:--:--";
  const total = Math.round(seconds);
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  return `${h}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
}

export function paceMi(secPerKm?: number | null): string {
  if (!secPerKm || secPerKm <= 0) return "--";
  const sec = Math.round(secPerKm * 1.609344);
  const m = Math.floor(sec / 60);
  const s = sec % 60;
  return `${m}:${String(s).padStart(2, "0")}`;
}

export function paceKm(secPerKm?: number | null): string {
  if (!secPerKm || secPerKm <= 0) return "--";
  const sec = Math.round(secPerKm);
  const m = Math.floor(sec / 60);
  const s = sec % 60;
  return `${m}:${String(s).padStart(2, "0")}`;
}

export function hours(seconds?: number | null): string {
  if (seconds == null) return "--";
  const h = Math.floor(seconds / 3600);
  const m = Math.round((seconds % 3600) / 60);
  return `${h}h ${String(m).padStart(2, "0")}m`;
}

export function longDate(iso: string): string {
  const date = new Date(`${iso}T00:00:00`);
  return date.toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric" });
}

export function shortDate(iso: string): string {
  const date = new Date(`${iso}T00:00:00`);
  return date.toLocaleDateString("en-GB", { day: "numeric", month: "short" });
}

/** Sun 18 Apr 2027 */
export function dayWithYear(iso: string): string {
  const day = iso.slice(0, 10);
  return `${weekdayShort(day)} ${shortDate(day)} ${day.slice(0, 4)}`;
}

export function weekdayShort(iso: string): string {
  const date = new Date(`${iso}T00:00:00`);
  return date.toLocaleDateString("en-GB", { weekday: "short" });
}

export function signed(value?: number | null, digits = 0): string {
  if (value == null || Number.isNaN(value)) return "--";
  const shown = value.toFixed(digits);
  return value > 0 ? `+${shown}` : shown;
}

export function gap(seconds: number | null, label: string): string {
  if (seconds == null) return `No read against ${label}`;
  const abs = clock(Math.abs(seconds)).replace(/^0:/, "");
  if (seconds > 0) return `${abs} behind ${label}`;
  if (seconds < 0) return `${abs} under ${label}`;
  return `Level with ${label}`;
}

export function mph(meters?: number | null, seconds?: number | null): string {
  if (!meters || !seconds) return "--";
  const speed = meters / MILE / (seconds / 3600);
  return speed.toFixed(1);
}

export function feet(meters?: number | null): string {
  if (meters == null) return "--";
  return Math.round(meters * 3.28084).toString();
}

export function liters(ml?: number | null): string {
  if (ml == null) return "--";
  return (ml / 1000).toFixed(1);
}

const EFFECTS: Record<string, string> = { aerobic_base: "Base", lactate_threshold: "Threshold", vo2max: "VO2 max", anaerobic_capacity: "Anaerobic" };
/** What a session trained, from Garmin's own label: "AEROBIC_BASE" is "Base". */
export function effectLabel(label?: string | null): string | undefined {
  const key = (label || "").toLowerCase();
  if (!key || key === "unknown") return undefined;
  return EFFECTS[key] || key[0].toUpperCase() + key.slice(1).replaceAll("_", " ");
}

export function sportLabel(sport: string): string {
  if (["strength_training", "strength", "weight_training"].includes(sport)) return "Lifting";
  if (sport === "running") return "Running";
  if (sport === "cycling") return "Cycling";
  if (sport === "swimming") return "Swimming";
  if (sport === "rest") return "Rest";
  return sport ? sport.replaceAll("_", " ").replace(/\b\w/g, c => c.toUpperCase()) : "Other";
}
