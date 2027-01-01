"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { EffortChart } from "@/components/Charts";
import { Course, SplitBars, hasPaceRange } from "@/components/Course";
import { PhotoCard, PhotoCredit } from "@/components/PhotoCard";
import { SessionCard, VERDICT_LABEL, activityEffort, activityKind, coachAboutHref, shortClock } from "@/components/SessionCard";
import { Shell } from "@/components/Shell";
import { putJson, useLab } from "@/lib/api";
import { startPoint } from "@/lib/route-fit";
import { catalog } from "@/lib/catalog";
import sampleDetails from "@/data/activity-details.json";
import { dayWithYear, feet, km, miles, mph, paceMi, signed } from "@/lib/format";
import { activitySport } from "@/lib/sport-style";
import type { ActivityDetail, Meta } from "@/lib/types";

type Fact = { label: string; value: string; unit?: string; hint?: string };
type Loaded = { meta: Meta; activity: ActivityDetail };

function fullDay(iso: string): string {
  const date = new Date(`${iso.slice(0, 10)}T12:00:00Z`);
  return Number.isNaN(date.getTime()) ? iso : date.toLocaleDateString(undefined, { timeZone: "UTC", weekday: "long", day: "numeric", month: "long", year: "numeric" });
}
const fahrenheit = (celsius: number) => Math.round((celsius * 9) / 5 + 32);
const whole = (value?: number | null) => (value == null ? null : String(Math.round(value)));

