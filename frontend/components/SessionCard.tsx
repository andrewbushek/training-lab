import Link from "next/link";
import { RouteThumb } from "@/components/RouteShape";
import { EFFORT_LABEL, sessionEffort, type Effort } from "@/lib/effort";
import { clock, miles, paceMi, sportLabel } from "@/lib/format";
import { activitySport } from "@/lib/sport-style";
import type { ActivitySummary } from "@/lib/types";

type Sessionish = Pick<ActivitySummary, "sport" | "name"> & { typeKey?: string | null; effort?: string | null };

// Effort for a recorded activity. Garmin has several names for lifting, so the
// sport is tidied first; otherwise lifting would be colored as cross-training.
export function activityEffort(activity: Sessionish): Effort {
  return sessionEffort({ sport: activitySport(activity), name: activity.name, effort: activity.effort });
}

// "Easy run", "Long run", "Hard session", "Strength", or the sport's own name.
export function activityKind(activity: Sessionish): string {
  const effort = activityEffort(activity);
  return effort === "cross" || effort === "rest" ? sportLabel(activitySport(activity)) : EFFORT_LABEL[effort];
}

// 52:20 for under an hour, 1:52:14 beyond it.
export function shortClock(seconds?: number | null): string {
  if (seconds == null || seconds <= 0) return "–";
  return clock(seconds).replace(/^0:/, "");
}

export const VERDICT_LABEL: Record<NonNullable<ActivitySummary["verdict"]>["kind"], string> = {
  unknown: "Effort unconfirmed", easy: "Easy run", recovery: "Recovery run", long: "Long run", workout: "Workout", race: "Race",
};

// Opens Coach with a line about this session already in the message box.
// The label is date, distance and what the run was. Never the Garmin place name.
export function coachAboutHref(activity: Pick<ActivitySummary, "id" | "sport" | "date" | "distanceMeters" | "durationSeconds" | "verdict">): string {
  const noun = activity.sport === "running" ? "run" : activity.sport === "cycling" ? "ride" : "session";
  const size = activity.distanceMeters > 0 ? `${miles(activity.distanceMeters)} mi ` : activity.durationSeconds > 0 ? `${shortClock(activity.durationSeconds)} ` : "";
  const kind = activity.sport === "running" && activity.verdict ? ` (${VERDICT_LABEL[activity.verdict.kind].toLowerCase()})` : "";
  const label = `${size}${noun} on ${dayLabel(activity.date)}${kind}`;
  return `/coach/?about=${encodeURIComponent(activity.id)}&label=${encodeURIComponent(label)}`;
}

export function dayLabel(iso: string, withYear = false): string {
  const date = new Date(`${iso.slice(0, 10)}T12:00:00Z`);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleDateString(undefined, { timeZone: "UTC", weekday: "short", day: "numeric", month: "short", ...(withYear ? { year: "numeric" } : {}) });
}

function Glyph({ sport }: { sport: string }) {
  const common = { width: 30, height: 30, viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", strokeWidth: 1.8, strokeLinecap: "round" as const, strokeLinejoin: "round" as const };
  if (sport === "strength") return <svg {...common}><path d="M6.5 7v10M17.5 7v10M3.5 9.5v5M20.5 9.5v5M6.5 12h11" /></svg>;
  if (sport === "cycling") return <svg {...common}><circle cx="6" cy="16" r="3.5" /><circle cx="18" cy="16" r="3.5" /><path d="M6 16l4-8h5l3 8M10 8H8M12.5 16l2.5-8" /></svg>;
  if (sport === "swimming") return <svg {...common}><path d="M3 9c2-2 4-2 6 0s4 2 6 0 4-2 6 0M3 15c2-2 4-2 6 0s4 2 6 0 4-2 6 0" /></svg>;
  return <svg {...common}><circle cx="12" cy="13.5" r="7" /><path d="M12 9.5v4l2.5 1.5M10 3h4" /></svg>;
}

export function SessionCard({ activity, note, showYear = false }: { activity: ActivitySummary; note?: string; showYear?: boolean }) {
  const effort = activityEffort(activity);
  const sport = activitySport(activity);
  const hasRoute = !!activity.route && activity.route.length > 1;
  const running = activity.sport === "running" && !!activity.pacePerKmSeconds;
  const stats: { value: string; unit?: string; label: string }[] = [];
  if (activity.distanceMeters > 0) stats.push({ value: miles(activity.distanceMeters), unit: "mi", label: "miles" });
  if (running) stats.push({ value: paceMi(activity.pacePerKmSeconds), unit: "/mi", label: "per mile" });
  else if (activity.durationSeconds > 0) stats.push({ value: shortClock(activity.durationSeconds), label: "duration" });
  if (activity.avgHr) stats.push({ value: String(Math.round(activity.avgHr)), unit: "bpm", label: "beats per minute" });
  if (stats.length < 3 && activity.trainingLoad) stats.push({ value: String(Math.round(activity.trainingLoad)), unit: "load", label: "training load" });
  return (
    <Link className="log-card" href={`/activity/?id=${encodeURIComponent(activity.id)}`} data-effort={effort}>
      {hasRoute
        ? <RouteThumb className="log-thumb" activity={activity} />
        : <span className="log-thumb is-glyph" aria-hidden="true"><Glyph sport={sport} /></span>}
      <div className="log-body">
        <p className="log-when"><i className="effort-dot" aria-hidden="true" /><span className="dotted"><span>{dayLabel(activity.date, showYear)}</span><span>{activityKind(activity)}</span></span></p>
        <h3>{activity.name}</h3>
        <div className="log-figures">
          {stats.map((stat) => (
            <span key={stat.label}><strong>{stat.value}</strong>{stat.unit ? <small aria-hidden="true"> {stat.unit}</small> : null}<span className="sr-only"> {stat.label}</span></span>
          ))}
        </div>
        {note ? <p className="log-note">{note}</p> : null}
      </div>
    </Link>
  );
}
