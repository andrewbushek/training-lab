// Race dates are calendar days. Count from the runner's own date on this device,
// so the countdown stays right even when Garmin has not synced for a while.
import type { RaceRow } from "@/lib/types";

export function localToday(now = new Date()): string {
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;
}

export function daysUntil(date: string, today: string): number {
  return Math.round((Date.parse(`${date.slice(0, 10)}T00:00:00Z`) - Date.parse(`${today}T00:00:00Z`)) / 86_400_000);
}

export function splitRaces(races: RaceRow[], today: string): { upcoming: RaceRow[]; past: RaceRow[] } {
  const sorted = [...races].sort((a, b) => a.date.localeCompare(b.date));
  return {
    upcoming: sorted.filter((race) => daysUntil(race.date, today) >= 0),
    past: sorted.filter((race) => daysUntil(race.date, today) < 0).reverse(),
  };
}

export function raceDistance(race: RaceRow): string {
  const near = (km: number) => Math.abs(race.distanceKm - km) < 0.15;
  if (race.sport === "triathlon") {
    const bike = race.legs?.find((leg) => leg.sport === "cycling")?.distanceKm ?? 0;
    return bike >= 175 && bike <= 185 ? "Full triathlon" : bike >= 85 && bike <= 95 ? "Half triathlon" : "Triathlon";
  }
  if (near(42.195)) return "Marathon";
  if (near(21.0975)) return "Half marathon";
  return `${Number(race.distanceKm.toFixed(1))} km`;
}

export function countdown(days: number): { figure: string; unit: string } {
  return days === 0 ? { figure: "Today", unit: "" } : { figure: String(days), unit: days === 1 ? "day" : "days" };
}

/** When an even goal pace reaches each checkpoint. Empty without a goal, and for triathlons, which show their legs. */
export function checkpoints(race: RaceRow): { label: string; km: number; seconds: number }[] {
  const { distanceKm: total, goalSeconds: goal } = race;
  if (race.sport === "triathlon" || !goal || !(total > 0)) return [];
  const marks = total > 35 ? [10, 21.0975, 30] : total > 16 ? [5, 10, 15] : total > 6 ? [5] : [];
  return [...marks, total].map((km) => ({ km, seconds: Math.round((goal * km) / total), label: km === total ? "Finish" : km === 21.0975 ? "Half" : `${km} km` }));
}
