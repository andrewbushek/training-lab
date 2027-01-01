"use client";

import Link from "next/link";
import { TodayCall, useReviewClock } from "@/components/DailyCoach";
import { canReview, evidence } from "@/lib/daily-coach";
import { useState } from "react";
import { PhotoCredits } from "@/components/PhotoCard";
import { PlacePicture, RunPicture } from "@/components/RunPicture";
import { MapCredit } from "@/components/StreetMap";
import { NextRace } from "@/components/RaceCards";
import { RunningMileage } from "@/components/RunningMileage";
import { Shell } from "@/components/Shell";
import { TodayTrends } from "@/components/TrainingCharts";
import { Vo2Trend } from "@/components/Vo2Trend";
import { WeekLanes } from "@/components/WeekLanes";
import { useLab } from "@/lib/api";
import { catalog } from "@/lib/catalog";
import { EFFORT_LABEL, sessionEffort } from "@/lib/effort";
import { activityEffort, coachAboutHref, shortClock } from "@/components/SessionCard";
import { hours, miles, paceMi, signed, sportLabel } from "@/lib/format";
import { localToday, splitRaces } from "@/lib/races";
import { briefByline } from "@/lib/coach-notes";
import { dayTotal, isSideRun, mainSession } from "@/lib/day";
import type { ActivitySummary, MorningBrief, TodayResponse } from "@/lib/types";
import { degrees, HEAT_LABEL, type WeatherResponse } from "@/lib/weather";

const NO_WEATHER: WeatherResponse = { status: "loading", today: null, todayHeatPaceLabel: null, days: [] };

// Weather loads on its own so Today never waits on a forecast.
function TodayWeather({ rest }: { rest: boolean }) {
  const { data, source } = useLab<WeatherResponse>("/weather", NO_WEATHER);
  if (source !== "api") return null;
  const weather = data.today;
  if (!weather) {
    if (["not-configured", "location-needed", "availability-needed"].includes(data.status))
      return <p className="hero-weather is-setup"><Link href="/settings">Add your training location in Settings</Link> to see the weather and heat-adjusted paces here.</p>;
    return null;
  }
  if (rest) return <div className="hero-weather" data-heat={weather.level}>
    <p className="hero-weather-line"><strong>{HEAT_LABEL[weather.level]} today</strong><span>Up to {degrees(weather.highC)} around {weather.hottestHour}</span></p>
  </div>;
  return <div className="hero-weather" data-heat={weather.level}>
    <p className="hero-weather-line"><strong>{weather.start ? `Run around ${weather.start}` : HEAT_LABEL[weather.level]}</strong>
      <span>{weather.start ? `${degrees(weather.temperatureC)} then, ${degrees(weather.highC)} by ${weather.hottestHour}` : `up to ${degrees(weather.highC)} at ${weather.hottestHour}`}</span></p>
    {!rest && data.todayHeatPaceLabel ? <p className="hero-weather-pace">In this heat aim for <strong>{data.todayHeatPaceLabel}</strong></p> : null}
    <p className="hero-weather-advice">{weather.advice}</p>
  </div>;
}

