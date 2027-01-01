"use client";

import { CourseFile } from "@/components/CourseFile";
import { ProfileImport } from "@/components/ProfileImport";
import { PushSettings } from "@/components/PushSettings";
import { SnapshotSettings } from "@/components/SnapshotSettings";
import { ThemeSettings } from "@/components/ThemeSwitch";
import { VoiceCapture } from "@/components/MediaCapture";

import { useEffect, useId, useRef, useState } from "react";
import { Shell } from "@/components/Shell";
import { putJson, useLab } from "@/lib/api";
import { catalog } from "@/lib/catalog";
import { pauseWeatherBackfill, startWeatherBackfill, refreshTrainingData, useRefresh } from "@/lib/refresh";
import type { Athlete, RaceGoal } from "@/lib/types";

/* A race time as hours, minutes and seconds. The stored value stays in seconds. */
function Duration({ label, value, onChange, hint }: { label: string; value: number | null | undefined; onChange: (seconds: number | null) => void; hint?: string }) {
  const id = useId();
  const total = value == null || !Number.isFinite(value) || value <= 0 ? null : Math.round(value);
  const parts = total == null ? ["", "", ""] : [String(Math.floor(total / 3600)), String(Math.floor((total % 3600) / 60)), String(total % 60)];
  function change(index: number, raw: string) {
    const next = parts.map(part => Number(part) || 0);
    next[index] = Math.max(0, Math.floor(Number(raw.replace(/\D/g, "")) || 0));
    const sum = next[0] * 3600 + next[1] * 60 + next[2];
    onChange(sum > 0 ? sum : null);
  }
  return <div className="field">
    <span className="field-label" id={id}>{label}</span>
    <div className="hms" role="group" aria-labelledby={id}>
      {(["hours", "minutes", "seconds"] as const).map((unit, index) => <span key={unit}>
        <input type="text" inputMode="numeric" autoComplete="off" aria-label={`${label}, ${unit}`} value={parts[index]} placeholder="0" onChange={event => change(index, event.target.value)} />
        <span aria-hidden="true">{unit === "hours" ? "h" : unit === "minutes" ? "min" : "s"}</span>
      </span>)}
    </div>
    {hint ? <span className="hint">{hint}</span> : null}
  </div>;
}

function when(iso?: string | null) {
  if (!iso) return "";
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? iso : date.toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
}

