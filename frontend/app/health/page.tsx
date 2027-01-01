"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { DailyMealPhotos } from "@/components/DailyMealPhotos";
import { TrainingFuelIdeas } from "@/components/TrainingFuelIdeas";
import { Shell } from "@/components/Shell";
import { patchJson, postJson, useLab } from "@/lib/api";
import { catalog } from "@/lib/catalog";
import type { Note } from "@/lib/types";
import { HEALTH_KINDS as KINDS, HEALTH_LABELS, hasHealthContent, healthLogPayload } from "@/lib/health-log";
import { protectDraftNavigation } from "@/lib/media-navigation";
import "./health.css";

import { VoiceCapture } from "@/components/MediaCapture";
import { MediaLibrary, InlineMediaAttachments } from "@/components/MediaLibrary";

export default function HealthPage() {
  const logs = useLab("/notes", catalog.notes);
  const [energyRevision, setEnergyRevision] = useState(0);
  const reload = () => { logs.reload(); setEnergyRevision(v => v + 1); };
  const [kind, setKind] = useState<(typeof KINDS)[number]>("meal");
  const [title, setTitle] = useState("");
  const [notes, setNotes] = useState("");
  const [calories, setCalories] = useState("");
  const [protein, setProtein] = useState("");
  const [carbs, setCarbs] = useState("");
  const [fat, setFat] = useState("");
  const [hydration, setHydration] = useState("");
  const [recovery, setRecovery] = useState("");
  const [soreness, setSoreness] = useState("");
  const [mood, setMood] = useState("");
  const [favorite, setFavorite] = useState(false);
  const [activityId, setActivityId] = useState("");
  const [captureKey, setCaptureKey] = useState(0);
  const [voicePending, setVoicePending] = useState(false);
  const [mediaIds, setMediaIds] = useState<string[]>([]);
  const [saving, setSaving] = useState(false);
  const [detailsOpen, setDetailsOpen] = useState(false);
  const saveLock = useRef(false);
  const attach = (id: string) => setMediaIds(ids => ids.includes(id) ? ids : [...ids, id]);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const entries = logs.data.notes.filter((n: Note) => KINDS.includes(n.kind as typeof KINDS[number]));
  const favorites = useMemo(() => entries.filter((n: Note) => n.kind === "meal" && n.starred), [entries]);
  const weekly = useMemo(() => {
    const cutoff = Date.now() - 7 * 86400000;
    const recent = entries.filter((entry: Note) => new Date(entry.createdAt || entry.date).getTime() >= cutoff);
    const values = (key: string) => recent.map((entry: Note) => entry.data?.[key]).filter((value): value is number => typeof value === "number");
    const calories = values("calories"), hydration = values("hydrationMl"), recovery = values("recoveryScore");
    return { entries: recent.length, calories: calories.length ? calories.reduce((a,b) => a+b, 0) : null, hydration: hydration.length ? hydration.reduce((a,b) => a+b, 0) : null, recovery: recovery.length ? Math.round(recovery.reduce((a,b) => a+b, 0) / recovery.length) : null, linkedFueling: recent.filter((entry: Note) => entry.kind === "fueling" && entry.data?.activityId).length };
  }, [entries]);

  const draft = { nutritionSource: "manual" as const, kind, title, notes, mediaIds, favorite, activityId, calories, protein, carbs, fat, hydration, recovery, soreness, mood };
  const hasContent = hasHealthContent(draft);
  useEffect(() => { if (hasContent) return protectDraftNavigation(); }, [hasContent]);

  async function save(event: React.FormEvent) {
    event.preventDefault(); if (saveLock.current || voicePending) return; saveLock.current = true; setSaving(true); setError(""); setMessage("");
    try {
      await postJson("/health-log", { ...healthLogPayload(draft),  });
      setMessage(kind === "meal" ? "Meal saved privately without a photo estimate." : "Entry saved privately.");
      setTitle(""); setNotes(""); setCalories(""); setProtein(""); setCarbs(""); setFat(""); setHydration(""); setRecovery(""); setSoreness(""); setMood(""); setActivityId("");
      setMediaIds([]); setFavorite(false); setCaptureKey(key => key + 1); setDetailsOpen(false);
      reload();
    } catch (e) { setError(e instanceof Error ? e.message : "Could not save."); }
    finally { saveLock.current = false; setSaving(false); }
  }

  async function remove(id: string) {
    if (!confirm("Delete this entry from your log?")) return;
    await patchJson("/notes/" + encodeURIComponent(id), { deleted: true });
    reload();
  }

  function repeat(entry: Note) {
    const d = entry.data || {};
    if (saving || voicePending || mediaIds.length) return;
    setDetailsOpen(true);
    if (typeof document !== "undefined") document.getElementById("manual-entry")?.scrollIntoView({ block: "start" });
    setHydration(""); setRecovery(""); setSoreness(""); setMood(""); setActivityId("");
    setKind("meal"); setTitle(entry.title); setNotes(entry.body); setFavorite(Boolean(entry.starred));
    setCalories(d.calories == null ? "" : String(d.calories)); setProtein(d.proteinG == null ? "" : String(d.proteinG));
    setCarbs(d.carbsG == null ? "" : String(d.carbsG)); setFat(d.fatG == null ? "" : String(d.fatG));
  }

  const today = new Date().toLocaleDateString("en-CA");
  const todayMeals = entries.filter(e => (e.kind === "meal" || e.kind === "fueling") && new Date(String(e.data?.occurredAt || e.createdAt || e.date)).toLocaleDateString("en-CA") === today);
  const loggedCalories = todayMeals.flatMap(e => typeof e.data?.calories === "number" ? [e.data.calories] : []);

  const total = (key: string) => { const values = todayMeals.flatMap(e => typeof e.data?.[key] === "number" ? [e.data[key] as number] : []); return values.length ? Math.round(values.reduce((a, b) => a + b, 0)) : null; };
  const todayCalories = loggedCalories.length ? Math.round(loggedCalories.reduce((a, b) => a + b, 0)) : null;
  const macros = [["Protein", total("proteinG")], ["Carbs", total("carbsG")], ["Fat", total("fatG")]] as const;
  const earlier = entries.filter((e: Note) => !todayMeals.includes(e));
  const when = (e: Note) => {
    const raw = String(e.data?.occurredAt || e.createdAt || e.date);
    const date = new Date(raw.length === 10 ? `${raw}T12:00:00` : raw);
    if (Number.isNaN(date.getTime())) return e.date;
    return date.toLocaleDateString("en-CA") === today ? date.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }) : date.toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" });
  };
  const sourceLabel = (e: Note) => e.data?.nutritionSource === "photo-estimate-reviewed" ? "Reviewed photo estimate" : e.data?.nutritionSource === "text-estimate-reviewed" ? "Reviewed description estimate" : "Manual entry";
  const row = (e: Note) => {
    const d = e.data || {};
    const parts = [typeof d.proteinG === "number" ? `${d.proteinG} g protein` : "", typeof d.carbsG === "number" ? `${d.carbsG} g carbs` : "", typeof d.fatG === "number" ? `${d.fatG} g fat` : "", typeof d.hydrationMl === "number" ? `${d.hydrationMl} ml fluid` : ""].filter(Boolean);
    return <details className="entry" key={e.id}>
      <summary>
        <span className="entry-main"><strong>{e.title}</strong><span className="entry-meta">{HEALTH_LABELS[e.kind as typeof KINDS[number]] || e.kind} · {when(e)}</span></span>
        {typeof d.calories === "number" ? <span className="entry-kcal"><span className="num">{Math.round(d.calories).toLocaleString()}</span><small>kcal</small></span> : e.kind === "meal" || e.kind === "fueling" ? <span className="entry-kcal is-empty"><small>No calories</small></span> : typeof d.recoveryScore === "number" ? <span className="entry-kcal"><span className="num">{d.recoveryScore}</span><small>recovery</small></span> : typeof d.hydrationMl === "number" ? <span className="entry-kcal"><span className="num">{d.hydrationMl.toLocaleString()}</span><small>ml</small></span> : null}
      </summary>
      <div className="entry-body">
        {e.body ? <p>{e.body}</p> : null}
        {parts.length ? <p className="entry-macros">{parts.join(" · ")}</p> : null}
        {typeof d.calories === "number" ? <p className="hint">{sourceLabel(e)}</p> : null}
        <InlineMediaAttachments ids={Array.isArray(d.mediaIds) ? d.mediaIds : undefined} />
        <button type="button" className="btn-ghost entry-delete" onClick={() => remove(e.id)}>Delete entry</button>
      </div>
    </details>;
  };

  return <Shell meta={logs.data.meta} source={logs.source}>
    <div className="meals">
      <header className="today-top"><h1>Meals</h1><p>{new Date().toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" })}</p></header>
      <DailyMealPhotos onSaved={reload} />

      <section className="meals-today" aria-label="Today’s meals">
        <div className="section-head"><h2>Today</h2><a href="/energy/">Energy balance</a></div>
        {todayMeals.length ? <p className="week-total"><span className="num">{todayCalories == null ? "–" : todayCalories.toLocaleString()}</span><span>{todayCalories == null ? "No calories entered yet" : `kcal logged · ${todayMeals.length} ${todayMeals.length === 1 ? "entry" : "entries"}`}</span></p> : <p className="meals-none">Nothing logged yet today. Your meals and the day’s total will show here.</p>}
        {macros.some(([, value]) => value != null) ? <dl className="macro-strip">{macros.map(([label, value]) => <div key={label}><dt>{label}</dt><dd><span className="num">{value ?? "–"}</span><small>g</small></dd></div>)}</dl> : null}
        {todayMeals.length ? <div className="entry-list">{todayMeals.map(row)}</div> : null}
        <details className="more"><summary>About this total</summary><p>This is only what you have logged, so a partial day is not a full day of intake. Energy compares fully logged days with Garmin’s total burn. Workout calories are never added on top of total burn.</p></details>
      </section>

      {favorites.length ? <section className="repeat-meals" aria-label="Repeat a favorite meal">
        <h2>Log again</h2>
        <div className="chip-row">{favorites.map((e: Note) => <button type="button" className="chip-btn" key={e.id} disabled={saving || voicePending || mediaIds.length > 0} onClick={() => repeat(e)}>{e.title}</button>)}</div>
      </section> : null}

      <form className="health-composer" id="manual-entry" onSubmit={save} onInvalidCapture={() => setDetailsOpen(true)}>
        <details className="health-details" open={detailsOpen} onToggle={event => setDetailsOpen(event.currentTarget.open)}>
          <summary onClick={event => { if (voicePending && detailsOpen) event.preventDefault(); }}>Log by hand</summary>
          <p className="hint">For a meal you already know the numbers for, or for fluids, workout fuel and recovery check-ins. Nothing here is sent for an estimate.</p>
          <fieldset disabled={saving}>
            <div className="form-grid">
              <label>Entry type<select disabled={voicePending || mediaIds.length > 0} value={kind} onChange={e => setKind(e.target.value as typeof kind)}>{KINDS.map(k => <option key={k} value={k}>{HEALTH_LABELS[k]}</option>)}</select></label>
              <label>Title (optional)<input maxLength={140} value={title} onChange={e => setTitle(e.target.value)} placeholder={HEALTH_LABELS[kind]} /></label>
            </div>
            <label>Note (optional)<textarea value={notes} maxLength={4000} onChange={e => setNotes(e.target.value)} placeholder="Anything worth remembering?" /></label>
            <h3>Nutrition</h3>
            <div className="macro-grid">
              <label>Approx calories<input type="number" inputMode="numeric" min="0" max="10000" value={calories} onChange={e => setCalories(e.target.value)} /></label>
              <label>Protein (g)<input type="number" inputMode="decimal" min="0" max="1000" step="any" value={protein} onChange={e => setProtein(e.target.value)} /></label>
              <label>Carbs (g)<input type="number" inputMode="decimal" min="0" max="2000" step="any" value={carbs} onChange={e => setCarbs(e.target.value)} /></label>
              <label>Fat (g)<input type="number" inputMode="decimal" min="0" max="1000" step="any" value={fat} onChange={e => setFat(e.target.value)} /></label>
            </div>
            <h3>Fluids and how you feel</h3>
            <div className="macro-grid">
              <label>Fluids (ml)<input type="number" inputMode="numeric" min="0" max="20000" value={hydration} onChange={e => setHydration(e.target.value)} /></label>
              <label>Recovery (1–100)<input type="number" inputMode="numeric" min="1" max="100" value={recovery} onChange={e => setRecovery(e.target.value)} /></label>
              <label>Soreness (1–5)<input type="number" inputMode="numeric" min="1" max="5" value={soreness} onChange={e => setSoreness(e.target.value)} /></label>
              <label>Mood (1–5)<input type="number" inputMode="numeric" min="1" max="5" value={mood} onChange={e => setMood(e.target.value)} /></label>
            </div>
            <label>Workout this goes with (optional)<input value={activityId} maxLength={120} onChange={e => setActivityId(e.target.value)} placeholder="Ties fuel or fluids to a workout" /></label>
            <VoiceCapture key={`voice-${captureKey}`} context="health" onPendingChange={setVoicePending} disabled={saving || mediaIds.length >= 10} onSaved={attach} />
            <label className="check-row health-favorite"><input type="checkbox" checked={favorite} onChange={e => setFavorite(e.target.checked)} /><span>Keep as a favorite, so I can log it again in one tap</span></label>
          </fieldset>
          {(voicePending) && <p className="hint">Send or discard your voice note first, then save the {kind === "meal" ? "meal" : "entry"}.</p>}
          {mediaIds.length > 0 && <p className="health-attachment-receipt" role="status">{mediaIds.length} saved attachment{mediaIds.length === 1 ? "" : "s"} ready. Save {kind === "meal" ? "meal" : "entry"} to finish.</p>}
          <button className="btn health-save" disabled={saving || voicePending || !hasContent || false} type="submit">{saving ? "Saving…" : kind === "meal" ? "Save meal" : "Save entry"}</button>
        </details>
        {message ? <p className="health-receipt" role="status">{message}</p> : null}{error ? <p className="error" role="alert">{error}</p> : null}
      </form>

      {earlier.length ? <section className="meals-earlier" aria-label="Earlier entries">
        <div className="section-head"><h2>Earlier</h2></div>
        <div className="entry-list">{earlier.slice(0, 8).map(row)}</div>
        {earlier.length > 8 ? <details className="more"><summary>Show {earlier.length - 8} older {earlier.length - 8 === 1 ? "entry" : "entries"}</summary><div className="entry-list">{earlier.slice(8).map(row)}</div></details> : null}
      </section> : null}

      <div className="fold-group">
        <details className="fold health-secondary">
          <summary>Last 7 days</summary>
          <dl className="fact-list">
            <div><dt>Entries logged</dt><dd>{weekly.entries}</dd></div>
            <div><dt>Calories</dt><dd>{weekly.calories == null ? "Not logged" : `${Math.round(weekly.calories).toLocaleString()} kcal`}</dd></div>
            <div><dt>Fluids</dt><dd>{weekly.hydration == null ? "Not logged" : `${weekly.hydration.toLocaleString()} ml`}</dd></div>
            <div><dt>Average recovery</dt><dd>{weekly.recovery ?? "Not logged"}</dd></div>
            <div><dt>Fuel linked to a workout</dt><dd>{weekly.linkedFueling}</dd></div>
          </dl>
          <p className="hint">Missing logs stay missing. They are never counted as zero.</p>
        </details>
        <TrainingFuelIdeas />
        <details className="fold health-secondary"><summary>Saved photos and recordings</summary><MediaLibrary /></details>
      </div>
    </div>
  </Shell>;
}
