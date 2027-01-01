import type { ActivitySummary } from "@/lib/types";

const dayOf = (activity: ActivitySummary) => activity.date.slice(0, 10);
const longest = (rows: ActivitySummary[], length: (row: ActivitySummary) => number) => rows.reduce<ActivitySummary | undefined>((best, row) => (!best || length(row) > length(best) ? row : best), undefined);

/** What a day was about: its longest run or, when nobody ran, its longest session. */
export function mainSession(activities: ActivitySummary[], day: string): ActivitySummary | undefined {
  const rows = activities.filter((row) => dayOf(row) === day);
  return longest(rows.filter((row) => row.sport === "running"), (row) => row.distanceMeters || 0) ?? longest(rows, (row) => row.durationSeconds || 0);
}

/** A warm-up, a cool-down or strides: a run at most a third as long as another one that day. */
export function isSideRun(run: ActivitySummary, activities: ActivitySummary[]): boolean {
  return run.sport === "running" && activities.some((other) => other.sport === "running" && dayOf(other) === dayOf(run) && (other.distanceMeters || 0) >= 3 * (run.distanceMeters || 0) && other !== run);
}

/** "7.8 mi today over 3 runs", or nothing after a single run. */
export function dayTotal(activities: ActivitySummary[], day: string, miles: (meters: number) => string): string {
  const runs = activities.filter((row) => row.sport === "running" && dayOf(row) === day);
  return runs.length > 1 ? `${miles(runs.reduce((sum, run) => sum + (run.distanceMeters || 0), 0))} mi today over ${runs.length} runs` : "";
}
