"use client";

import { PlacePicture } from "@/components/RunPicture";
import Link from "next/link";
import { createPortal } from "react-dom";
import { createContext, useContext, useEffect, useRef, useState } from "react";
import { useLab, authenticatedFetch } from "@/lib/api";
import { catalog } from "@/lib/catalog";
import { mondayStart } from "@/lib/chart-data";
import {
  callFor,
  canReview,
  compareWeek,
  distance,
  localDate,
  runMeters,
  startHint,
  unknownYesterday,
  weekKey,
  type Choice,
  type Comparison,
  type Unit,
} from "@/lib/daily-coach";
import { degrees, HEAT_LABEL, type WeatherResponse } from "@/lib/weather";
import { EFFORT_LABEL, sessionEffort } from "@/lib/effort";
import { hours, shortDate, signed, weekdayShort } from "@/lib/format";
import type { PlanDay, PlanResponse, TodayResponse } from "@/lib/types";
import { TrainingLine } from "./TrainingLine";

type Draft = { comparison: Comparison; choice: Choice; unit: Unit; applied: boolean; created: number };
type State = { draft: Draft | null; setDraft: (value: Draft | null) => void };
const Context = createContext<State | null>(null);
function useDraft() {
  const value = useContext(Context);
  if (!value) throw new Error("Daily Coach requires its session provider");
  return value;
}

// Inside AppGate: no draft survives a reload, a new identity or a schedule write.
// No personal plan, check-in or location is placed in URLs or web storage.
export function CoachDraftProvider({ children }: { children: React.ReactNode }) {
  const [draft, setDraft] = useState<Draft | null>(null);
  useEffect(() => {
    function clear() {
      setDraft(null);
    }
    window.addEventListener("training-lab-data-refresh", clear);
    window.addEventListener("training-lab-auth-error", clear);
    return () => {
      window.removeEventListener("training-lab-data-refresh", clear);
      window.removeEventListener("training-lab-auth-error", clear);
    };
  }, []);
  return <Context.Provider value={{ draft, setDraft }}>{children}</Context.Provider>;
}

export function useReviewClock() {
  const [now, set] = useState(() => new Date());
  useEffect(() => {
    const tick = () => set(new Date());
    const id = window.setInterval(tick, 60000);
    document.addEventListener("visibilitychange", tick);
    return () => {
      window.clearInterval(id);
      document.removeEventListener("visibilitychange", tick);
    };
  }, []);
  return now;
}

function Arrow() {
  return (
    <svg
      viewBox="0 0 24 24"
      width="20"
      height="20"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d="M4 12h15m-6-6 6 6-6 6" />
    </svg>
  );
}
const EMPTY_WEATHER: WeatherResponse = { status: "loading", today: null, todayHeatPaceLabel: null, days: [] };

// A distance scale, not pace, GPS or completed mileage. Use the same precision
// as the displayed amounts so a unit change cannot introduce a tiny false gap.
function DistanceScale({ amount, saved, unit }: { amount: number; saved: number; unit: Unit }) {
  const end = Math.max(amount, saved);
  if (!(amount > 0 && Number.isFinite(end))) return null;
  const step = [0.5, 1, 2, 5, 10, 20, 50, 100].find((n) => end / n <= 7) || end;
  const ticks = Array.from({ length: Math.ceil(end / step) }, (_, i) => i * step);
  const at = (n: number) => (100 * n) / end + "%";
  return (
    <div className="dc-scale" aria-hidden="true">
      <div className="dc-rail">
        <div style={{ width: at(amount) }} />
        {saved > 0 && saved < amount && <i style={{ left: at(saved) }} />}
      </div>
      {ticks.map((n) => (
        <span key={n} style={{ left: at(n) }}>
          {n / end < 0.84 ? n : ""}
        </span>
      ))}
      <span>{end} {unit}</span>
    </div>
  );
}

