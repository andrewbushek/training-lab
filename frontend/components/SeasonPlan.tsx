"use client";

import { useState } from "react";
import { postJson } from "@/lib/api";
import { monthMarks } from "@/lib/chart-data";
import { shortDate } from "@/lib/format";
import type { PlanResponse, SeasonView, SeasonWeek } from "@/lib/types";

const PHASE_LABEL: Record<SeasonWeek["phase"], string> = {
  base: "Base", build: "Build", peak: "Peak", taper: "Taper", race: "Race week",
};

function g(value: number) {
  return Number.isInteger(value) ? String(value) : value.toFixed(1);
}

/** The road to race day: every week from now to the race, written by Coach. */
export function SeasonPlan({ season, source, onBuilt }: {
  season?: SeasonView;
  source: "loading" | "sample" | "api" | "error";
  onBuilt: (plan: PlanResponse) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  if (!season || (!season.available && !season.raceDate)) return null;
  const race = season.raceName || "race day";

  async function build() {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      onBuilt(await postJson<PlanResponse>("/season", {}));
      window.dispatchEvent(new Event("training-lab-data-refresh"));
    } catch (err) {
      // The plan is saved on the server even if the phone dropped the wait.
      window.dispatchEvent(new Event("training-lab-data-refresh"));
      setError(`${err instanceof Error ? err.message : "Coach could not write the plan."} If you left the app while it was working, pull down to refresh: it may have finished.`);
    } finally {
      setBusy(false);
    }
  }

  const buildButton = (label: string, primary: boolean) => (
    <button type="button" className={primary ? "btn" : "btn-ghost"} disabled={busy || source !== "api" || !season.canBuild} onClick={() => void build()}>
      {busy ? "Coach is writing it…" : label}
    </button>
  );
  const waiting = busy ? <p className="season-status" role="status">Coach is working back from race day. This takes a minute or two; keep the app open.</p> : null;
  const failed = error ? <p className="error" role="alert">{error}</p> : null;

  if (!season.available || !season.weeks?.length) {
    return (
      <section className="season season-empty" aria-labelledby="season-title">
        <h2 id="season-title">Road to {race}</h2>
        <p>{season.stale
          ? "Your race or goal changed since the season plan was written, so the weeks below are back to automatic."
          : "There is no season plan yet, so each week just repeats your recent mileage."} Coach can map every week from now to {season.raceDate ? shortDate(season.raceDate) : "race day"}: where the miles build, where they ease, and the key session each week.</p>
        {season.coachEnabled ? buildButton(season.stale ? "Rewrite my season plan" : "Build my plan to race day", true) : <p className="quiet">Coach is not connected, so a season plan cannot be written.</p>}
        {waiting}{failed}
      </section>
    );
  }

  const weeks = season.weeks;
  const peak = Math.max(...weeks.map(week => week.miles), 1);
  const current = weeks.find(week => week.weekStart === season.currentWeekStart);
  // Only month names go under the bars. Exact dates are in the list below.
  const months = monthMarks(weeks.map(week => week.weekStart));
  return (
    <section className="season" aria-labelledby="season-title">
      <h2 id="season-title">Road to {race}</h2>
      <p className="season-where">
        {season.weekNumber ? <>Week {season.weekNumber} of {season.totalWeeks}{current ? <> · {PHASE_LABEL[current.phase]}</> : null}. </> : null}
        Builds to <strong>{g(season.peakMiles ?? peak)} mi</strong> a week and a <strong>{g(season.peakLongRunMiles ?? 0)} mi</strong> long run.
      </p>
      <div className="season-chart" role="img" aria-label={`Planned weekly miles from now to race day, peaking at ${g(peak)} miles.`}>
        {weeks.map((week, index) => (
          <div key={week.weekStart} className="season-bar" data-phase={week.phase} data-down={week.downWeek ? "" : undefined} data-current={week.weekStart === season.currentWeekStart ? "" : undefined}>
            <span className="season-bar-miles">{Math.round(week.miles)}</span>
            <span className="season-bar-track"><span className="season-bar-fill" style={{ height: `${Math.max(6, Math.round((week.miles / peak) * 100))}%` }} /></span>
            <span className="season-bar-date">{months[index]}</span>
          </div>
        ))}
      </div>
      <p className="season-key"><span data-key="current">This week</span><span data-key="down">Lighter week</span><span data-key="taper">Taper and race</span></p>
      {season.summary ? <p>{season.summary}</p> : null}
      {season.goalRead ? <div className="season-read"><h3>Coach’s read on the goal</h3><p>{season.goalRead}</p></div> : null}
      <details className="season-weeks">
        <summary>Every week to race day</summary>
        <p className="quiet">These are source workouts. The daily schedule below counts warm-up, recoveries and cool-down, preserves timed reps, and rebalances compatible easy miles. Follow its prescribed times or distances and weather-adjusted paces; a workout that cannot fit is marked for review.</p>
        <ol>
          {weeks.map(week => (
            <li key={week.weekStart} data-current={week.weekStart === season.currentWeekStart ? "" : undefined}>
              <div className="season-week-head">
                <strong>{shortDate(week.weekStart)}</strong>
                <span>{PHASE_LABEL[week.phase]}{week.downWeek ? ", lighter" : ""}</span>
                <span className="season-week-miles">{g(week.miles)} mi</span>
              </div>
              {week.longRunMiles > 0 ? <p className="season-week-line">Long run {g(week.longRunMiles)} mi</p> : null}
              {week.workout && week.workout.toLowerCase() !== "none" ? <p className="season-week-line">Source workout: {week.workout}</p> : null}
              {week.focus ? <p className="season-week-focus">{week.focus}</p> : null}
            </li>
          ))}
        </ol>
      </details>
      <details className="season-about">
        <summary>How this plan is kept safe</summary>
        <p>Coach wrote these weeks from your recent running, your best marathon build and your goal. The app then applies fixed limits: no week more than 10% (or 3 miles) above your biggest so far, no long run more than 2 miles past your longest, and a taper before the race.</p>
        {season.limitNotes?.length ? <ul>{season.limitNotes.map(note => <li key={note}>{note}</li>)}</ul> : <p>Nothing needed trimming.</p>}
        <p>A week still eases off on its own if your recovery reads low. Ask for a different total for any one week through Coach; it applies to that week only.</p>
        {season.createdAt ? <p className="quiet">Written {shortDate(season.createdAt.slice(0, 10))}.</p> : null}
      </details>
      {season.courseIsNew ? <p className="season-status">The app now has this race’s course. Rewrite the plan and Coach will train you for it.</p> : null}
      <div className="season-actions">{buildButton("Rewrite from today", Boolean(season.courseIsNew))}</div>
      {waiting}{failed}
    </section>
  );
}
