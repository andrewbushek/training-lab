"use client";

import Link from "next/link";
import { WeekSchedule } from "./WeekSchedule";
import { WeekLanes } from "./WeekLanes";
import { dayShift } from "@/lib/chart-data";
import { shortDate } from "@/lib/format";
import { VoiceCapture } from "@/components/MediaCapture";

import { useEffect, useRef, useState } from "react";
import { PlanWeekChart } from "@/components/TrainingCharts";
import { postJson } from "@/lib/api";
import { km, miles } from "@/lib/format";
import type { PlanPreferences, PlanResponse } from "@/lib/types";
import { PLAN_DAYS as DAYS, STRENGTH_DEFAULT_SESSIONS, planDraftPayload, toPlanDraft, type PlanDraft } from "@/lib/plan-draft";
import { TrainingFuelIdeas } from "@/components/TrainingFuelIdeas";
import { SeasonPlan } from "@/components/SeasonPlan";
import { WeekReview } from "@/components/WeekReview";
import "./plan-editor.css";

export function PlanEditor({ data, source, draftDays, weekOffset=0, onWeekChange }: {
  draftDays?: PlanResponse["days"];
  weekOffset?: number;
  onWeekChange?: (offset:number)=>void;
  data: PlanResponse;
  source: "loading" | "sample" | "api" | "error";
}) {
  const [draft, setDraft] = useState<PlanDraft | null>(null);
  const [dirty, setDirty] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [offerMessage, setOfferMessage] = useState("");
  const [reviewMessage,setReviewMessage] = useState("");
  const [reviewBusy,setReviewBusy] = useState(false);
  const reviewId = useRef<string | null>(null);
  const reviewLock = useRef(false);
  const [savedPlan, setSavedPlan] = useState<PlanResponse | null>(null);
  const editing = useRef(false);
  const saving = useRef(false);

  useEffect(() => {
    if (source === "api" && data.preferences && !editing.current) {
      setDraft(toPlanDraft(data.preferences));
      setSavedPlan(null);
    }
  }, [data, source]);

  const shown = savedPlan || data;
  // The overlay is presentation-only. All editor controls and writes use the saved plan.
  const overlay = !savedPlan && draftDays;
  const schedule = overlay ? { ...shown, days: overlay } : shown;
  const pr = shown.prComparison;

  function change(next: Partial<PlanDraft>) {
    setDraft((current) => current ? { ...current, ...next } : current);
    editing.current = true;
    setDirty(true);
    setMessage("");
    setError("");
  }

  async function save(event: React.FormEvent) {
    event.preventDefault();
    if (!draft || saving.current) return;
    let payload: PlanPreferences;
    try {
      payload = planDraftPayload(draft);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Check your planned distances.");
      return;
    }
    saving.current = true;
    setBusy(true);
    setError("");
    setMessage("");
    try {
      const next = await postJson<PlanResponse>("/plan", payload);
      if(weekOffset===0)setSavedPlan(next);
      if (next.preferences) setDraft(toPlanDraft(next.preferences));
      editing.current = false;
      setDirty(false);
      setMessage("Saved weekly preferences and rebuilt this week.");
      window.dispatchEvent(new Event("training-lab-data-refresh"));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save the week.");
    } finally {
      saving.current = false;
      setBusy(false);
    }
  }

  // One tap to turn lifting on from the saved schedule. With unsaved edits
  // open, it only joins the draft so nothing else is saved by surprise.
  async function addStrength(equipment: PlanDraft["strengthEquipment"]) {
    if (!draft || !shown.preferences || saving.current) return;
    const strength = { strengthSessions: STRENGTH_DEFAULT_SESSIONS, strengthEquipment: equipment };
    if (dirty) {
      change(strength);
      setOfferMessage("Added to your unsaved schedule changes. Open “Change my regular schedule” and choose Save & rebuild week to keep it.");
      return;
    }
    saving.current = true;
    setBusy(true);
    setOfferMessage("");
    try {
      const next = await postJson<PlanResponse>("/plan", planDraftPayload({ ...toPlanDraft(shown.preferences), ...strength }));
      if (weekOffset === 0) setSavedPlan(next);
      if (next.preferences) setDraft(toPlanDraft(next.preferences));
      setOfferMessage(next.strengthPlan && next.strengthPlan.scheduled === 0
        ? "Strength is on: two sessions a week. Nothing fits the rest of this week safely, so it starts with next week’s plan."
        : "Strength is on: two sessions a week, placed in the days below. Change it any time under “Change my regular schedule”.");
      window.dispatchEvent(new Event("training-lab-data-refresh"));
    } catch (err) {
      setOfferMessage(`${err instanceof Error ? err.message : "Could not turn strength on."} Nothing was changed; try again.`);
    } finally {
      saving.current = false;
      setBusy(false);
    }
  }
  const savedStrength = shown.preferences?.strengthSessions ?? 0;
  const liftDays = shown.strengthPlan?.days || [];

  async function saveReview() {
    if(reviewLock.current || source!=='api')return;
    reviewLock.current=true;
    setReviewBusy(true);setReviewMessage('');
    reviewId.current ||= crypto.randomUUID();
    const notes = [shown.goalLine, `Basis: ${shown.basis?.asOf || shown.meta.asOf}. ${shown.assessment}`, ...shown.days.map(d=>`${d.date}: ${d.sessions.map(s=>`${s.title} [${s.status}] ${miles(s.distanceMeters)} mi; ${s.paceLabel||''}`).join(' / ')}`)].join('\n');
    try {await postJson('/health-log',{requestId:reviewId.current,kind:'weekly-review',title:`Reviewed plan · ${shown.weekStart}`,notes});setReviewMessage('Reviewed proposal saved in Notes. New data may update suggestions; this saved record stays unchanged.');}
    catch(e){setReviewMessage(e instanceof Error?e.message:'Could not save review. Try again.');}
    finally{reviewLock.current=false;setReviewBusy(false);}
  }
  useEffect(()=>{reviewId.current=null;setReviewMessage('');},[shown.weekStart,shown.days,shown.targetMiles]);
  return (
    <div className="planning">
      <header className="plan-header"><h1>{weekOffset===0?'This week':'Next week'}</h1><p>{shortDate(shown.weekStart)} – {shortDate(dayShift(shown.weekStart,6))}</p></header>
      {onWeekChange&&<div className="plan-week-switch" role="group" aria-label="Plan week">{[0,1].map(offset=><button type="button" key={offset} aria-pressed={weekOffset===offset} onClick={()=>{if(!dirty||confirm('Leave unsaved preference changes?')){editing.current=false;setDirty(false);setSavedPlan(null);onWeekChange(offset);}}}>{offset===0?'This week':'Next week'}</button>)}</div>}
      <WeekLanes week={{weekStart:shown.weekStart,targetMiles:shown.targetMiles,loggedMiles:shown.loggedMiles,plannedRunMiles:shown.plannedRunMiles,days:schedule.days}} href={null} title={overlay?"Draft mileage":"Mileage"} />
      {shown.forcedNote&&<p className="flag">{shown.forcedNote}</p>}
      {shown.weatherSummary ? <p className="heat-note" data-heat={shown.weatherSummary.level}>{shown.weatherSummary.text} Paces below are already adjusted for it.</p>
        : shown.forecast&&shown.forecast.status!=='available' ? <p className="weather-setup">{shown.forecast.message} <Link href="/settings">Open Settings</Link></p> : null}
      <WeekReview />
      <h2 className="plan-days-title">Day by day</h2>
      <WeekSchedule plan={schedule} />
      <SeasonPlan season={shown.season} source={source} onBuilt={next=>{if(weekOffset===0)setSavedPlan(next);}} />
      {source==='api'&&shown.preferences&&savedStrength===0&&<section className="strength-offer" data-effort="strength" aria-labelledby="strength-offer-title">
        <h2 id="strength-offer-title">Add strength training to your week</h2>
        <p>Two 30 to 45 minute sessions a week, built for a marathoner: lower-body strength, then single-leg, upper body and core. The plan fits them around your runs and never puts one the day before your long run or a hard session.</p>
        <p className="strength-offer-ask">Where will you lift?</p>
        <div className="strength-offer-choices">
          {([['gym','At a gym'],['dumbbells','Dumbbells at home'],['bodyweight','No equipment']] as const).map(([kit,label])=>
            <button key={kit} type="button" className="btn-ghost" disabled={busy||!draft} onClick={()=>void addStrength(kit)}>{label}</button>)}
        </div>
      </section>}
      {savedStrength>0&&shown.strengthPlan&&<section className="lift-week" data-effort="strength" aria-labelledby="lift-week-title">
        <h2 id="lift-week-title">{weekOffset===0?'Lifting this week':'Lifting next week'}</h2>
        {liftDays.length
          ? <ul className="lift-week-days">{liftDays.map(d=><li key={d.date}><strong>{d.weekday.slice(0,3)}</strong> {d.title} <span className="quiet">· {d.placement==='after-hard-run'?'after your hard run':d.placement==='after-easy-run'?'after your easy run':'no run that day'}</span></li>)}</ul>
          : <p>{shown.strengthPlan.phase==='paused'?shown.strengthPlan.phaseLabel:'No lifting fits this week without crowding a long run, a hard session or your rest day.'}</p>}
        {shown.strengthPlan.phaseLabel&&liftDays.length>0&&<p className="quiet">{shown.strengthPlan.phaseLabel}</p>}
      </section>}
      {offerMessage&&<p className="strength-offer-status" role="status">{offerMessage}</p>}
      <div className="plan-actions"><Link className="btn" href="/coach"><svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true"><rect x="9" y="2" width="6" height="13" rx="3"/><path d="M5 10v2a7 7 0 0 0 14 0v-2M12 19v3"/></svg>Change it with Coach</Link></div>
      {shown.primaryRace&&<p className="plan-race"><strong>{shown.primaryRace.name}</strong> on {shortDate(shown.primaryRace.date)} · goal {shown.anchors.goal}</p>}
      <details className="plan-basis"><summary>Why this week looks this way</summary><p>{shown.assessment}</p><p>{shown.basis?.message || 'This week is built from your recent training and recovery numbers. Coach did not write it.'}</p><p>{shown.basis ? `Recovery: ${shown.basis.recoveryDays ?? 0} of the last 7 days have Body Battery, sleep score or HRV${shown.basis.recoveryLowDays ? `, ${shown.basis.recoveryLowDays} read low` : ''}. Training load ${shown.basis.loadAvailable?'is on file':'is not on file yet'}. Recent weeks average ${shown.basis.recentWeeklyMiles != null ? `${shown.basis.recentWeeklyMiles} mi` : 'no recorded runs'}.` : ''}</p><p>{shown.scheduleNote}</p><p>{shown.goalLine}</p><p>When numbers are missing, the plan cannot tell how rested you are. Read each session before you run it, and ease off if you feel tired.</p></details>
      <section className="plan-review"><p>Upcoming sessions are suggestions. {overlay ? "Only the original schedule will be copied to Notes." : "Save a copy in Notes without changing your regular schedule."}</p><button type="button" className="btn-ghost" disabled={reviewBusy||source!=='api'||Boolean(reviewMessage.startsWith('Reviewed proposal saved'))} onClick={()=>void saveReview()}>{reviewBusy?'Saving…':overlay?'Save original week to Notes':'Save this week to Notes'}</button>{reviewMessage&&<p role="status">{reviewMessage}</p>}</section>
      <details className="plan-edit-disclosure"><summary>Change my regular schedule</summary>
      <div className="plan-overview">
        <form id="plan-preferences" className="card plan-controls" onSubmit={save}>
          <h2>Your regular week</h2>
          <p className="quiet">
            These preferences carry forward. Set every run distance, or leave miles blank for automatic suggestions. {shown.season?.available ? "A blank weekly goal follows your season plan; a number you enter applies to this week only." : "A blank weekly goal uses your entered distances or recent training."}
          </p>
          {!draft ? (
            <p role="status" className="quiet">
              {source === "loading" ? "Loading your saved preferences…" : source === "api"
                ? "Your saved schedule did not load. Pull down to refresh, then try again."
                : "This is sample data, so the schedule cannot be changed here."}
            </p>
          ) : null}
          <fieldset disabled={!draft || busy} className="plan-fields">
            <div className="form-grid">
              <label>Weekly goal (miles)
                <input
                  type="number" min="0" max="80" step="any" inputMode="decimal"
                  placeholder={`Recommended: ${shown.targetMiles} mi`}
                  value={draft?.mileage ?? ""}
                  onChange={(e) => change({ mileage: e.target.value })}
                />
              </label>
              <label>Week feel
                <select
                  value={draft?.weekFeel ?? "normal"}
                  onChange={(e) => change({ weekFeel: e.target.value as PlanPreferences["weekFeel"] })}
                >
                  <option value="normal">Normal</option>
                  <option value="recovery">Recovery</option>
                  <option value="hard">Hard</option>
                  <option value="sharpening">Sharpening</option>
                </select>
              </label>
            </div>
            <fieldset className="plan-day-fieldset">
              <legend>Choose your run days and distances</legend>
              <p className="quiet">Run keeps that day for running. Open lets the planner choose lifting or rest. Rest always stays free. Blank miles use the weekly target.</p>
              <div className="plan-schedule-inputs">
                {DAYS.map((day) => {
                  const mode = draft?.availableDays.includes(day) ? "run" : draft?.fullRestDays.includes(day) ? "rest" : "open";
                  return <div className="plan-schedule-row" key={day}>
                    <label htmlFor={`plan-mode-${day}`}>{day.slice(0, 3)}</label>
                    <select id={`plan-mode-${day}`} aria-label={`${day} schedule`} value={mode} onChange={(e) => {
                      const next = e.target.value;
                      change({
                        availableDays: next === "run" ? [...draft!.availableDays.filter(d => d !== day), day] : draft!.availableDays.filter(d => d !== day),
                        fullRestDays: next === "rest" ? [...draft!.fullRestDays.filter(d => d !== day), day] : draft!.fullRestDays.filter(d => d !== day),
                        doubleDays: next !== "run" ? draft!.doubleDays.filter(d => d !== day) : draft!.doubleDays,
                      });
                    }}>
                      <option value="run">Run</option><option value="open">Open</option><option value="rest">Rest</option>
                    </select>
                    <label className="plan-distance-input">
                      <span className="sr-only">{day} run miles</span>
                      <input aria-label={`${day} run miles`} type="number" min="0.1" max="20" step="any" inputMode="decimal" placeholder="Auto"
                        disabled={mode !== "run"} value={mode === "run" ? draft?.runDayMiles[day] ?? "" : ""}
                        onChange={e => change({ runDayMiles: { ...draft!.runDayMiles, [day]: e.target.value } })} />
                      <span>mi</span>
                    </label>
                  </div>;
                })}
              </div>
            </fieldset>
            <fieldset className="plan-day-fieldset">
              <legend>Strength that fits around your runs</legend>
              <p className="quiet">Lifting goes on an Open day when one fits, otherwise later the same day as a run. Never the day before your long run or a hard session, never two days in a row, and a rest day always stays free.</p>
              <div className="form-grid">
                <label>Lifting sessions
                  <select value={draft?.strengthSessions ?? 0} onChange={e => change({ strengthSessions: Number(e.target.value) })}>
                    <option value={0}>Off</option><option value={1}>1 a week</option><option value={2}>2 a week (recommended)</option><option value={3}>3 a week (third is light)</option>
                  </select>
                </label>
                <label>Equipment
                  <select value={draft?.strengthEquipment ?? "bodyweight"} onChange={e => change({ strengthEquipment: e.target.value as PlanDraft["strengthEquipment"] })}>
                    <option value="bodyweight">No equipment</option><option value="dumbbells">Dumbbells at home</option><option value="gym">Full gym (barbell, rack, cables)</option>
                  </select>
                </label>
              </div>
              <fieldset className="plan-lift-days" disabled={!draft?.strengthSessions}>
                <legend>Preferred lifting days <span className="quiet">(optional)</span></legend>
                <p className="quiet">Leave these blank and the plan picks the best days. A preferred day that breaks the rules above moves, and the plan says why.</p>
                <div className="plan-doubles">
                  {DAYS.map((day) => (
                    <label key={day}>
                      <input
                        type="checkbox" aria-label={`Lift on ${day}`} disabled={draft?.fullRestDays.includes(day)}
                        checked={(draft?.strengthDays.includes(day) && !draft?.fullRestDays.includes(day)) ?? false}
                        onChange={() => change({
                          strengthDays: draft!.strengthDays.includes(day)
                            ? draft!.strengthDays.filter((d) => d !== day)
                            : [...draft!.strengthDays, day],
                        })}
                      />
                      <span>{day.slice(0, 3)}</span>
                    </label>
                  ))}
                </div>
              </fieldset>
              <label>Run workout suggestions
                <select value={draft?.runWorkouts ?? "balanced"} onChange={e => change({ runWorkouts: e.target.value as PlanDraft["runWorkouts"] })}>
                  <option value="balanced">Easy + long / quality when suitable</option><option value="easy">Easy runs only</option>
                </select>
              </label>
            </fieldset>
            <details className="plan-advanced">
              <summary>Advanced options</summary>
              <fieldset className="plan-day-fieldset">
                <legend>Allow doubles</legend>
                <p className="quiet">Optional, only when the load allows it.</p>
                <div className="plan-doubles">
                  {DAYS.map((day) => (
                    <label key={day}>
                      <input
                        type="checkbox" disabled={!draft?.availableDays.includes(day)}
                        checked={draft?.doubleDays.includes(day) ?? false}
                        onChange={() => change({
                          doubleDays: draft!.doubleDays.includes(day)
                            ? draft!.doubleDays.filter((d) => d !== day)
                            : [...draft!.doubleDays, day],
                        })}
                      />
                      {day.slice(0, 3)}
                    </label>
                  ))}
                </div>
              </fieldset>
              <label>Planning note <span className="quiet">(optional)</span>
                <textarea
                  maxLength={2000} value={draft?.note ?? ""}
                  onChange={(e) => change({ note: e.target.value })}
                  placeholder="Travel, tired legs, or a race"
                />
              </label>
        <VoiceCapture context="plan" />
            </details>
            <button className="btn plan-save" type="submit">
              {busy ? "Saving…" : "Save & rebuild week"}
            </button>
            {dirty ? <button type="button" className="btn secondary" onClick={() => {
              if (!shown.preferences) return;
              setDraft(toPlanDraft(shown.preferences)); editing.current = false;
              setDirty(false); setMessage(""); setError("");
            }}>Discard edits</button> : null}
          </fieldset>
          {dirty && !busy ? <p className="quiet" role="status">Unsaved changes</p> : null}
          {message ? <p className="plan-success" role="status">{message}</p> : null}
          {error ? <p className="error" role="alert">{error} Your edits are still here.</p> : null}
        </form>
        <section aria-label="Current week overview" className="plan-week-overview">
          <h2>How the week adds up</h2>
          <p className="quiet">
            {shown.preferences?.mileageMiles == null
              ? shown.seasonWeek ? `Season plan target: ${shown.targetMiles} mi.` : `Recommended target: ${shown.targetMiles} mi.`
              : `Requested ${shown.preferences.mileageMiles} mi · adjusted target ${shown.targetMiles} mi.`}
            {" "}{shown.watch}
          </p>
          {shown.forcedNote ? <p className="flag">{shown.forcedNote}</p> : null}
          {shown.scheduleNote ? <p className="flag">{shown.scheduleNote}</p> : null}
          {shown.strengthPlan ? <div className="plan-strength-summary">
            <h3>Strength this week</h3>
            <p>{shown.strengthPlan.scheduled} proposed{shown.strengthPlan.logged ? ` · ${shown.strengthPlan.logged} logged` : ""} · {shown.strengthPlan.requested} requested</p>
            <details><summary>How strength is placed</summary><ul>{shown.strengthPlan.notes.map(note => <li key={note}>{note}</li>)}</ul></details>
          </div> : null}
          <PlanWeekChart
            days={shown.days} targetMiles={shown.targetMiles}
            loggedMiles={shown.loggedMiles} plannedRunMiles={shown.plannedRunMiles}
          />
        </section>
      </div>
      </details>
      <TrainingFuelIdeas />
    </div>
  );
}