export function TodayCall({ today, now, dateLabel }: { today: TodayResponse; now: Date; dateLabel: string }) {
  const { draft } = useDraft();
  const forecast = useLab<WeatherResponse>("/weather", EMPTY_WEATHER);
  const call = callFor(today, now);
  const original = today.session!;
  const active = draft && draft.comparison.before[0].date === today.date && canReview(today) ? draft : null;
  const change = active?.comparison.options[active.choice];
  const session = change?.days[0].sessions[0];
  const unit = active?.unit || "mi";
  const meters = session ? session.distanceMeters : call.meters;
  const [amount, measure] = distance(meters, unit).split(" ");
  const lighter = (active?.choice || call.pick) === "Lighten";
  const name = session?.title || (lighter ? (call.rest ? "Rest day" : "Easy run") : original.title);
  const weather = forecast.source === "api" ? forecast.data.today : null;
  const workoutSteps = (weather && forecast.data.todayHeatWorkoutSteps) || original.heatWorkoutSteps || original.workoutSteps;
  const workoutPace = (weather && forecast.data.todayHeatPaceLabel) || original.heatPaceLabel;
  const start = weather?.start;
  const timed = !!meters && start && /^([01]\d|2[0-3]):[0-5]\d$/.test(start) && start >= "07:00";
  const heat = weather && ["hot", "very-hot", "extreme"].includes(weather.level);
  const label = active
    ? active.applied
      ? "Active draft"
      : "Pending preview"
    : call.info.hasSleep
      ? "Coach’s pick"
      : "Saved plan";
  const note = change?.detail || call.reason;
  const pace = lighter
    ? null
    : session
      ? session.paceLabel
      : forecast.data.todayHeatPaceLabel || original.paceLabel;
  const paceText = pace?.replace(" to ", "–");
  const planned = distance(original.distanceMeters, unit);
  const savedAmount = parseFloat(planned);
  const delta = Number((Number(amount) - savedAmount).toFixed(1));
  const effort = session ? sessionEffort(session) : lighter ? "easy" : sessionEffort(original);
  return (
    <article className="dc-brief" aria-label="Today’s run">
      <PlacePicture photo={today.trainingScene?.photo} />
      <div className="dc-scene">
        <div className="dc-date">
          <time dateTime={today.date}>{dateLabel}</time>
          {timed && weather?.temperatureC != null ? (
            <span>
              <svg
                aria-hidden="true"
                width="18"
                height="18"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
                strokeLinecap="round"
              >
                <path d="M15 13.1V5a3 3 0 0 0-6 0v8.1a5 5 0 1 0 6 0ZM12 10v7" />
                <circle cx="12" cy="17" r="1" />
              </svg>
              {Math.round(weather.temperatureC)}°C at {start}
            </span>
          ) : (
            <span>{meters ? "Start time open" : today.phase.name}</span>
          )}
        </div>
        <div className="dc-instrument" data-effort={effort}>
          <div className="fg-run" data-long={name.length > 16 || amount.length > 4 || undefined}>
            <div className="fg-type">
              <h1>{name}</h1>
              {meters > 0 && savedAmount > 0 && (
                <p className="dc-delta">
                  {delta === 0
                    ? "Planned distance"
                    : (delta > 0 ? "+" : "−") + Math.abs(delta) + " " + unit + " vs plan"}
                </p>
              )}
            </div>
            {meters > 0 && (
              <p className="dc-figure">
                {amount} <span>{measure}</span>
              </p>
            )}
          </div>
          <DistanceScale amount={Number(amount)} saved={savedAmount} unit={unit} />
        </div>
      </div>
      {heat && (
        <p className="dc-caution">
          {HEAT_LABEL[weather.level]} · {weather.advice}
        </p>
      )}
      <div className="dc-facts">
        <div>
          <span>{!meters ? "Today" : pace ? "Target pace" : "Effort"}</span>
          <strong>
            {!meters
              ? "Rest"
              : paceText || (lighter ? "Conversational" : EFFORT_LABEL[sessionEffort(session || original)])}
          </strong>
        </div>
        <div>
          <span>{lighter || active?.choice === "Move" ? "Saved plan" : "Training phase"}</span>
          <strong>
            {lighter || active?.choice === "Move" ? original.title + " · " + planned : today.phase.name}
          </strong>
        </div>
      </div>
      <div className="dc-note">
        <div>
          <strong>{label}</strong>
          <p>{note}</p>
          <small className="dc-sync" data-stale={call.info.stale}>
            {call.info.label}
          </small>
        </div>
      </div>
      <div className="dc-links">
        <Link href={active ? "/plan" : "/coach?review=today"} className="btn">
          {active ? (active.applied ? "View or undo draft" : "Resume preview") : "Review with Coach"}{" "}
          <Arrow />
        </Link>
        <details className="dc-workout">
          <summary>Workout</summary>
          <div>
            <strong>
              Saved · {original.title} · {planned}
            </strong>
            {original.paceLabel && <p>{workoutPace ? `${workoutPace} in the heat (normally ${original.paceLabel})` : original.paceLabel}</p>}
            <p>{original.purpose}</p>
            {!!workoutSteps?.length && (
              <ol>
                {workoutSteps!.map((step, i) => (
                  <li key={i}>{step}</li>
                ))}
              </ol>
            )}
            {original.workoutNote && <p className="quiet">{original.workoutNote}</p>}
          {weather ? (
              <p>
                {degrees(weather.temperatureC)} · {HEAT_LABEL[weather.level]}.{" "}
                {timed ? weather.advice : "Start time open."}
                {forecast.data.todayHeatPaceLabel && " Adjusted pace · " + forecast.data.todayHeatPaceLabel}
              </p>
            ) : forecast.source === "api" &&
              ["not-configured", "location-needed", "availability-needed"].includes(forecast.data.status) ? (
              <Link className="dc-link" href="/settings">
                Set up weather in Settings
              </Link>
            ) : null}
            {call.info.hasSleep &&
              today.brief?.date === today.date &&
              today.brief.sleepIncluded &&
              today.brief.body &&
              today.brief.headline === call.reason && <p>{today.brief.body}</p>}
          </div>
        </details>
      </div>
    </article>
  );
}

