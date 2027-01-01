export const HEALTH_KINDS = ['meal', 'fueling', 'hydration', 'recovery-checkin', 'weekly-review'] as const;
export type HealthKind = typeof HEALTH_KINDS[number];
export const HEALTH_LABELS: Record<HealthKind, string> = {
  meal: 'Meal', fueling: 'Workout fuel', hydration: 'Hydration',
  'recovery-checkin': 'Recovery check-in', 'weekly-review': 'Weekly review',
};
export type HealthDraft = {
  nutritionSource?: "manual" | "photo-estimate-reviewed";
  kind: HealthKind; title: string; notes: string; mediaIds: string[]; favorite: boolean; activityId: string;
  calories: string; protein: string; carbs: string; fat: string; hydration: string;
  recovery: string; soreness: string; mood: string;
};
const numericFields = ['calories', 'protein', 'carbs', 'fat', 'hydration', 'recovery', 'soreness', 'mood'] as const;
export function hasHealthContent(draft: HealthDraft): boolean {
  return draft.mediaIds.length > 0 || Boolean(draft.title.trim() || draft.notes.trim())
    || numericFields.some(key => draft[key].trim() !== '');
}
export function healthLogPayload(draft: HealthDraft, now = new Date()) {
  if (!hasHealthContent(draft)) throw new Error('Choose a photo or add a note or manual detail first.');
  const optional = (value: string) => value.trim() === '' ? undefined : Number(value);
  return {
    nutritionSource: draft.nutritionSource || "manual",
    kind: draft.kind, title: draft.title.trim() || HEALTH_LABELS[draft.kind], notes: draft.notes,
    mediaIds: draft.mediaIds, occurredAt: now.toISOString(), favorite: draft.favorite,
    activityId: draft.activityId || undefined, calories: optional(draft.calories),
    proteinG: optional(draft.protein), carbsG: optional(draft.carbs), fatG: optional(draft.fat),
    hydrationMl: optional(draft.hydration), recoveryScore: optional(draft.recovery),
    soreness: optional(draft.soreness), mood: optional(draft.mood),
  };
}
