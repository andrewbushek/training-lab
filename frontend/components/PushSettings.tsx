"use client";

import { useEffect, useRef, useState } from "react";
import { authenticatedFetch, postJson } from "@/lib/api";
import { base64UrlToBytes, pushSupport, type PushSupport } from "@/lib/push";
import type { PushStatus } from "@/lib/types";

type View = "loading" | "server-off" | "error" | PushSupport;

const BLOCKED = "Notifications are blocked for this app. Allow them in iPhone Settings.";

/** The service worker that shows notifications. Registered at app start; wait briefly if it is still starting. */
async function worker(): Promise<ServiceWorkerRegistration> {
  const existing = await navigator.serviceWorker.getRegistration();
  if (existing) return existing;
  return Promise.race([
    navigator.serviceWorker.ready,
    new Promise<never>((_, reject) => setTimeout(() => reject(new Error("The app is still starting up. Try again in a moment.")), 8000)),
  ]);
}

/** One switch for this device: notifications for the morning brief and the Sunday review. */
export function PushSettings() {
  const [view, setView] = useState<View>("loading");
  const [on, setOn] = useState(false);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");
  const [failed, setFailed] = useState(false);
  const key = useRef<string | null>(null);
  const lock = useRef(false);

  useEffect(() => {
    let cancel = false;
    (async () => {
      const support = pushSupport({
        serviceWorker: "serviceWorker" in navigator, pushManager: "PushManager" in window, notification: "Notification" in window,
        userAgent: navigator.userAgent, touchMac: navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1,
        standalone: Boolean(window.matchMedia?.("(display-mode: standalone)").matches || (navigator as { standalone?: boolean }).standalone),
      });
      try {
        const response = await authenticatedFetch("/push");
        if (!response.ok) throw new Error("Push status unavailable.");
        const status = await response.json() as PushStatus;
        if (cancel) return;
        if (!status.available || !status.publicKey) { setView("server-off"); return; }
        key.current = status.publicKey;
        if (support !== "ok") { setView(support); return; }
        // The switch shows what this device has, not what the server remembers.
        let subscribed = false;
        try { subscribed = Boolean(await (await navigator.serviceWorker.getRegistration())?.pushManager.getSubscription()); } catch { /* treated as off */ }
        if (cancel) return;
        setOn(subscribed);
        setView("ok");
      } catch {
        if (!cancel) setView("error");
      }
    })();
    return () => { cancel = true; };
  }, []);

  function say(text: string, isError = false) { setNote(text); setFailed(isError); }

  async function turnOn() {
    // Asking for permission has to be the first thing the tap does, or iPhone ignores it.
    const permission = await Notification.requestPermission();
    if (permission !== "granted") { say(BLOCKED, true); return; }
    const registration = await worker();
    const options = { userVisibleOnly: true, applicationServerKey: base64UrlToBytes(key.current || "") };
    let subscription: PushSubscription;
    try {
      subscription = await registration.pushManager.subscribe(options);
    } catch {
      // A subscription left over from an older server key blocks a new one. Clear it and try once more.
      await (await registration.pushManager.getSubscription())?.unsubscribe();
      subscription = await registration.pushManager.subscribe(options);
    }
    try {
      await postJson<{ ok: boolean; devices: number }>("/push/subscribe", subscription.toJSON());
    } catch (cause) {
      // The server does not know this device, so it could never be reached. Leave the switch off.
      await subscription.unsubscribe().catch(() => {});
      throw cause;
    }
    setOn(true);
    say("Notifications are on for this device.");
  }

  async function turnOff() {
    const registration = await worker();
    const subscription = await registration.pushManager.getSubscription();
    if (subscription) {
      await subscription.unsubscribe();
      setOn(false);
      try { await postJson<{ ok: boolean; devices: number }>("/push/unsubscribe", { endpoint: subscription.endpoint }); }
      catch { say("Notifications are off on this device. The server could not be told just now; it stops sending once it sees the device has gone."); return; }
    }
    setOn(false);
    say("Notifications are off for this device.");
  }

  async function change(next: boolean) {
    if (lock.current) return;
    lock.current = true; setBusy(true); say("");
    try { await (next ? turnOn() : turnOff()); }
    catch (cause) {
      const denied = typeof Notification !== "undefined" && Notification.permission === "denied";
      say(denied ? BLOCKED : `${cause instanceof Error && cause.message ? cause.message : "That did not work."} Notifications were not changed; try again.`, true);
    }
    finally { lock.current = false; setBusy(false); }
  }

  async function test() {
    if (lock.current) return;
    lock.current = true; setBusy(true); say("");
    try {
      const result = await postJson<{ sent: number }>("/push/test", {});
      if (result.sent > 0) say("Sent");
      else say("The server has no device to send to. Turn notifications off and on again, then send another test.", true);
    } catch (cause) {
      say(`${cause instanceof Error && cause.message ? cause.message : "The test could not be sent."} Try again in a moment.`, true);
    } finally { lock.current = false; setBusy(false); }
  }

  if (view === "loading") return null;
  const why = view === "needs-install" ? "Add Training Lab to your home screen to turn on notifications."
    : view === "unsupported" ? "This browser cannot show notifications. On an iPhone, open Training Lab from your home screen."
    : view === "server-off" ? "Notifications are not set up on the server yet."
    : view === "error" ? "Could not check notifications just now. Reopen Settings when you are connected."
    : "";

  return <div className="device-setting push-setting">
    <div className="setting-row">
      <div className="setting-text">
        <h3 id="push-heading">Morning brief and Sunday review notifications</h3>
        <p id="push-help">{why || "Get Coach’s note each morning and your week in review on Sunday evening on this device."}</p>
      </div>
      {view === "ok" ? <input type="checkbox" role="switch" aria-labelledby="push-heading" aria-describedby="push-help" checked={on} disabled={busy} onChange={event => void change(event.target.checked)} /> : null}
    </div>
    {view === "ok" && on ? <button className="btn-ghost" type="button" disabled={busy} onClick={() => void test()}>Send a test</button> : null}
    {note ? <p className={failed ? "error" : "hint"} role={failed ? "alert" : "status"}>{note}</p> : null}
  </div>;
}