function sessionText(d: PlanDay, unit: Unit) {
  return (
    d.sessions
      .map((s) => (s.sport === "running" ? s.title + " · " + distance(s.distanceMeters, unit) : s.title))
      .join(" + ") || "Rest"
  );
}

function Evidence({
  today,
  comparison,
  plan,
}: {
  today: TodayResponse;
  comparison: Comparison;
  plan: PlanResponse;
}) {
  const { info } = comparison.recommendation;
  const load = info.stale || today.load?.date !== today.date ? null : today.load;
  return (
    <details className="dc-evidence">
      <summary>
        Why this?{" "}
        <span>{info.stale ? "Older data" : info.hasSleep ? "Sleep & schedule" : "Sleep unavailable"}</span>
      </summary>
      <p>
        {info.hasSleep
          ? hours(today.sleep!.totalSleepSeconds!) + " asleep · " + shortDate(today.date) + ". "
          : "No current sleep evidence. "}{" "}
        {info.hasBody && today.wellness?.bodyBatteryHigh != null
          ? "Body Battery peaked at " + today.wellness.bodyBatteryHigh + "."
          : ""}
        {info.stale && " Earlier readings are excluded. There is no current readiness estimate."}
      </p>
      {plan.forecast?.availabilityBasis && <p>Start time · {plan.forecast.availabilityBasis}</p>}
      {plan.preferences?.fullRestDays?.length ? (
        <p>Protected rest · {plan.preferences.fullRestDays.join(", ")}</p>
      ) : null}
      {load && (
        <Link href="/load" className="dc-link">
          Estimated load · CTL {Math.round(load.ctl)} / ATL {Math.round(load.atl)} / TSB {signed(load.tsb)} →
        </Link>
      )}
      {info.hasSleep && (
        <p className="quiet">
          Under six hours of sleep prompts an easier option. No recovery score is calculated.
        </p>
      )}
    </details>
  );
}
const choices: Choice[] = ["Keep", "Lighten", "Move"];
function Options({ today, now, close }: { today: TodayResponse; now: Date; close: () => void }) {
  const current = useLab<PlanResponse>("/plan?week_offset=0", catalog.plan);
  const next = useLab<PlanResponse>("/plan?week_offset=1", catalog.plan);
  const { draft, setDraft } = useDraft();
  const [choice, choose] = useState<Choice | null>(null);
  const [unit, units] = useState<Unit>(draft?.unit || "mi");
  const [missed, confirmMissed] = useState(false);
  if (draft?.applied)
    return (
      <>
        <p>There’s already an active draft. Undo it before making another.</p>
        <Link className="btn" href="/plan">
          View draft
        </Link>
      </>
    );
  if (current.source === "loading" || next.source === "loading")
    return <p role="status">Checking this week and next…</p>;
  const result =
    current.source === "api" && next.source === "api"
      ? compareWeek(today, current.data, next.data, now, missed)
      : null;
  if (!result)
    return (
      <>
        <p role="status">Couldn’t match seven current days. Your plan is unchanged.</p>
        <button
          className="btn-ghost"
          onClick={() => window.dispatchEvent(new Event("training-lab-data-refresh"))}
        >
          Refresh schedule
        </button>
      </>
    );
  const { recommendation, options, before, pick } = result;
  const selected = choice || pick;
  const option = options[selected];
  const suggestion = option.blocked ? before[0] : option.days[0];
  const when = startHint(suggestion, current.data);
  const stale = recommendation.info.stale;
  const proposed = suggestion.sessions[0];
  const reason = pick !== recommendation.pick ? options[recommendation.pick].blocked : recommendation.reason;
  return (
    <>
      <div className="dc-intro" data-effort={sessionEffort(proposed)}>
        <div className="dc-row">
          <span className="dc-label">
            {option.blocked
              ? "Saved plan"
              : selected !== pick
                ? "Your choice"
                : recommendation.info.hasSleep
                  ? "Coach’s pick"
                  : "Saved plan"}
          </span>
          {proposed.sport === "running" && <span className="dc-start">{when}</span>}
        </div>
        <h2>
          {proposed.title}
          {runMeters(suggestion) > 0 && <span>{distance(runMeters(suggestion), unit)}</span>}
        </h2>
        <p>{selected === pick || option.blocked ? reason : option.detail}</p>
        <small className="dc-sync" data-stale={stale}>
          {recommendation.info.label}
        </small>
      </div>
      {!stale && unknownYesterday(today) && (
        <label className="dc-missed">
          <input type="checkbox" checked={missed} onChange={(e) => confirmMissed(e.target.checked)} />
          <span>
            I missed yesterday’s run
            <small>
              {missed ? "For this review only. No miles added." : "An empty log doesn’t confirm a miss."}
            </small>
          </span>
        </label>
      )}
      <Evidence today={today} plan={current.data} comparison={result} />
      <div className="dc-row dc-choose">
        <h3>Choose today’s run</h3>
        <button
          className="dc-unit"
          type="button"
          aria-label={unit === "mi" ? "mi ⇄ Use kilometers" : "km ⇄ Use miles"}
          onClick={() => units(unit === "mi" ? "km" : "mi")}
        >
          {unit} ⇄
        </button>
      </div>
      <div className="dc-choices" role="group" aria-label="Run options">
        {choices.map((name) => {
          const o = options[name],
            d = o.days[0];
          const desc = o.blocked
            ? "Unavailable"
            : name === "Move"
              ? "Swap with " + weekdayShort(before[result.target].date)
              : d.sessions[0].title;
          return (
            <button
              key={name}
              data-distance={(!o.blocked && name !== "Move" && runMeters(d) > 0) || undefined}
              aria-pressed={selected === name}
              onClick={() => choose(name)}
            >
              <svg
                viewBox="0 0 24 24"
                width="23"
                height="23"
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
                strokeLinecap="round"
                strokeLinejoin="round"
                aria-hidden="true"
              >
                <path
                  d={
                    name === "Keep"
                      ? "M4 12l5 5L20 6"
                      : name === "Lighten"
                        ? "M4 5l6 6 5-3 5 11m-8-2 8 2 1-8"
                        : "M3 7h17l-4-4m4 14H3l4 4"
                  }
                />
              </svg>
              <span>
                <strong>{name}</strong>
                {name === pick && recommendation.info.hasSleep && <small>Suggested</small>}
              </span>
              <span className="fg-desc">{desc}</span>
              <b>
                {o.blocked
                  ? "—"
                  : name === "Move"
                    ? "To " + weekdayShort(before[result.target].date)
                    : runMeters(d)
                      ? distance(runMeters(d), unit)
                      : "Rest"}
              </b>
            </button>
          );
        })}
      </div>
      <TrainingLine
        key={selected}
        saved={before}
        days={option.blocked ? before : option.days}
        unit={unit}
        move={selected === "Move" && !option.blocked ? result.target : -1}
      />
      <div className="dc-action">
        <p className="dc-description" role="status">
          {option.blocked ||
            (selected === pick
              ? option.detail
              : selected === "Move"
                ? "Two days change. Total distance stays the same."
                : "Review all seven days before applying.")}
        </p>
        {option.blocked ? (
          <button className="btn-ghost" onClick={() => choose("Keep")}>
            Return to Keep
          </button>
        ) : (
          <Link
            className="btn"
            href="/plan"
            onClick={() => {
              setDraft({ comparison: result, choice: selected, unit, applied: false, created: Date.now() });
              close();
            }}
          >
            Preview next 7 days <Arrow />
          </Link>
        )}
      </div>
    </>
  );
}