function Mic() { return <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true"><rect x="9" y="2" width="6" height="13" rx="3"/><path d="M5 10v2a7 7 0 0 0 14 0v-2M12 19v3"/></svg>; }
function Back() { return <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="m14 6-6 6 6 6"/></svg>; }

function Facts({ items, label, strip = false }: { items: Fact[]; label: string; strip?: boolean }) {
  if (!items.length) return null;
  return (
    <dl className={strip ? "act-facts is-strip" : "act-facts"} aria-label={label} style={strip ? ({ "--count": Math.min(items.length, 4) } as React.CSSProperties) : undefined}>
      {items.map((item) => (
        <div key={item.label}>
          <dt>{item.label}</dt>
          <dd><strong>{item.value}</strong>{item.unit ? <small> {item.unit}</small> : null}</dd>
          {item.hint ? <dd className="act-hint">{item.hint}</dd> : null}
        </div>
      ))}
    </dl>
  );
}

// What this run was. Coach reads each run after a refresh; the runner can overrule it.
function RunRead({ id, activity, live, onSaved }: { id: string; activity: ActivityDetail; live: boolean; onSaved: (next: Loaded) => void }) {
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const verdict = activity.verdict || null;
  async function call(hard: boolean | null) {
    if (saving || !live) return;
    setSaving(true);
    setError("");
    try {
      const next = await putJson<Loaded>(`/activities/${encodeURIComponent(id)}/effort`, { hard });
      if (next?.activity) onSaved(next);
      window.dispatchEvent(new Event("training-lab-data-refresh"));
    } catch {
      setError("Couldn’t save that. Check your connection and try again.");
    } finally {
      setSaving(false);
    }
  }
  const off = saving || !live;
  return (
    <section className="run-read" aria-labelledby="run-read-title">
      <h2 id="run-read-title">What this run was</h2>
      {verdict ? (
        <>
          <div className="run-read-kind">
            <i className="effort-dot" aria-hidden="true" />
            <span className="run-read-label">{VERDICT_LABEL[verdict.kind] || "Run"}</span>
            <span className="run-read-source">{verdict.source === "you" ? "Your call" : verdict.source === "evidence" ? "Recorded evidence" : "Coach’s read"}</span>
          </div>
          {verdict.summary ? <p className="run-read-summary">{verdict.summary}</p> : null}
          {verdict.reason ? <p className="run-read-reason">{verdict.reason}</p> : null}
        </>
      ) : <p className="run-read-summary">Coach hasn’t read this run yet. It will after the next refresh.</p>}
      <div className="run-read-choices" role="group" aria-label="Change what this run was">
        <button type="button" className="btn-ghost" aria-pressed={verdict?.hard === true} disabled={off} onClick={() => void call(true)}>It was a hard session</button>
        <button type="button" className="btn-ghost" aria-pressed={verdict?.hard === false} disabled={off} onClick={() => void call(false)}>It was an easy run</button>
      </div>
      {verdict?.source === "you" ? <button type="button" className="run-read-reset" disabled={off} onClick={() => void call(null)}>Let Coach read it again</button> : null}
      {saving ? <p className="run-read-status" role="status">Saving…</p> : null}
      {error ? <p className="run-read-error" role="alert">{error}</p> : null}
    </section>
  );
}

export function ActivityScreen({ id }: { id: string }) {
  const fallback = (sampleDetails as unknown as Record<string, { meta: Meta; activity: ActivityDetail }>)[id] || {
    meta: catalog.meta,
    activity: null as ActivityDetail | null,
  };
  const { data: loaded, source } = useLab(`/activities/${encodeURIComponent(id)}`, fallback);
  // After the runner changes what a run was, show the server's answer at once.
  // It steps aside when the page's own fresh copy arrives.
  const [saved, setSaved] = useState<Loaded | null>(null);
  const loadedAtSave = useRef<unknown>(null);
  useEffect(() => {
    const snapshot = loaded.meta?.clientSnapshot;
    if (saved && loaded !== loadedAtSave.current && !snapshot?.refreshing && !snapshot?.failed) setSaved(null);
  }, [loaded, saved]);
  const data = saved || loaded;
  const activity = "activity" in data ? data.activity : null;
  if (!activity) {
    return (
      <Shell meta={catalog.meta} source={source}>
        {source === "loading" ? <p className="empty">Loading this session…</p> : (
          <div className="log-empty">
            <p>We could not find that session. It may not have synced yet.</p>
            <Link className="btn-ghost" href="/activities">Back to the training log</Link>
          </div>
        )}
      </Shell>
    );
  }

  const running = activity.sport === "running";
  const photo = activity.scene?.photo;
  const sport = activitySport(activity);
  const effort = activityEffort(activity);
  const hasRoute = (activity.polyline?.length || 0) > 1;
  const start = startPoint(activity.startLat, activity.startLon);
  const hasDistance = activity.distanceMeters > 0;
  // The detail feed carries full splits; the summary list carries bare paces.
  const paces = activity.splitPaces?.length ? activity.splitPaces : (activity.splits || []).map((split) => split.pacePerKmSeconds || 0);
  const noun = running ? "run" : sport === "cycling" ? "ride" : "session";
  const adjusted = running && activity.adjPacePerKmSeconds && activity.pacePerKmSeconds && Math.abs(activity.adjPacePerKmSeconds - activity.pacePerKmSeconds) >= 2;

  // The three figures beside the big one.
  const headline: Fact[] = [];
  if (hasDistance) headline.push({ label: "Time", value: shortClock(activity.durationSeconds) });
  if (hasDistance && running) headline.push({ label: "Pace per mile", value: paceMi(activity.pacePerKmSeconds), hint: adjusted ? `${paceMi(activity.adjPacePerKmSeconds)} heat-adjusted` : undefined });
  else if (hasDistance) headline.push({ label: "Miles per hour", value: mph(activity.distanceMeters, activity.durationSeconds) });
  if (activity.avgHr) headline.push({ label: "Heart rate", value: String(Math.round(activity.avgHr)), hint: activity.maxHr ? `Peak ${Math.round(activity.maxHr)}` : undefined });
  if (!hasDistance && activity.trainingLoad) headline.push({ label: "Training load", value: String(Math.round(activity.trainingLoad)) });
  if (!hasDistance && activity.calories) headline.push({ label: "Calories", value: String(Math.round(activity.calories)) });

  const more: Fact[] = [];
  const form: Fact[] = [];
  if (activity.elevationGain != null) more.push({ label: "Climbing", value: feet(activity.elevationGain), unit: "ft" });
  if (hasDistance && activity.trainingLoad) more.push({ label: "Load", value: String(Math.round(activity.trainingLoad)), hint: activity.trainingEffectLabel || undefined });
  if (hasDistance && activity.calories) more.push({ label: "Calories", value: String(Math.round(activity.calories)) });
  if (activity.avgPower) more.push({ label: "Power", value: String(Math.round(activity.avgPower)), unit: "W", hint: activity.normPower ? `Normalized ${Math.round(activity.normPower)} W` : undefined });
  if (activity.cadence) form.push({ label: "Cadence", value: String(Math.round(activity.cadence)), unit: "steps/min" });
  if (activity.strideLengthM) form.push({ label: "Stride", value: activity.strideLengthM.toFixed(2), unit: "m" });
  if (activity.groundContactMs) form.push({ label: "Ground contact", value: String(Math.round(activity.groundContactMs)), unit: "ms" });
  if (activity.verticalOscCm) form.push({ label: "Bounce", value: activity.verticalOscCm.toFixed(1), unit: "cm", hint: "Vertical oscillation" });

  const weather: Fact[] = [];
  if (activity.tempC != null) weather.push({ label: "Temperature", value: String(fahrenheit(activity.tempC)), unit: "°F", hint: `${Math.round(activity.tempC)} °C` });
  if (activity.dewPointC != null) weather.push({ label: "Dew point", value: String(fahrenheit(activity.dewPointC)), unit: "°F", hint: `${Math.round(activity.dewPointC)} °C` });
  if (activity.humidityPct != null) weather.push({ label: "Humidity", value: String(Math.round(activity.humidityPct)), unit: "%" });
  if (activity.windKph != null) weather.push({ label: "Wind", value: String(Math.round(activity.windKph * 0.621371)), unit: "mph" });

  const context = activity.context;
  const morning: Fact[] = [];
  if (context?.sleepScore != null) morning.push({ label: "Sleep score", value: String(context.sleepScore), hint: context.sleepHours ? `${context.sleepHours.toFixed(1)} hours` : undefined });
  if (context?.bodyBattery != null) morning.push({ label: "Body Battery", value: String(context.bodyBattery), hint: "Highest that day" });
  if (context?.hrv != null) morning.push({ label: "HRV", value: String(context.hrv), unit: "ms" });
  if (context?.restingHeartRate != null) morning.push({ label: "Resting heart rate", value: String(context.restingHeartRate), unit: "bpm" });
  if (context?.load) {
    morning.push({ label: "Form", value: signed(context.load.tsb), hint: "Fitness minus fatigue (TSB)" });
    morning.push({ label: "Fitness", value: whole(context.load.ctl) || "–", hint: "Long-term load (CTL)" });
    if (context.load.acwr != null) morning.push({ label: "Load ratio", value: context.load.acwr.toFixed(2), hint: "This week against the last four (ACWR)" });
  }

  const zones = activity.zones?.shares.filter((zone) => zone.share > 0.004) || [];
  const similarNote = (seconds?: number) => {
    if (seconds == null) return undefined;
    if (seconds === 0) return `Same pace as this ${noun}`;
    return `${Math.abs(seconds)} sec per mile ${seconds > 0 ? "slower" : "faster"} than this ${noun}`;
  };

  return (
    <Shell meta={data.meta} source={source}>
      <article className="act" data-effort={effort} data-route={hasRoute ? "yes" : "no"}>
        <header className="act-top">
          <Link className="act-back" href="/activities"><Back /><span>Training log</span></Link>
          {photo ? (
            <PhotoCard photo={photo} caption={photo.subject} chip={<><i className="effort-dot" aria-hidden="true" />{activityKind(activity)}</>}
              figure={hasDistance ? <p className="photo-figure" data-long={miles(activity.distanceMeters, 2).length > 4 ? "" : undefined}><strong>{miles(activity.distanceMeters, 2)}</strong><span>miles</span></p> : null}>
              <h1>{activity.name}</h1>
              <p className="dotted"><span>{dayWithYear(activity.date)}</span>{hasDistance ? <span>{km(activity.distanceMeters)} km</span> : null}</p>
            </PhotoCard>
          ) : <>
            <h1>{activity.name}</h1>
            <p className="act-when"><i className="effort-dot" aria-hidden="true" /><span>{fullDay(activity.date)} · {activityKind(activity)}</span></p>
          </>}
        </header>

        <div className="act-lead">
          {hasRoute ? <Course polyline={activity.polyline} paces={paces} start={start} label={`Route of ${activity.name}${hasPaceRange(paces) ? ", colored by pace" : ""}`} /> : null}
          <div className="act-summary">
            {photo && hasDistance ? null : <p className="act-figure">
              {hasDistance
                ? <><span className="num">{miles(activity.distanceMeters, 2)}</span><span className="act-unit">mi</span><span className="act-aside">{km(activity.distanceMeters)} km</span></>
                : <><span className="num">{shortClock(activity.durationSeconds)}</span><span className="act-unit">time</span></>}
            </p>}
            {headline.length ? (
              <dl className="act-headline" aria-label="Headline numbers">
                {headline.map((item) => (
                  <div key={item.label}>
                    <dt>{item.label}</dt>
                    <dd className="num">{item.value}</dd>
                    {item.hint ? <dd className="act-hint">{item.hint}</dd> : null}
                  </div>
                ))}
              </dl>
            ) : null}
            {running ? <RunRead id={id} activity={activity} live={source === "api"} onSaved={(next) => { loadedAtSave.current = loaded; setSaved(next); }} /> : null}
            {activity.highlight ? <p className="act-read">{activity.highlight}</p> : null}
            {!hasRoute && activity.routeState ? <p className="act-read">{activity.routeState === "waiting" ? "The map is still to come. The app asks Garmin for this route again with every sync." : "No map, because Garmin has no route for this session."}</p> : null}
            <div className="act-actions">
              <Link className="btn" href={coachAboutHref(activity)}><Mic />Talk to Coach about this {noun}</Link>
            </div>
          </div>
        </div>

        {activity.flags?.length ? (
          <section className="act-section" aria-label="Things to watch">
            <h2>Worth a look</h2>
            {activity.flags.map((flag) => (
              <div className="flag" key={flag.id}>
                <strong>{flag.title}</strong>
                <p>{flag.detail}</p>
              </div>
            ))}
          </section>
        ) : null}

        <Facts items={more.slice(0, 4)} label="More numbers" strip />

        {running && activity.splits?.length ? (
          <section className="act-section">
            <h2>Splits</h2>
            <FinishStory splits={activity.splits} steady={!hasPaceRange(paces)} />
            <SplitBars splits={activity.splits} pace={paceMi} />
          </section>
        ) : null}

        {activity.reps?.length ? (
          <section className="act-section">
            <h2>Reps</h2>
            <div className="split-table rep-table">
              <div className="rep-row split-head" aria-hidden="true"><span>Piece</span><span>Distance</span><span>Pace /mi</span><span>Heart rate</span></div>
              <ol className="split-list">
                {activity.reps.map((rep) => (
                  <li key={rep.label}>
                    <div className="rep-row" data-kind={rep.kind}>
                      <span className="rep-name">{rep.label}</span>
                      <span>{miles(rep.distanceMeters, 2)} mi</span>
                      <span className="split-pace">{paceMi(rep.pacePerKmSeconds)}<span className="sr-only"> per mile</span></span>
                      <span className="split-hr">{rep.hr ?? "–"}<span className="sr-only"> beats per minute</span></span>
                    </div>
                  </li>
                ))}
              </ol>
            </div>
          </section>
        ) : null}

        {activity.weatherSentence || weather.length ? (
          <section className="act-section">
            <h2>Conditions</h2>
            {activity.weatherSentence ? <p className="act-read">{activity.weatherSentence}</p> : null}
            <Facts items={weather} label="Weather" />
          </section>
        ) : null}

        {morning.length ? (
          <section className="act-section">
            <h2>That morning</h2>
            <Facts items={morning} label="Sleep, recovery and training load that day" />
          </section>
        ) : null}

        {form.length ? (
          <section className="act-section">
            <h2>Running form</h2>
            <Facts items={form} label="Running form" />
          </section>
        ) : null}

        {(activity.series?.length || 0) >= 4 ? <div className="act-chart"><EffortChart series={activity.series || []} /></div> : null}

        {zones.length ? (
          <section className="act-section">
            <h2>Heart rate zones</h2>
              <div className="zone-block">
                <div className="zone-bar" role="img" aria-label={zones.map((zone) => `Zone ${zone.zone.replace(/\D/g, "")} ${Math.round(zone.share * 100)} percent`).join(", ")}>
                  {zones.map((zone) => <i key={zone.zone} data-zone={zone.zone} style={{ flexGrow: Math.max(zone.share, 0.03) }} />)}
                </div>
                <ul className="zone-key">
                  {(activity.zones?.shares || []).map((zone) => (
                    <li key={zone.zone} data-empty={zone.share > 0.004 ? undefined : "yes"}>
                      <span className="zone-item"><i data-zone={zone.zone} aria-hidden="true" /><span>Zone {zone.zone.replace(/\D/g, "")}</span><strong>{Math.round(zone.share * 100)}%</strong></span>
                    </li>
                  ))}
                </ul>
              </div>
          </section>
        ) : null}

        {activity.similar?.length ? (
          <section className="act-section">
            <h2>Similar {running ? "runs" : sport === "cycling" ? "rides" : "sessions"}</h2>
            <div className="log-list">
              {activity.similar.map((other) => <SessionCard key={other.id} activity={other} note={similarNote(other.paceDeltaSecondsPerMile)} showYear />)}
            </div>
          </section>
        ) : null}

        <details className="act-method">
          <summary>About these numbers</summary>
          {hasRoute ? <p>{start ? "The streets come from OpenFreeMap, a free map service. It sees which map squares are loaded, so roughly which neighborhood, and your internet address, as any website does. It never gets the route, its name or your account." : "This activity has no recorded start point, so its route is drawn without a street map."}</p> : null}
          {photo ? <p>Photo: <PhotoCredit photo={photo} /></p> : null}
          {hasRoute && hasPaceRange(paces) ? <p>Route and split colors compare each kilometre with the typical pace for this {noun}. Bolder is faster; grey is slower.</p> : null}
          {adjusted ? <p>Heat-adjusted pace takes the estimated effect of heat and humidity out of the pace.</p> : null}
          {activity.splitsSource === "samples" ? <p>Garmin does not share its own splits with this app, so each kilometre is worked out from the watch&rsquo;s recorded distance and time.</p> : null}
          {activity.splitsSource === "series" ? <p>Garmin does not share its own splits with this app, so these are estimated from the saved pace trace. A kilometre can be off by a few seconds.</p> : null}
          {activity.zones?.note ? <p>Heart rate zones: {activity.zones.note}</p> : null}
          {activity.similar?.length ? <p>Similar {noun === "session" ? "sessions" : `${noun}s`} are the same sport and within about 18% of this distance.</p> : null}
          {context?.load ? <p>Form, Fitness and Load ratio are the values for the day of this {noun}.</p> : null}
        </details>
      </article>
    </Shell>
  );
}

// Compares the last 5 km with everything before it.
function FinishStory({ splits, steady }: { splits: ActivityDetail["splits"]; steady: boolean }) {
  const paced = splits.filter((split) => split.pacePerKmSeconds);
  // A short final piece is not a kilometre; leave it out of the comparison.
  if (paced.length && (paced[paced.length - 1].distanceMeters ?? 1000) < 500) paced.pop();
  if (paced.length < 6) return null;
  const tail = paced.slice(-5);
  const head = paced.slice(0, paced.length - 5);
  const avg = (rows: typeof paced) => rows.reduce((sum, row) => sum + (row.pacePerKmSeconds || 0), 0) / rows.length;
  const open = avg(head);
  const close = avg(tail);
  const delta = Math.round((open - close) * 1.609344);
  // Splits are stored per kilometre; say the distances in miles.
  const span = (rows: typeof paced) => `${miles(rows.reduce((sum, row) => sum + (row.distanceMeters ?? 1000), 0), 1)} miles`;
  const finish = delta >= 8;
  return (
    <p className="act-read">
      {finish || steady ? <><strong>{finish ? "Fast finish." : "Even effort."}</strong>{" "}</> : null}
      {finish
        ? `The first ${span(head)} averaged ${paceMi(open)} per mile. The last ${span(tail)} averaged ${paceMi(close)}, which is ${delta} seconds per mile faster.`
        : `The first ${span(head)} averaged ${paceMi(open)} per mile and the last ${span(tail)} averaged ${paceMi(close)}.${steady ? " Pace stayed near the average the whole way." : ""}`}
    </p>
  );
}
