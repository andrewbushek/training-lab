// Words for the two notes Coach writes on its own: the morning brief on Today
// and the Sunday review on Plan. Pure helpers, no browser access.

export const GRADE_LABEL: Record<string, string> = { ahead: "Ahead of plan", "on-track": "On plan", behind: "Behind plan" };

/** "Coach, 6:31 AM", in the reader's own time zone, plus a note when sleep had not synced yet. */
export function briefByline(createdAt: string, sleepIncluded: boolean, locale?: string, timeZone?: string): string {
  const date = new Date(createdAt);
  const time = Number.isNaN(date.getTime()) ? "" : date.toLocaleTimeString(locale, { hour: "numeric", minute: "2-digit", ...(timeZone ? { timeZone } : {}) });
  return `${time ? `Coach, ${time}` : "Coach"}${sleepIncluded === false ? " · written before last night’s sleep arrived" : ""}`;
}

/** A Monday as the week it starts: "Dec 7 – 13", or "Nov 30 – Dec 6" across a month end. */
export function weekRange(weekStart: string, locale?: string): string {
  const first = new Date(`${weekStart}T12:00:00Z`);
  if (Number.isNaN(first.getTime())) return weekStart;
  const last = new Date(first.getTime() + 6 * 86400000);
  const day = (value: Date, month: boolean) => value.toLocaleDateString(locale, { timeZone: "UTC", day: "numeric", ...(month ? { month: "short" } : {}) });
  return `${day(first, true)} – ${day(last, first.getUTCMonth() !== last.getUTCMonth())}`;
}
