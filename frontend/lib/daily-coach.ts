import { dayShift, mondayStart, METERS_PER_MILE } from "./chart-data";
import { syncedLabel } from "./sync-message";
import { sessionEffort } from "./effort";
import { hours, weekdayShort } from "./format";
import type { Meta, PlanDay, PlanResponse, Session, TodayResponse } from "./types";

export type Choice = "Keep" | "Lighten" | "Move";
export type Unit = "mi" | "km";

export function distance(meters: number, unit: Unit = "mi") {
  return Number((meters / (unit === "mi" ? METERS_PER_MILE : 1000)).toFixed(1)) + " " + unit;
}

const clock = (date: Date) => date.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" });
export const localDate = (date: Date) =>
  [
    date.getFullYear(),
    String(date.getMonth() + 1).padStart(2, "0"),
    String(date.getDate()).padStart(2, "0"),
  ].join("-");
const failed = (meta: Meta) => meta.clientSnapshot?.failed || meta.clientSnapshot?.refreshing;
export function evidence(today: TodayResponse, now: Date) {
  const { meta, date, sleep, wellness } = today;
  const sync = new Date(meta.lastSyncAt || "");
  const age = now.getTime() - sync.getTime();
  const valid = Number.isFinite(age) && age >= 0;
  const label = valid
    ? (localDate(sync) === date
        ? ""
        : sync.toLocaleDateString(undefined, { month: "short", day: "numeric" }) + " · ") + clock(sync)
    : "no verified sync";
  // Sleep, daily numbers and sessions come first in a sync. Extras after them, such as old
  // weather and routes, can take many syncs and say nothing about last night.
  const progress = meta.lastSync?.progress;
  const partial = progress ? progress.coreComplete === false : meta.lastSync?.partial;
  const stale =
    !valid ||
    syncedLabel(meta.lastSyncAt, now.getTime()).stale ||
    localDate(sync) !== date ||
    localDate(now) !== date ||
    partial ||
    failed(meta);
  const hasSleep =
    !stale && sleep?.date === date && sleep.totalSleepSeconds != null && sleep.totalSleepSeconds > 0;
  const hasBody = !stale && wellness?.date === date;
  const reason = meta.clientSnapshot?.failed
    ? "Refresh failed"
    : failed(meta)
      ? "Refreshing"
      : partial
        ? "Partial sync"
        : stale
          ? "Sync out of date"
          : !hasSleep
            ? "Sleep missing"
            : "Synced";
  return { stale: Boolean(stale), hasSleep, hasBody, label: reason + " · Garmin · " + label };
}

function protectedSession(s: Session) {
  return (
    s.status !== "planned" ||
    s.sport !== "running" ||
    !(s.distanceMeters > 0) ||
    Boolean((s as Session & { race?: boolean }).race) ||
    /race day|^recover$/i.test(s.title)
  );
}
export function canReview(today: TodayResponse) {
  const day = today.week?.days.find((d) => d.date === today.date);
  return (
    !!today.session &&
    !protectedSession(today.session) &&
    day?.sessions.length === 1 &&
    !today.recent.some((a) => a.date.slice(0, 10) === today.date)
  );
}
export function unknownYesterday(today: TodayResponse) {
  const yesterday = today.week?.days.find((d) => d.date === dayShift(today.date, -1));
  return !!yesterday?.sessions.length && yesterday.sessions.every((s) => s.status === "unrecorded");
}
const shorter = (meters: number) => Math.floor((meters * 0.7) / 100) * 100;
export function callFor(today: TodayResponse, now: Date, missed = false) {
  const info = evidence(today, now);
  const seconds = info.hasSleep ? today.sleep!.totalSleepSeconds! : 0;
  const shortNight = seconds > 0 && seconds < 6 * 3600;
  const note =
    info.hasSleep &&
    !(shortNight && today.brief?.call === "go") &&
    today.brief?.sleepIncluded &&
    today.brief.date === today.date
      ? today.brief
      : null;
  const easy = note?.call === "ease" || note?.call === "rest" || shortNight;
  const original = today.session?.distanceMeters || 0;
  const rest = note?.call === "rest" || (easy && original < 2000);
  const distanceToday = distance(original),
    easyDistance = distance(shorter(original));
  const advice = rest
    ? "Make today a rest day."
    : easy
      ? "Run " + easyDistance + " easy."
      : !info.hasSleep
        ? "Check in before your " + distanceToday + " run."
        : "Keep the " + distanceToday + " run.";
  const tomorrow = today.week?.days.find((d) => d.date === dayShift(today.date, 1));
  const restAhead = tomorrow?.sessions.length === 1 && tomorrow.sessions[0].sport === "rest";
  const reason = !info.hasSleep
    ? "Sleep is missing. Check how you feel before this run."
    : note
      ? note.headline
      : easy
        ? hours(seconds) + " of sleep. Keep it easy today. No extra miles later."
        : hours(seconds) + " of sleep. Stick to the plan." + (restAhead ? " Rest tomorrow." : "");
  const missedNote =
    !info.stale && unknownYesterday(today)
      ? missed
        ? " You marked yesterday missed. Leave those miles out."
        : " Yesterday has no entry. Was it a missed run?"
      : "";
  return {
    info,
    advice,
    meters: rest ? 0 : easy ? shorter(original) : original,
    reason: reason + missedNote,
    pick: (easy ? "Lighten" : "Keep") as Choice,
    rest,
  };
}

