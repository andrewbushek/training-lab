"use client";

import { useEffect, useState } from "react";
import { snapshotCache } from "@/lib/snapshot-cache";

export function SnapshotSettings() {
  const [enabled, setEnabled] = useState(false);
  const [note, setNote] = useState("");
  useEffect(() => { setEnabled(snapshotCache.enabled()); }, []);
  function change(value: boolean) {
    const saved = snapshotCache.setEnabled(value);
    setEnabled(snapshotCache.enabled());
    setNote(saved ? value ? "Device snapshots enabled. Visited training views will be saved here." : "Saved snapshots removed from this device." : "This browser could not save snapshots. Navigation will still reuse data in memory.");
  }
  return <div className="device-setting">
    <label className="switch-row"><span className="switch-text"><strong id="snapshot-heading">Open faster on this device</strong><span>Remember training snapshots in this browser. Use only on your personal device.</span></span><input type="checkbox" role="switch" aria-labelledby="snapshot-heading" checked={enabled} onChange={event => change(event.target.checked)} /></label>
    {note ? <p className="hint" role="status">{note}</p> : null}
    <details className="more">
      <summary>What is stored, and who can see it</summary>
      <p>This stores training and recovery data in this browser. Saved snapshots expire after 24 hours and are removed the next time the app opens. Anyone using this browser while you remain signed in may see it. Notes, Coach replies and attachments are not saved here.</p>
      <p>Your account is checked with the server before saved data is shown after reopening. Sign out or turn this off to remove device snapshots. Garmin refresh stays available by pulling down or in More.</p>
    </details>
  </div>;
}