export function CoachReview({ today, now }: { today: TodayResponse; now: Date }) {
  const ref = useRef<HTMLDialogElement>(null);
  const launch = useRef<HTMLButtonElement>(null);
  const [open, setOpen] = useState(false);
  useEffect(() => {
    if (new URLSearchParams(window.location.search).get("review") === "today") setOpen(true);
  }, []);
  useEffect(() => {
    const dialog = ref.current;
    if (open && dialog && !dialog.open) dialog.showModal();
    return () => {
      dialog?.close();
      if (dialog) launch.current?.focus({ preventScroll: true });
    };
  }, [open]);
  function close() {
    setOpen(false);
    launch.current?.focus({ preventScroll: true });
  }
  if (!canReview(today)) return null;
  return (
    <>
      <button ref={launch} className="dc-launch" aria-haspopup="dialog" onClick={() => setOpen(true)}>
        Today’s run
      </button>
      {open &&
        createPortal(
          <dialog ref={ref} className="dc-sheet" aria-labelledby="dc-heading" onCancel={close}>
            <div className="dc-row dc-head">
              <h1 id="dc-heading">
                Coach <span>· {shortDate(today.date)}</span>
              </h1>
              <button className="dc-close" onClick={close} aria-label="Back to chat">
                Chat <span aria-hidden="true">×</span>
              </button>
            </div>
            <Options today={today} now={now} close={close} />
          </dialog>,
          // Inside the app's frame, so the sheet gets the same look as the page.
          document.getElementById("app") ?? document.body,
        )}
    </>
  );
}