function available(day: PlanDay, plan: PlanResponse) {
  const p = plan.preferences;
  if (
    !p ||
    !Array.isArray(p.availableDays) ||
    plan.requestConflict ||
    day.relation === "past" ||
    day.sessions.length !== 1
  )
    return false;
  return (
    p.availableDays.includes(day.weekday) &&
    !p.fullRestDays?.includes(day.weekday) &&
    !p.datedRunMiles?.[day.date] &&
    !p.runDayMiles?.[day.weekday] &&
    !p.doubleDays?.includes(day.weekday) &&
    !p.strengthDays?.includes(day.weekday) &&
    !protectedSession(day.sessions[0]) &&
    plan.primaryRace?.date !== day.date
  );
}
function keySession(day?: PlanDay) {
  return day?.sessions.some(
    (s) => ["hard", "long", "strength"].includes(sessionEffort(s)) || /goal.tempo|goal.pace/i.test(s.title),
  );
}
function atDay(day: PlanDay, session: Session): PlanDay {
  // A swapped session never takes the old location’s heat adjustment with it.
  const { heatPaceLabel, ...clean } = session;
  return { ...day, sessions: [clean] };
}
const sameDay = (a: PlanDay, b: PlanDay) =>
  a.sessions[0]?.title === b.sessions[0]?.title &&
  a.sessions[0]?.distanceMeters === b.sessions[0]?.distanceMeters;
export const runMeters = (d: PlanDay) =>
  d.sessions.reduce((n, s) => n + (s.sport === "running" ? s.distanceMeters || 0 : 0), 0);
