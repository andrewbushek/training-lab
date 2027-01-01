import type { PlanPreferences, StrengthEquipment } from "./types";

export const PLAN_DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
/** Same bounds as the backend's PlanPreferences. */
export const STRENGTH_MAX_SESSIONS = 3;
export const STRENGTH_EQUIPMENT: StrengthEquipment[] = ["bodyweight", "dumbbells", "gym"];
/** What the one-tap "add strength" offer turns on. */
export const STRENGTH_DEFAULT_SESSIONS = 2;

export type PlanDraft = {
  mileage: string;
  weekFeel: PlanPreferences["weekFeel"];
  availableDays: string[];
  doubleDays: string[];
  note: string;
  runDayMiles: Record<string, string>;
  fullRestDays: string[];
  strengthSessions: number;
  strengthEquipment: StrengthEquipment;
  strengthDays: string[];
  runWorkouts: "balanced" | "easy";
};

export function toPlanDraft(p: PlanPreferences): PlanDraft {
  return {
    mileage: p.mileageMiles === null ? "" : String(p.mileageMiles),
    weekFeel: p.weekFeel, availableDays: [...p.availableDays], doubleDays: [...p.doubleDays], note: p.note,
    runDayMiles: Object.fromEntries(Object.entries(p.runDayMiles || {}).map(([day, value]) => [day, String(value)])),
    fullRestDays: [...(p.fullRestDays || [])], strengthSessions: p.strengthSessions ?? 0,
    strengthEquipment: p.strengthEquipment || "bodyweight", strengthDays: [...(p.strengthDays || [])],
    runWorkouts: p.runWorkouts || "balanced",
  };
}

export function planDraftPayload(draft: PlanDraft): PlanPreferences {
  const mileage = draft.mileage.trim() === "" ? null : Number(draft.mileage);
  if (mileage !== null && (!Number.isFinite(mileage) || mileage < 0 || mileage > 80)) {
    throw new Error("Enter a weekly goal from 0 to 80 miles, or leave it blank for the recommendation.");
  }
  const runDayMiles: Record<string, number> = {};
  for (const day of draft.availableDays) {
    const text = draft.runDayMiles[day]?.trim() || "";
    if (!text) continue;
    const value = Number(text);
    if (!Number.isFinite(value) || value <= 0 || value > 20) {
      throw new Error(`${day}: enter more than 0 and up to 20 miles, or leave it blank for automatic distance.`);
    }
    runDayMiles[day] = value;
  }
  const total = Object.values(runDayMiles).reduce((n, value) => n + value, 0);
  if (total > 80 || (mileage !== null && total > mileage + 0.001)) {
    throw new Error("Your day distances exceed the weekly goal. Increase or clear the weekly goal, or reduce the day distances.");
  }
  if (!Number.isInteger(draft.strengthSessions) || draft.strengthSessions < 0 || draft.strengthSessions > STRENGTH_MAX_SESSIONS) {
    throw new Error(`Choose 0 to ${STRENGTH_MAX_SESSIONS} strength sessions a week.`);
  }
  const fullRestDays = draft.fullRestDays.filter(day => !draft.availableDays.includes(day));
  return {
    mileageMiles: mileage, weekFeel: draft.weekFeel, availableDays: draft.availableDays,
    doubleDays: draft.doubleDays.filter(day => draft.availableDays.includes(day)), note: draft.note,
    runDayMiles, fullRestDays,
    strengthSessions: draft.strengthSessions, strengthEquipment: draft.strengthEquipment,
    // A full-rest day is never a lifting day; keep weekday order stable.
    strengthDays: PLAN_DAYS.filter(day => draft.strengthDays.includes(day) && !fullRestDays.includes(day)),
    runWorkouts: draft.runWorkouts,
  };
}
