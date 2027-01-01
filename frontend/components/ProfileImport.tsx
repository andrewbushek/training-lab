"use client";

import { useRef, useState } from "react";
import { postJson } from "@/lib/api";

type ImportFile = { schemaVersion: 1; athlete: Record<string, unknown> };
export function ProfileImport({ onImported }: { onImported: () => void }) {
  const [draft, setDraft] = useState<ImportFile>();
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const owner = useRef<unknown>(undefined);
  const pending = useRef(false);
  const selection = useRef(0);
  async function choose(file?: File) {
    const selected = ++selection.current;
    setDraft(undefined); setNote("");
    if (!file) return;
    const current = window.__trainingLabAuth?.currentUser;
    try {
      if (!current) throw Error("Sign in before choosing a private profile.");
      if (file.size > 32768) throw Error("Choose a JSON profile file smaller than 32 KB.");
      const value = JSON.parse(await file.text());
      if (selected !== selection.current) return;
      if (window.__trainingLabAuth?.currentUser !== current) throw Error("Your account changed. Choose the file again.");
      if (value?.schemaVersion !== 1 || !value.athlete || typeof value.athlete !== "object" || Array.isArray(value.athlete)) throw Error("Choose a version 1 profile JSON file.");
      const fields = new Set(["name", "currentAge", "goalMarathonSeconds", "goalTime", "bqTargets", "bqCutoffBufferSeconds", "triathlonGoal", "prMarathonSeconds", "prTime", "prHalfSeconds", "prDate", "prRaceName", "prBuildStart", "prBuildEnd", "timezone", "races", "primaryRaceId", "forecastLocation", "forecastLocationMode", "forecastWindow"]);
      if (Object.keys(value).some(key => !["schemaVersion", "athlete"].includes(key)) || Object.keys(value.athlete).some(key => !fields.has(key))) throw Error("This file includes unsupported fields. Nothing has been sent.");
      const known = (object: unknown, keys: string[]) => object != null && typeof object === "object" && !Array.isArray(object) && Object.keys(object).every(key => keys.includes(key));
      if ((value.athlete.forecastLocation != null && !known(value.athlete.forecastLocation, ["label", "latitude", "longitude"])) ||
        (value.athlete.races != null && (!Array.isArray(value.athlete.races) || value.athlete.races.some((race: Record<string, unknown>) => !known(race, ["id", "name", "date", "sport", "distanceKm", "goalSeconds", "legs", "course"]) || (race.course != null && !known(race.course, ["distanceKm", "heightsM"])) || (race.legs != null && (!Array.isArray(race.legs) || race.legs.some((leg: Record<string, unknown>) => !known(leg, ["sport", "distanceKm", "goalSeconds", "course"]) || (leg.course != null && !known(leg.course, ["distanceKm", "heightsM"]))))))))) throw Error("This file includes unsupported fields. Nothing has been sent.");
      owner.current = current;
      setDraft(value);
      setNote("File loaded on this device only. Review the fields below before saving.");
    } catch (error) { if (selected !== selection.current) return; setNote(error instanceof SyntaxError ? "The file is not valid JSON." : error instanceof Error ? error.message : "Could not read the profile."); }
  }
  async function save() {
    if (!draft || pending.current) return;
    if (window.__trainingLabAuth?.currentUser !== owner.current) { setDraft(undefined); setNote("Your account changed. Choose the file again."); return; }
    const selected = selection.current;
    const selectedOwner = owner.current;
    pending.current = true;
    setBusy(true);
    try {
      await postJson("/profile/import", draft);
      if (selected !== selection.current || window.__trainingLabAuth?.currentUser !== selectedOwner) return;
      selection.current++;
      setDraft(undefined); setNote("Profile saved privately for your signed-in account."); onImported();
    } catch (error) { if (selected === selection.current && window.__trainingLabAuth?.currentUser === selectedOwner) setNote((error instanceof Error ? error.message : "The profile could not be imported.") + " Check Settings before retrying; the profile may have been saved."); }
    finally { pending.current = false; setBusy(false); }
  }
  return <details className="more profile-import">
    <summary>Import a profile from a file</summary>
    <p>Choose your own profile file (JSON). Saving sends it to this app’s protected server, where it is stored for your account only. It never goes into source code or GitHub. Importing only creates a new profile; to change an existing one, edit the fields above.</p>
    <input aria-label="Choose profile JSON" type="file" accept=".json,application/json" disabled={busy} onChange={event => void choose(event.target.files?.[0])} />
    {draft ? <>
      <dl className="fact-list">{Object.entries(draft.athlete).map(([key, value]) => <div key={key}><dt>{key}</dt><dd style={{ overflowWrap: "anywhere" }}>{typeof value === "string" ? value || "Empty" : JSON.stringify(value)}</dd></div>)}</dl>
      <button className="btn" type="button" disabled={busy} onClick={() => void save()}>{busy ? "Saving…" : "Save profile privately"}</button>
      <button className="btn-ghost" type="button" disabled={busy} onClick={() => { selection.current++; setDraft(undefined); setNote(""); }}>Cancel import</button>
    </> : null}
    {note ? <p className="hint" role="status">{note}</p> : null}
  </details>;
}