export default function SettingsPage() {
  const { data, source, reload } = useLab("/settings", catalog.settings);
  const [athlete, setAthlete] = useState<Athlete>(data.athlete);
  const [forecastLat, setForecastLat] = useState(String(data.athlete.forecastLocation?.latitude ?? ""));
  const [forecastLon, setForecastLon] = useState(String(data.athlete.forecastLocation?.longitude ?? ""));
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [account, setAccount] = useState("");
  const { busy: syncing, note: syncMessage, backfilling } = useRefresh();
  const sync = data.sync;
  const edited = useRef(false);
  // Sections render after settings load, too late for the browser to follow a #link itself.
  useEffect(() => { if (source === "api" && window.location.hash === "#set-races") document.getElementById("set-races")?.scrollIntoView(); }, [source]);
  useEffect(() => { if (source === "api" && !edited.current) { setAthlete(data.athlete); setForecastLat(String(data.athlete.forecastLocation?.latitude ?? "")); setForecastLon(String(data.athlete.forecastLocation?.longitude ?? "")); } }, [data.athlete, source]);
  useEffect(() => { setAccount((window.__trainingLabAuth?.currentUser as { email?: string | null } | null | undefined)?.email || ""); }, [source]);

  function set<K extends keyof Athlete>(key: K, value: Athlete[K]) {
    edited.current = true;
    setAthlete((current) => ({ ...current, [key]: value }));
  }

  async function save(event: React.FormEvent) {
    event.preventDefault();
    if (source !== "api") { setError("Load your private profile from the server before saving. Sample values cannot be saved."); return; }
    setError("");
    setMessage("");
    if ((athlete.forecastLocationMode || "disabled") === "explicit" && athlete.forecastLocation && (!forecastLat.trim() || !forecastLon.trim())) {
      setError("Enter both coordinates for your upcoming location, or clear the location.");
      return;
    }
    try {
      const saved = await putJson<{ athlete: Athlete }>("/settings", {
        name: athlete.name,
        currentAge: athlete.currentAge,
        goalMarathonSeconds: athlete.goalMarathonSeconds,
        prMarathonSeconds: athlete.prMarathonSeconds,
        bqCutoffBufferSeconds: athlete.bqCutoffBufferSeconds,
        triathlonGoal: athlete.triathlonGoal,
        prRaceName: athlete.prRaceName,
        prDate: athlete.prDate,
        prBuildStart: athlete.prBuildStart,
        prBuildEnd: athlete.prBuildEnd,
        timezone: athlete.timezone,
        bqTargets: athlete.bqTargets,
        watchVo2max: athlete.watchVo2max ?? null,
        races: athlete.races,
        primaryRaceId: athlete.primaryRaceId,
        forecastLocation: athlete.forecastLocation && forecastLat.trim() && forecastLon.trim() ? { ...athlete.forecastLocation, latitude: Number(forecastLat), longitude: Number(forecastLon) } : null,
        forecastLocationMode: athlete.forecastLocationMode || "disabled",
        forecastWindow: athlete.forecastWindow || "morning",
        forecastEarliestStart: athlete.forecastEarliestStart || null,
      });
      edited.current = false;
      setAthlete(saved.athlete);
      setForecastLat(String(saved.athlete.forecastLocation?.latitude ?? ""));
      setForecastLon(String(saved.athlete.forecastLocation?.longitude ?? ""));
      setMessage("Saved on the server.");
      reload();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save.");
    }
  }

  function addRace() {
    edited.current = true;
    const id = crypto.randomUUID().replace(/-/g, "").slice(0, 16);
    setAthlete((current) => ({
      ...current,
      races: [...(current.races || []), { id, name: "New race", date: new Date().toISOString().slice(0, 10), sport: "running", distanceKm: 42.195, goalSeconds: current.goalMarathonSeconds, legs: [] }],
      primaryRaceId: current.primaryRaceId || id,
    }));
  }

  function changeRace(id: string, change: (race: RaceGoal) => Partial<RaceGoal>) {
    edited.current = true;
    setAthlete((current) => ({ ...current, races: current.races.map((race) => race.id === id ? { ...race, ...change(race) } : race) }));
  }

  function removeRace(id: string) {
    edited.current = true;
    setAthlete((current) => {
      const races = current.races.filter((race) => race.id !== id);
      return { ...current, races, primaryRaceId: current.primaryRaceId === id ? (races[0]?.id || null) : current.primaryRaceId };
    });
  }

  const standard = (group: string, seconds: number | null) => { const next = { ...athlete.bqTargets }; if (seconds == null) delete next[group]; else next[group] = seconds; set("bqTargets", next); };
  const mode = athlete.forecastLocationMode || "disabled";
  const showPlace = mode === "explicit" || Boolean(athlete.forecastLocation || forecastLat || forecastLon);
  const training = data.thresholds.training, outlier = data.thresholds.outlier;

  return (
    <Shell meta={data.meta} source={source}>
      <div className="settings">
        <header className="today-top"><h1>Settings</h1></header>
        {source !== "api" ? <p className="flag">Connect to the server to edit or import your private profile.</p> : null}

        <form onSubmit={save} className="settings-form">
          <fieldset disabled={source !== "api"} className="plain-fieldset">
            <section className="settings-section" aria-labelledby="set-profile">
              <h2 id="set-profile">Profile and goals</h2>
              <div className="split-row">
                <label>Name<input maxLength={80} autoComplete="name" value={athlete.name} onChange={event => set("name", event.target.value)} /></label>
                <label>Age<input type="number" inputMode="numeric" value={athlete.currentAge ?? ""} onChange={(event) => set("currentAge", event.target.value === "" ? null : Number(event.target.value))} /></label>
              </div>
              <div className="form-grid">
                <Duration label="Goal marathon time" value={athlete.goalMarathonSeconds} onChange={seconds => set("goalMarathonSeconds", seconds)} />
                <Duration label="Best marathon time" value={athlete.prMarathonSeconds} onChange={seconds => set("prMarathonSeconds", seconds)} />
              </div>
              <div className="split-row">
                <label>Race where you ran your best<input value={athlete.prRaceName} onChange={(event) => set("prRaceName", event.target.value)} /></label>
                <label>Year<input inputMode="numeric" value={athlete.prDate} onChange={(event) => set("prDate", event.target.value)} /></label>
              </div>
              <details className="more">
                <summary>Boston qualifying</summary>
                <div className="form-grid">
                  <Duration label="Boston standard, ages 18–34" value={athlete.bqTargets["18-34"]} onChange={seconds => standard("18-34", seconds)} />
                  <Duration label="Boston standard, ages 35–39" value={athlete.bqTargets["35-39"]} onChange={seconds => standard("35-39", seconds)} />
                  <label>Cutoff buffer, in seconds<input type="number" inputMode="numeric" value={athlete.bqCutoffBufferSeconds ?? ""} onChange={(event) => set("bqCutoffBufferSeconds", event.target.value === "" ? null : Number(event.target.value))} /><span className="hint">How far under the standard you want to finish. 300 is five minutes.</span></label>
                </div>
              </details>
              <details className="more">
                <summary>More profile details</summary>
                <div className="form-grid">
                  <label>VO2 max on your watch<input type="number" inputMode="decimal" min={20} max={95} step="0.1" value={athlete.watchVo2max ?? ""} onChange={(event) => set("watchVo2max", event.target.value === "" ? null : Number(event.target.value))} /><span className="hint">Garmin does not share this number with the app. Type what your watch shows to compare it with the app’s own estimate on Fitness.</span></label>
                  <label>Triathlon goal<input value={athlete.triathlonGoal} onChange={(event) => set("triathlonGoal", event.target.value)} /></label>
                  <label>Time zone<input value={athlete.timezone} onChange={(event) => set("timezone", event.target.value)} /><span className="hint">For example, America/New_York.</span></label>
                  <label>Training for your best race started<input value={athlete.prBuildStart} onChange={(event) => set("prBuildStart", event.target.value)} /></label>
                  <label>Training for your best race ended<input value={athlete.prBuildEnd} onChange={(event) => set("prBuildEnd", event.target.value)} /></label>
                </div>
              </details>
            </section>

            <section className="settings-section" aria-labelledby="set-races">
              <h2 id="set-races">Races</h2>
              <p className="hint">Your main race sets goal pace and the countdown. If none is chosen, the nearest upcoming race is used.</p>
              <datalist id="race-distances"><option value="5" /><option value="10" /><option value="21.0975" /><option value="42.195" /></datalist>
              {(athlete.races || []).length ? <div className="race-list">{(athlete.races || []).map((race) => (
                <div className="race-card" key={race.id} role="group" aria-label={race.name || "Race"}>
                  <label>Race name<input value={race.name} onChange={(e) => set("races", athlete.races.map((r) => r.id === race.id ? { ...r, name: e.target.value } : r))} /></label>
                  <div className="form-grid">
                    <label>Date<input type="date" value={race.date} onChange={(e) => set("races", athlete.races.map((r) => r.id === race.id ? { ...r, date: e.target.value } : r))} /></label>
                    <label>Sport<select value={race.sport || "running"} onChange={(e) => set("races", athlete.races.map((r) => r.id === race.id ? { ...r, sport: e.target.value as "running" | "triathlon", legs: e.target.value === "triathlon" && !r.legs?.length ? [{sport:"swimming" as const,distanceKm:1.9},{sport:"cycling" as const,distanceKm:90},{sport:"running" as const,distanceKm:21.1}] : r.legs } : r))}><option value="running">Running</option><option value="triathlon">Triathlon</option></select></label>
                    <label>Distance, in km<input type="number" inputMode="decimal" list="race-distances" min="0.1" max="500" step="any" value={race.distanceKm} onChange={(e) => set("races", athlete.races.map((r) => r.id === race.id ? { ...r, distanceKm: Number(e.target.value) } : r))} /><span className="hint">A marathon is 42.195, a half is 21.0975.</span></label>
                    <Duration label="Goal time" value={race.goalSeconds} onChange={seconds => set("races", athlete.races.map((r) => r.id === race.id ? { ...r, goalSeconds: seconds } : r))} />
                  </div>
                  {(race.sport === "triathlon" ? race.legs || [] : []).map((leg, index) => <div className="race-leg" key={leg.sport}>
                    <h3>{leg.sport === "swimming" ? "Swim" : leg.sport === "cycling" ? "Bike" : "Run"} leg</h3>
                    <div className="form-grid">
                      <label>Distance, in km<input type="number" inputMode="decimal" min="0.1" step="any" value={leg.distanceKm} onChange={(e) => set("races", athlete.races.map(r => r.id === race.id ? {...r, legs: (r.legs || []).map((item, i) => i === index ? {...item, distanceKm:Number(e.target.value)} : item)} : r))} /></label>
                      <Duration label="Goal time (optional)" value={leg.goalSeconds} onChange={seconds => set("races", athlete.races.map(r => r.id === race.id ? {...r, legs: (r.legs || []).map((item, i) => i === index ? {...item, goalSeconds: seconds} : item)} : r))} />
                    </div>
                    {leg.sport === "swimming" ? null : <CourseFile distanceKm={leg.distanceKm} course={leg.course} onChange={(course) => changeRace(race.id, (current) => ({ legs: (current.legs || []).map((item, i) => i === index ? { ...item, course } : item) }))} />}
                  </div>)}
                  {race.sport === "triathlon" ? null : <CourseFile distanceKm={race.distanceKm} course={race.course} known={data.knownCourses?.includes(race.id)} onChange={(course) => changeRace(race.id, () => ({ course }))} />}
                  <div className="race-foot">
                    <label className="check-row"><input type="radio" name="primary-race" checked={athlete.primaryRaceId === race.id} onChange={() => set("primaryRaceId", race.id)} /><span>This is my main race</span></label>
                    <button type="button" className="text-btn is-danger" onClick={() => removeRace(race.id)}>Remove race</button>
                  </div>
                </div>
              ))}</div> : <p className="hint">No races yet.</p>}
              <button type="button" className="btn-ghost" onClick={addRace}>Add a race</button>
            </section>

            <section className="settings-section" aria-labelledby="set-weather">
              <h2 id="set-weather">Training weather</h2>
              <p className="hint">Choose where you expect to train. Saving a location choice allows its coordinates to be sent to Open-Meteo. GPS from a recent activity is not your current location or home; change this when travelling.</p>
              <div className="form-grid">
                <label>Forecast for<select value={mode} onChange={e => set("forecastLocationMode", e.target.value as Athlete["forecastLocationMode"])}><option value="explicit">The place I enter below</option><option value="recent-activity">Where my latest activity was (last 7 days)</option><option value="disabled">Do not look up a forecast</option></select></label>
                <label>Usual training time<select value={athlete.forecastWindow || "morning"} onChange={e => set("forecastWindow", e.target.value as Athlete["forecastWindow"])}><option value="morning">Morning, until noon</option><option value="all-day">Daytime, until 22:00</option></select></label>
                <label>Earliest start<input type="time" value={athlete.forecastEarliestStart || ""} onChange={e=>set("forecastEarliestStart",e.target.value||null)}/><span className="hint">Local time where you train. Leave blank to use your recent sleep: suggestions start 45 minutes after your usual wake time, and never before this. With neither, no start time is guessed.</span></label>
              </div>
              {showPlace ? <div className="form-grid">
                <label className="span-2">Place name<input value={athlete.forecastLocation?.label || ""} onChange={(e) => set("forecastLocation", { label: e.target.value, latitude: athlete.forecastLocation?.latitude ?? 0, longitude: athlete.forecastLocation?.longitude ?? 0 })} /></label>
                <label>Latitude<input type="number" inputMode="decimal" min="-90" max="90" step="any" value={forecastLat} onChange={(e) => { edited.current = true; setForecastLat(e.target.value); set("forecastLocation", { label: athlete.forecastLocation?.label || "Upcoming training location", latitude: 0, longitude: 0 }); }} /></label>
                <label>Longitude<input type="number" inputMode="decimal" min="-180" max="180" step="any" value={forecastLon} onChange={(e) => { edited.current = true; setForecastLon(e.target.value); set("forecastLocation", { label: athlete.forecastLocation?.label || "Upcoming training location", latitude: 0, longitude: 0 }); }} /></label>
                <div><button type="button" className="text-btn" onClick={() => { set("forecastLocation", null); setForecastLat(""); setForecastLon(""); }}>Clear location</button></div>
              </div> : null}
            </section>

            <div className="settings-save">
              <button className="btn" type="submit">Save changes</button>
              {message ? <p className="save-note" role="status">{message}</p> : null}
              {error ? <p className="error" role="alert">{error}</p> : null}
            </div>
          </fieldset>
        </form>

        <section className="settings-section" aria-labelledby="set-look">
          <h2 id="set-look">Appearance</h2>
          <ThemeSettings />
        </section>

        <section className="settings-section" aria-labelledby="set-device">
          <h2 id="set-device">This device</h2>
          <SnapshotSettings />
          {source === "api" ? <PushSettings /> : null}
        </section>

        <section className="settings-section" aria-labelledby="set-data">
          <h2 id="set-data">Data and privacy</h2>
          <p className="hint">Your profile is stored privately for your signed-in account. New profiles start empty. The Garmin key is never entered here.</p>

          <div className="setting-row">
            <div className="setting-text"><h3>Garmin sync</h3><p>{sync.sample ? "Demo mode. Garmin is not called." : sync.lastSyncAt ? `Last synced ${when(sync.lastSyncAt)}` : "Not synced yet"}</p></div>
            <button className="btn-ghost" type="button" disabled={sync.sample || syncing} onClick={() => void refreshTrainingData()}>{syncing ? "Syncing…" : "Sync now"}</button>
          </div>
          {syncMessage ? <p className="hint" role="status">{syncMessage}</p> : null}
          <details className="more">
            <summary>Connection details</summary>
            <dl className="fact-list">
              <div><dt>Mode</dt><dd>{sync.mode}</dd></div>
              <div><dt>Garmin key</dt><dd>{sync.secretConfigured ? "Configured" : "Not configured"} · source: {sync.secretSource}</dd></div>
              <div><dt>Sign-in required</dt><dd>{sync.authRequired ? "Yes" : "No"}</dd></div>
              <div><dt>Last sync</dt><dd>{sync.lastSyncAt ? when(sync.lastSyncAt) : "Never"}</dd></div>
              <div><dt>Garmin session</dt><dd>{sync.tokenExpiresAt ? `Token expires ${when(sync.tokenExpiresAt)}` : "No token cached"}</dd></div>
            </dl>
            <p>Demo mode does not call Garmin, even if a key is present in the server environment. Live mode reads the key from Secret Manager, or from the server’s environment variable on a laptop, and keeps the 24-hour token on the server.</p>
          </details>

          <div className="setting-row">
            <div className="setting-text"><h3>Weather for past runs</h3><p>Fill in weather for runs that are missing it.</p></div>
            {backfilling ? <button className="btn-ghost" type="button" onClick={pauseWeatherBackfill}>Pause</button> : <button className="btn-ghost" type="button" disabled={source !== "api" || sync.sample || syncing} onClick={() => void startWeatherBackfill()}>Fill in</button>}
          </div>
          <details className="more">
            <summary>How the weather fill works</summary>
            <p>It fills pending run-time weather in batches of up to three, using the existing Garmin sync and the Open-Meteo lookup. Keep this app open. Closing it pauses the work; saved batches stay on the server. Runs without usable GPS or a start time cannot be filled.</p>
          </details>

          {source === "api" ? <ProfileImport onImported={() => { edited.current = false; reload(); }} /> : null}

          <details className="more">
            <summary>Record a private voice note</summary>
            <VoiceCapture context="settings" disabled={source !== "api"} />
          </details>

          <details className="more">
            <summary>What triggers a warning</summary>
            <ul className="rule-list">
              <li>Form (TSB) below {training.tsbOverreached} counts as overreached.</li>
              <li>Form between {training.tsbFatigued} and {training.tsbPeak} is the peak band.</li>
              <li>A load ratio (ACWR) above {training.acwrDanger} is the stop line.</li>
              <li>The heat penalty starts at {training.tempThresholdC} °C.</li>
              <li>Resting heart rate is flagged at +{outlier.restingHrSpikeBpm} bpm.</li>
              <li>Low recovery is flagged when two days in a week have at least two of these low together: Body Battery, sleep score, and HRV against its weekly average.</li>
            </ul>
          </details>
        </section>

        <section className="settings-section" aria-labelledby="set-account">
          <h2 id="set-account">Account</h2>
          <div className="setting-row">
            <div className="setting-text"><h3>{account || "Signed in"}</h3><p>Signing out also removes training snapshots saved on this device.</p></div>
            <button className="btn-ghost" type="button" onClick={() => window.dispatchEvent(new Event("training-lab-sign-out"))}>Sign out</button>
          </div>
        </section>
      </div>
    </Shell>
  );
}