export function startHint(day: PlanDay, plan: PlanResponse) {
  const floor = plan.forecast?.earliestStart,
    start = day.weather?.start;
  const time = /^([01]\d|2[0-3]):[0-5]\d$/;
  return start && floor && time.test(start) && time.test(floor) && start >= floor && start >= "07:00"
    ? start + " local"
    : "Start time open";
}
export function compareWeek(
  today: TodayResponse,
  current: PlanResponse,
  next: PlanResponse,
  now: Date,
  missed: boolean,
) {
  const monday = mondayStart(today.date);
  if (
    !canReview(today) ||
    localDate(now) !== today.date ||
    failed(today.meta) ||
    current.weekStart !== monday ||
    next.weekStart !== dayShift(monday, 7) ||
    [current, next].some(
      (p) =>
        failed(p.meta) ||
        p.meta.sample !== today.meta.sample ||
        p.meta.lastSyncAt !== today.meta.lastSyncAt ||
        p.days.length !== 7 ||
        p.days.some((d, i) => d.date !== dayShift(p.weekStart, i)),
    )
  )
    return null;
  const all = current.days.concat(next.days);
  const index = all.findIndex((d) => d.date === today.date);
  const before = all.slice(index, index + 7);
  const day = before[0],
    original = day.sessions[0];
  if (
    !original ||
    original.title !== today.session!.title ||
    original.distanceMeters !== today.session!.distanceMeters ||
    original.status !== "planned" ||
    day.sessions.length !== 1
  )
    return null;
  const recommendation = callFor(today, now, missed);
  const allowed = available(day, current);
  const locked = "This run is pinned or restricted. Review it in the regular plan editor.";
  const keep = { days: before, detail: "All seven dates stay as scheduled.", blocked: "" };
  const rest = recommendation.rest || original.distanceMeters < 2000;
  const lighter: Session = rest
    ? {
        sport: "rest",
        title: "Rest day",
        status: "planned",
        distanceMeters: 0,
        paceLabel: null,
        purpose: "Leave the run out of this draft.",
      }
    : {
        sport: "running",
        title: "Easy run",
        status: "planned",
        distanceMeters: shorter(original.distanceMeters),
        paceLabel: null,
        purpose: "Keep it conversational. No reps or make-up miles.",
        workoutSteps: ["Start easy and stay at a conversational effort."],
      };
  const lighten = {
    days: [atDay(day, lighter), ...before.slice(1)],
    detail: rest ? "Take today off. No extra miles later." : "About 30% shorter. Other days stay put.",
    blocked: allowed ? "" : locked,
  };
  // A move is a swap with an already planned, single easy run. No invented
  // time slot, depleted rest day, second session, or extra training volume.
  // Require equal distances (allow rounding) so no day gains extra mileage.
  const target = before.findIndex((d, i) => {
    if (i === 0 || !allowed || sessionEffort(original) === "long") return false;
    const plan = d.date < next.weekStart ? current : next;
    if (
      !available(d, plan) ||
      sessionEffort(d.sessions[0]) !== "easy" ||
      keySession(d) ||
      Math.abs(d.sessions[0].distanceMeters - original.distanceMeters) > 50 ||
      sameDay(day, d) ||
      ["hot", "very-hot", "extreme"].includes(d.weather?.level || "")
    )
      return false;
    if (
      keySession(day) &&
      (keySession(all[index + i + 1]) || (i > 1 && keySession(before[i - 1])) || !all[index + i + 1])
    )
      return false;
    return true;
  });
  const move = {
    days: before.slice(),
    detail: "",
    blocked: !allowed ? locked : "No compatible easy day. Rest, long runs and locked sessions stay put.",
  };
  if (target > 0) {
    move.days[0] = atDay(day, before[target].sessions[0]);
    move.days[target] = atDay(before[target], original);
    move.detail =
      "Easy today. Move “" +
      original.title +
      "” to " +
      weekdayShort(before[target].date) +
      ". No extra miles.";
    move.blocked = "";
  }
  const options = { Keep: keep, Lighten: lighten, Move: move };
  const pick = options[recommendation.pick].blocked ? "Keep" : recommendation.pick;
  return { before, options, pick, recommendation, target, keys: [weekKey(current), weekKey(next)] };
}
export function weekKey(p: PlanResponse) {
  return JSON.stringify([
    p.weekStart,
    p.meta.sample,
    p.meta.lastSyncAt,
    p.meta.lastSync?.partial,
    p.meta.lastSync?.progress?.coreComplete,
    p.requestConflict,
    p.primaryRace?.date,
    p.preferences?.availableDays,
    p.preferences?.fullRestDays,
    p.preferences?.datedRunMiles,
    p.preferences?.runDayMiles,
    p.preferences?.strengthDays,
    p.preferences?.doubleDays,
    p.preferences?.rideDays,
    p.preferences?.datedRides,
    p.forecast?.earliestStart,
    p.days.map((d) => [
      d.date,
      d.sessions.map((s) => [
        s.title,
        s.status,
        s.sport,
        s.effort,
        (s as Session & { race?: boolean }).race,
        s.distanceMeters,
        s.durationMinutes,
        s.paceLabel,
        s.workoutSteps,
        s.heatWorkoutSteps,
        s.workoutNote,
      ]),
      d.weather?.start,
      d.weather?.level,
    ]),
  ]);
}
export type Comparison = NonNullable<ReturnType<typeof compareWeek>>;