export function usePlanPreview(plan: PlanResponse, offset: number, ready: boolean) {
  const { draft, setDraft } = useDraft();
  const [busy, checking] = useState(false);
  const [issue, warn] = useState("");
  const active = useRef(draft);
  active.current = draft;
  useEffect(() => {
    active.current = draft;
    warn("");
    checking(false);
    return () => {
      active.current = null;
    };
  }, [draft]);
  const now = useReviewClock();
  if (!draft || !ready) return {};
  const { comparison, choice, unit, applied } = draft;
  const { before, options, keys } = comparison;
  const proposal = options[choice];
  const rows = proposal.days;
  const clear = () => setDraft(null);
  const valid = () =>
    localDate(new Date()) === before[0].date &&
    keys[offset] === weekKey(plan) &&
    !plan.meta.clientSnapshot?.failed &&
    !plan.meta.clientSnapshot?.refreshing &&
    (applied || Date.now() - draft.created < 5 * 60 * 1000);
  if (!valid() || localDate(now) !== before[0].date) {
    return {
      review: (
        <div role="status" className="dc-preview">
          <p>Plan changed or preview expired. The saved schedule is shown.</p>
          <Link className="dc-link" onClick={clear} href="/coach?review=today">
            Review again →
          </Link>
          <button className="btn-ghost" onClick={clear}>
            Dismiss
          </button>
        </div>
      ),
    };
  }
  // A swap may cross Monday. Re-read both schedules and Today through the
  // authenticated API before displaying either half of a new draft.
  async function apply(snapshot: Draft) {
    if (busy) return;
    checking(true);
    warn("");
    try {
      const [today, week, next] = await Promise.all(
        ["/today", "/plan?week_offset=0", "/plan?week_offset=1"].map(async (path) => {
          const response = await authenticatedFetch(path);
          if (!response.ok) throw new Error("Unavailable");
          return response.json();
        }),
      );
      if (active.current !== snapshot) return;
      const match = compareWeek(today, week, next, new Date(), false);
      if (
        !valid() ||
        !match ||
        match.keys.some((key, i) => key !== keys[i]) ||
        match.recommendation.info.stale !== comparison.recommendation.info.stale ||
        match.recommendation.info.hasSleep !== comparison.recommendation.info.hasSleep ||
        match.recommendation.pick !== comparison.recommendation.pick ||
        match.recommendation.rest !== comparison.recommendation.rest ||
        match.options[choice].blocked
      ) {
        warn("The schedule or readings changed. Go back to Coach for a fresh preview.");
        return;
      }
      setDraft({ ...snapshot, comparison: match, applied: true });
    } catch {
      if (active.current === snapshot) warn("Couldn’t recheck the schedule. Nothing changed. Try again.");
    } finally {
      if (active.current === snapshot) checking(false);
    }
  }
  const total = (days: PlanDay[]) =>
    distance(
      days.reduce((n, d) => n + runMeters(d), 0),
      unit,
    );
  const changed = rows.filter((d, i) => d !== before[i]);
  const draftDays = applied ? plan.days.map((d) => changed.find((c) => c.date === d.date) || d) : undefined;
  const showDay = (d: PlanDay) => {
    if (d.sessions.length !== 1) return <span>{sessionText(d, unit)}</span>;
    const s = d.sessions[0];
    return (
      <>
        <span>{s.sport === "rest" ? "Rest day" : s.title}</span>
        <b>
          {runMeters(d) ? distance(runMeters(d), unit) : s.durationMinutes ? s.durationMinutes + " min" : "—"}
        </b>
      </>
    );
  };
  const review = (
    <section className="dc-preview" aria-label="Coach plan comparison" data-applied={applied}>
      <header className="dc-row">
        <h1>{applied ? "Active draft" : "Next 7 days"}</h1>
        <span>
          {shortDate(before[0].date)} – {shortDate(before[6].date)}
        </span>
      </header>
      <div className="dc-summary" data-choice={choice}>
        <div>
          <span>
            {applied ? "Applied" : "Preview"} · {choice}
          </span>
          <strong>
            {changed.length === 0
              ? "No changes"
              : changed.length === 1
                ? "Today only"
                : changed.map((d) => weekdayShort(d.date)).join(" + ")}
          </strong>
        </div>
        <div className="dc-total">
          <span>{total(before) === total(rows) ? "Same distance" : "Total distance"}</span>
          <strong>
            {total(before) !== total(rows) && (
              <>
                <del>{total(before)}</del> <span aria-hidden="true">→</span>
                <span className="sr-only"> changes to </span>{" "}
              </>
            )}
            {total(rows)}
          </strong>
        </div>
      </div>
      {!applied ? (
        <ol className="dc-list">
          {rows.map((d, i) => {
            const diff = d !== before[i];
            return (
              <li
                key={d.date}
                className={diff ? "dc-changed" : ""}
                data-effort={sessionEffort(d.sessions[0] || {})}
              >
                {i > 0 && d.date === mondayStart(d.date) && <div className="dc-next">Next week</div>}
                <div className="dc-entry">
                  <time dateTime={d.date}>
                    {weekdayShort(d.date)} {Number(d.date.slice(-2))}
                  </time>
                  <div>
                    {diff && (
                      <del>
                        <span className="sr-only">Previously </span>
                        {sessionText(before[i], unit)}
                      </del>
                    )}
                    <div className="dc-new">
                      <i aria-hidden="true" />
                      {showDay(d)}
                    </div>
                  </div>
                </div>
              </li>
            );
          })}
        </ol>
      ) : (
        <p role="status" className="dc-applied">
          {changed.length
            ? changed.map((d) => weekdayShort(d.date) + " · " + sessionText(d, unit)).join(" / ")
            : "All seven days stay as planned."}
        </p>
      )}
      {issue && <p role="alert">{issue}</p>}
      <footer>
        <div className="dc-buttons">
          {applied ? (
            <button className="btn-ghost" onClick={clear}>
              Undo draft
            </button>
          ) : (
            <>
              <Link
                href="/coach?review=today"
                className="dc-link"
                onClick={() => {
                  clear();
                  if (issue) window.dispatchEvent(new Event("training-lab-data-refresh"));
                }}
              >
                Back to Coach
              </Link>
              <button className="btn" disabled={busy} onClick={() => void apply(draft)}>
                {busy ? "Rechecking…" : "Apply to draft"} <Arrow />
              </button>
            </>
          )}
        </div>
        <p className="dc-scope">
          This tab only. Refresh clears the draft. Your saved plan and Garmin stay unchanged.
        </p>
      </footer>
    </section>
  );
  return { review, draftDays };
}
