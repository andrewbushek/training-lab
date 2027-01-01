export const METERS_PER_MILE = 1609.344;

export function dayShift(date: string, delta: number): string {
  const result = new Date(`${date.slice(0, 10)}T00:00:00Z`);
  result.setUTCDate(result.getUTCDate() + delta);
  return result.toISOString().slice(0, 10);
}

export function mondayStart(date: string): string {
  const day = new Date(`${date.slice(0, 10)}T00:00:00Z`).getUTCDay();
  return dayShift(date, -((day + 6) % 7));
}

export function weightedPace(
  durationSeconds: number,
  pacedMeters: number,
): number | null {
  return pacedMeters > 0
    ? durationSeconds / (pacedMeters / METERS_PER_MILE)
    : null;
}

export function fillDates<T extends { date: string }>(
  rows: T[],
  days: number,
  end: string,
): (T | { date: string })[] {
  const byDate = new Map(rows.map((row) => [row.date.slice(0, 10), row]));
  return Array.from({ length: days }, (_, index) => {
    const date = dayShift(end, index - days + 1);
    return byDate.get(date) || { date };
  });
}

/** The name of each month over the week it starts in. A month with one week before the next has no room for its name, so it goes without. */
export function monthMarks(weekStarts: string[]): string[] {
  const month = (index: number) => weekStarts[index]?.slice(0, 7);
  return weekStarts.map((date, index) => {
    const starts = month(index) !== month(index - 1);
    const crowded = index + 1 < weekStarts.length && month(index) !== month(index + 1);
    return starts && !crowded ? new Date(`${date}T00:00:00`).toLocaleDateString("en-GB", { month: "short" }) : "";
  });
}