function dayTitle(iso: string): string {
  const date = new Date(`${iso}T12:00:00Z`);
  return Number.isNaN(date.getTime()) ? iso : date.toLocaleDateString(undefined, { timeZone: "UTC", weekday: "long", day: "numeric", month: "short" });
}
function weekdayName(iso: string): string {
  const date = new Date(`${iso.slice(0, 10)}T12:00:00Z`);
  return Number.isNaN(date.getTime()) ? "an earlier day" : date.toLocaleDateString(undefined, { timeZone: "UTC", weekday: "long" });
}
function shortDay(iso: string): string {
  const date = new Date(`${iso.slice(0, 10)}T12:00:00Z`);
  return Number.isNaN(date.getTime()) ? iso : date.toLocaleDateString(undefined, { timeZone: "UTC", weekday: "short", day: "numeric", month: "short" });
}
function tone(score?: number | null): "good" | "watch" | "low" | undefined {
  if (score == null) return undefined;
  return score >= 75 ? "good" : score >= 55 ? "watch" : "low";
}
function Mic() { return <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true"><rect x="9" y="2" width="6" height="13" rx="3"/><path d="M5 10v2a7 7 0 0 0 14 0v-2M12 19v3"/></svg>; }
function Check() { return <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="m5 12 5 5 9-10"/></svg>; }

function activityStats(activity: ActivitySummary) {
  return <p className="stats">
    {activity.distanceMeters ? <span><strong>{miles(activity.distanceMeters)}</strong> <small>mi</small></span> : null}
    {activity.sport === "running" && activity.pacePerKmSeconds ? <span><strong>{paceMi(activity.pacePerKmSeconds)}</strong> <small>/mi</small></span> : <span><strong>{shortClock(activity.durationSeconds)}</strong></span>}
    {activity.avgHr ? <span><strong>{Math.round(activity.avgHr)}</strong> <small>bpm</small></span> : null}
  </p>;
}

// Coach's morning note. Plain reading, not a card: there is nothing to tap.
function Brief({ brief }: { brief: MorningBrief }) {
  return <section className="brief" data-call={brief.call} aria-label="Coach’s note for today">
    <h2>{brief.headline}</h2>
    {brief.body ? <p className="brief-body">{brief.body}</p> : null}
    <p className="brief-by">{briefByline(brief.createdAt, brief.sleepIncluded)}</p>
  </section>;
}

function Hero({ data, done }: { data: TodayResponse; done?: ActivitySummary }) {
  if (done) {
    const run = done.sport === "running", href = `/activity/?id=${encodeURIComponent(done.id)}`;
    // The big figure is the distance, or the time when there is no distance. Never say the time twice.
    const second = [
      run && done.pacePerKmSeconds ? `${paceMi(done.pacePerKmSeconds)} /mi` : done.distanceMeters ? shortClock(done.durationSeconds) : "",
      done.avgHr ? `${Math.round(done.avgHr)} bpm` : "",
    ].filter(Boolean);
    // The plain reading of pace and heart rate would only repeat the figures.
    const notes = [done.highlight.startsWith("Heart rate") ? "" : done.highlight, dayTotal(data.recent, data.date, miles)].filter(Boolean);
    return <article className="hero" data-effort={activityEffort(done)}>
      <div className="hero-picture"><Link href={href} aria-hidden="true" tabIndex={-1} /><RunPicture activity={done} slide /></div>
      <p className="hero-done"><Check />Done today</p>
      <h2>{done.name}</h2>
      <div className="hero-result">
        <p className="hero-figure"><span className="num">{done.distanceMeters ? miles(done.distanceMeters) : shortClock(done.durationSeconds)}</span>{done.distanceMeters ? <span className="hero-unit">mi</span> : null}</p>
        {second.length ? <p className="hero-pace">{second.map(part => <span key={part}>{part}</span>)}</p> : null}
      </div>
      {notes.map(note => <p className="hero-purpose" key={note}>{note}</p>)}
      <div className="hero-actions">
        <Link className="btn" href={href}>{run ? "See the run" : "See the session"}</Link>
        <Link className="btn-ghost" href={coachAboutHref(done)}><Mic />Tell Coach</Link>
      </div>
    </article>;
  }
  const session = data.session;
  const effort = session ? sessionEffort(session) : "rest";
  const rest = !session || session.sport === "rest";
  return <article className="hero" data-effort={effort}>
    <PlacePicture photo={data.trainingScene?.photo} />
    <p className="hero-label"><i className="effort-dot" aria-hidden="true" />Saved plan · {EFFORT_LABEL[effort]}</p>
    <h2>{session?.title || "Nothing on the plan"}</h2>
    {rest ? null : <p className="hero-figure">
      {session.sport === "strength" || !session.distanceMeters
        ? <><span className="num">{session.durationMinutes ?? "–"}</span><span className="hero-unit">min</span></>
        : <><span className="num">{miles(session.distanceMeters)}</span><span className="hero-unit">mi</span></>}
    </p>}
    {session?.paceLabel ? <p className="hero-pace">{session.paceLabel}</p> : null}
    {session?.purpose ? <p className="hero-purpose">{session.purpose}</p> : <p className="hero-purpose">{data.dek}</p>}
    {!rest && session.status !== "done" && session.workoutSteps?.length
      ? <ol className="hero-steps" aria-label="The session, step by step">{session.workoutSteps.map(step => <li key={step}>{step}</li>)}</ol> : null}
    <TodayWeather rest={rest} />
    <div className="hero-actions">
      <Link className="btn" href="/coach"><Mic />Talk to Coach</Link>
      <Link className="btn-ghost" href="/plan">{session?.sport === "strength" ? "See the exercises" : "See the week"}</Link>
    </div>
  </article>;
}

function Vitals({ data, staleSync }: { data: TodayResponse; staleSync: boolean }) {
  const sleep = data.sleep, wellness = data.wellness, load = data.load;
  // Garmin sends no recovery score on this connection. Its own recharge number
  // is Body Battery: the day's peak is how topped-up you were after the night.
  const battery = wellness?.bodyBatteryHigh ?? wellness?.bodyBatteryLatest ?? (wellness?.bodyBatteryEnd != null ? Number(wellness.bodyBatteryEnd) : null);
  const hrvDelta = wellness?.hrv != null && wellness?.hrvWeeklyAvg != null ? wellness.hrv - wellness.hrvWeeklyAvg : null;
  // The latest night or reading can be from an earlier day. Say so rather than pass it off as today's.
  const earlier = (iso?: string | null) => iso && iso.slice(0, 10) !== data.date ? `From ${weekdayName(iso)}` : null;
  const sleepFrom = earlier(sleep?.date), bodyFrom = earlier(wellness?.date);
  const stale = (from: string | null) => (from ? "" : undefined);
  return <section className="vitals" aria-label="Body and form">
    <Link className="vital" href="/recovery" data-stale={stale(sleepFrom)}><span className="vital-label">Sleep</span><strong className="num">{sleep?.overallScore ?? "–"}</strong><span className="vital-note">{sleepFrom ?? (sleep?.totalSleepSeconds ? hours(sleep.totalSleepSeconds) : "No sleep on file")}</span></Link>
    {!staleSync && !sleepFrom && sleep?.recoveryScore != null ? <Link className="vital" href="/recovery"><span className="vital-label">Recovery</span><strong className="num">{sleep?.recoveryScore ?? "–"}</strong><span className="vital-note" data-tone={tone(sleep?.recoveryScore)}>{sleep?.recoveryScore == null ? "Not scored" : sleep.recoveryScore >= 75 ? "Ready" : sleep.recoveryScore >= 55 ? "Go steady" : "Take it easy"}</span></Link>
      : <Link className="vital" href="/recovery" data-stale={stale(battery == null ? null : bodyFrom)}><span className="vital-label">Body Battery</span><strong className="num">{battery ?? "–"}</strong><span className="vital-note" data-tone={staleSync || bodyFrom ? undefined : tone(battery)}>{battery == null ? "Not synced yet" : bodyFrom ? bodyFrom : wellness?.bodyBatteryHigh != null ? (wellness.bodyBatteryLatest != null ? `Peak today, now ${wellness.bodyBatteryLatest}` : "Peak today") : "Latest reading"}</span></Link>}
    <Link className="vital" href="/recovery"><span className="vital-label">HRV</span><strong className="num">{wellness?.hrv ?? "–"}</strong><span className="vital-note" data-tone={staleSync || bodyFrom || hrvDelta == null ? undefined : hrvDelta >= -3 ? "good" : "watch"}>{wellness?.hrvWeeklyAvg != null ? `7-day avg ${wellness.hrvWeeklyAvg}` : "ms overnight"}</span></Link>
    <Link className="vital" href="/load"><span className="vital-label">Form</span><strong className="num">{staleSync || load?.date !== data.date || load.tsb == null ? "–" : signed(load.tsb)}</strong><span className="vital-note">{staleSync || load?.date !== data.date ? "Awaiting current data" : load?.tsbLabel || "Fitness minus fatigue"}</span></Link>
    <Link className="vital" href="/fitness"><span className="vital-label">VO2 max</span><strong className="num">{data.vo2max ? data.vo2max.value.toFixed(data.vo2max.value % 1 ? 1 : 0) : "–"}</strong><span className="vital-note" data-tone={data.vo2max?.change28 == null ? undefined : data.vo2max.change28 >= 0 ? "good" : "watch"}>{!data.vo2max ? "Needs a few steady runs" : data.vo2max.change28 == null ? (data.vo2max.source === "estimate" ? "App estimate" : `As of ${shortDay(data.vo2max.date)}`) : `${signed(data.vo2max.change28, 1)} in 4 weeks${data.vo2max.source === "estimate" ? ", estimate" : ""}`}</span></Link>
    <Link className="vital" href="/recovery"><span className="vital-label">Resting heart rate</span><strong className="num">{wellness?.restingHeartRate ?? "–"}</strong><span className="vital-note">beats per minute</span></Link>
  </section>;
}

function Trends({ data }: { data: TodayResponse }) {
  // Charts and the full history load only when opened, so Today paints fast.
  const [open, setOpen] = useState(false);
  return <details className="trends" onToggle={event => setOpen((event.target as HTMLDetailsElement).open)}>
    <summary>Trends</summary>
    {open ? <TrendCharts data={data} /> : null}
  </details>;
}
function TrendCharts({ data }: { data: TodayResponse }) {
  const activities = useLab("/activities", catalog.activities);
  return <>
    {data.runningMileage && <RunningMileage mileage={data.runningMileage} />}
    <TodayTrends data={data} activities={activities.source === "api" && activities.data.meta.sample === data.meta.sample ? activities.data.activities : null} />
    <Vo2Trend />
  </>;
}

export default function TodayPage() {
  const { data, source } = useLab<TodayResponse>("/today", catalog.today);
  const now = useReviewClock();
  const info = evidence(data, now);
  const today = mainSession(data.recent, data.date);
  const raceToday = localToday();
  const nextRace = splitRaces(data.raceBoard?.races ?? [], raceToday).upcoming[0];
  // A warm-up or cool-down belongs to its run. The full log lists every one.
  const earlier = data.recent.filter(activity => activity !== today && !isSideRun(activity, data.recent)).slice(0, 3);
  const pictured = today ? [today, ...earlier] : earlier;
  const ready = source === "api" || source === "sample";
  return (
    <Shell meta={data.meta} source={source} title={dayTitle(ready ? data.date : raceToday)} note={ready ? data.phase.name : undefined}>
      {source === "loading" ? null : (
        <div className="today">
          {source === "api" && canReview(data) ? <TodayCall today={data} now={now} dateLabel={dayTitle(data.date)} /> : <>
            <header className="today-top in-header"><h1>{dayTitle(data.date)}</h1><p>{data.phase.name}</p></header>
            {data.brief?.headline && data.brief.date === data.date && !info.stale ? <Brief brief={data.brief} /> : null}
            <Hero data={data} done={today} />
          </>}
          {data.week?.days?.length ? <WeekLanes week={data.week} /> : null}
          {nextRace ? <NextRace race={nextRace} today={raceToday} trainingScene={data.raceBoard?.trainingScene} href="/races" /> : null}
          <Vitals data={data} staleSync={info.stale} />
          {data.flags.length ? <section aria-label="Things to watch">
            <div className="section-head" style={{ marginTop: 0 }}><h2>Worth a look</h2><Link href="/coach">Ask Coach</Link></div>
            {data.flags.map(flag => <div className="flag" key={flag.id}><strong>{flag.title}</strong><p>{flag.detail}</p></div>)}
          </section> : null}
          {earlier.length ? <section aria-label="Recent training">
            <div className="section-head" style={{ marginTop: 0 }}><h2>Recent</h2><Link href="/activities">Full log</Link></div>
            <div className="recent-list">
              {earlier.map(activity => <Link className="run-card" key={activity.id} href={`/activity/?id=${encodeURIComponent(activity.id)}`}>
                <RunPicture activity={activity} tall={136} />
                <div><p className="when">{shortDay(activity.date)} · {sportLabel(activity.sport)}</p><h3>{activity.name}</h3>{activityStats(activity)}</div>
              </Link>)}
            </div>
          </section> : null}
          <Trends data={data} />
          <footer>
            {pictured.some(activity => activity.route && activity.startLat != null) ? <MapCredit /> : null}
            <PhotoCredits photos={[...pictured.map(activity => activity.scene?.photo), today ? null : data.trainingScene?.photo, nextRace && (nextRace.scene ?? data.raceBoard?.trainingScene)?.photo]} />
          </footer>
        </div>
      )}
    </Shell>
  );
}
