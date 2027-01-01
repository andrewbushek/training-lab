"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import type { Meta } from "@/lib/types";
import { longDate } from "@/lib/format";
import { Logo } from "@/components/Logo";
import { RefreshButton } from "@/components/RefreshButton";
import { usePullRefresh } from "@/components/usePullRefresh";
import { ThemeSettings } from "@/components/ThemeSwitch";
import { syncMessage, syncedLabel } from "@/lib/sync-message";
import { refreshTrainingData } from "@/lib/refresh";
import { useAutoRefresh } from "@/components/useAutoRefresh";


const DESK = [
  ["/", "Today"],
  ["/plan", "Plan"],
  ["/coach", "Coach"],
  ["/activities", "Training"],
  ["/races", "Races"],
  ["/health", "Meals"],
  ["/energy", "Energy"],
  ["/load", "Load"],
  ["/fitness", "Fitness"],
  ["/notes", "Notes"],
  ["/settings", "Settings"],
] as const;

// Coach sits in the middle of the phone bar: talking to it is the main action.
const TABS = [
  { href: "/", label: "Today", icon: "today" },
  { href: "/plan", label: "Plan", icon: "plan" },
  { href: "/coach", label: "Coach", icon: "coach" },
  { href: "/activities", label: "Training", icon: "log" },
  { href: "/health", label: "Meals", icon: "meals" },
] as const;

function NavIcon({ name }: { name: (typeof TABS)[number]["icon"] | "more" }) {
  const paths = {
    today: <path d="M4.5 10.9 12 4.6l7.5 6.3v6.7a2.4 2.4 0 0 1-2.4 2.4H6.9a2.4 2.4 0 0 1-2.4-2.4z" />,
    plan: <><rect x="4" y="5" width="16" height="15" rx="3" /><path d="M4 10h16M9 3v4M15 3v4" /></>,
    // A run on the map: start, road, finish.
    log: <><circle cx="6" cy="18.2" r="2.2" /><circle cx="18" cy="5.8" r="2.2" /><path d="M8.2 18.2h7.7a3.1 3.1 0 0 0 0-6.2H8.1a3.1 3.1 0 0 1 0-6.2h7.7" /></>,
    meals: <path d="M5 3.5v4.7a3 3 0 0 0 6 0V3.5M8 3.5v17M18.5 20.5v-17c-2.7 1.3-3.8 4.2-3.8 7.3 0 1.7.9 2.7 2.2 2.7h1.6" />,
    // Drawn taller than the others, so it is scaled to match them.
    coach: <g transform="matrix(.8 0 0 .8 2.4 2.2)" strokeWidth="2.25"><rect x="9" y="2" width="6" height="13" rx="3" /><path d="M5 10v2a7 7 0 0 0 14 0v-2M12 19v3" /></g>,
    energy: <><path d="M4 19V11M12 19V5M20 19V8" /><path d="M2 21h20" /></>,
    more: <><circle cx="5" cy="12" r="1" /><circle cx="12" cy="12" r="1" /><circle cx="19" cy="12" r="1" /></>,
  };
  return <svg className="nav-icon" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">{paths[name]}</svg>;
}

const MORE = [
  { href: "/races", label: "Races" },
  { href: "/energy", label: "Energy" },
  { href: "/load", label: "Load" },
  { href: "/fitness", label: "Fitness" },
  { href: "/recovery", label: "Recovery" },
  { href: "/notes", label: "Notes" },
  { href: "/settings", label: "Settings" },
] as const;

function pathOf(pathname: string) {
  return pathname.replace(/\/$/, "") || "/";
}

export function Shell({
  meta,
  source,
  title,
  note,
  children,
  keepContent = false,
}: {
  /** On a phone, the page's name in the header itself, with a short note after the last sync. The page keeps its own heading for screen readers. */
  title?: string;
  note?: string;
  keepContent?: boolean;
  meta?: Meta;
  source?: "loading" | "sample" | "api" | "error";
  children: React.ReactNode;
}) {
  const pathname = usePathname() || "/";
  const current = pathOf(pathname);
  const loading = source === "loading";
  const failed = source === "error";
  const sample = !loading && !failed && (!meta || meta.sample || source !== "api");
  const [more, setMore] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);
  const moreTrigger = useRef<HTMLButtonElement | null>(null);
  const pull = usePullRefresh(more || loading);
  const openMore = (event: React.MouseEvent<HTMLButtonElement>) => { moreTrigger.current = event.currentTarget; setMore(true); };
  const closeMore = () => { setMore(false); moreTrigger.current?.focus(); };
  const moreActive = MORE.some((item) => current === item.href);
  const [scrolled, setScrolled] = useState(false);

  // When Garmin was last synced, in the header. Tapping it syncs now.
  const live = !loading && !failed && !sample;
  const updating = Boolean(meta?.clientSnapshot?.refreshing);
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 60_000);
    return () => clearInterval(timer);
  }, []);
  const synced = syncedLabel(meta?.lastSyncAt, now);
  useAutoRefresh(live ? meta : undefined);

  // The outcome of a refresh shows under the header on the page where it
  // happened. Each page mounts its own Shell, so moving on clears it.
  const noteAtMount = useRef(pull.note);
  const [freshNote, setFreshNote] = useState(false);
  useEffect(() => {
    if (pull.busy || pull.note !== noteAtMount.current) setFreshNote(true);
  }, [pull.busy, pull.note]);
  const syncLine = pull.busy ? pull.note || "Refreshing Garmin data…" : freshNote ? pull.note : "";

  useEffect(() => {
    setMore(false);
  }, [pathname]);

  // A hairline under the header only once content has scrolled beneath it.
  // Phones scroll the page container; wider screens scroll the window.
  useEffect(() => {
    const page = pull.ref.current;
    const check = () => setScrolled((page?.scrollTop ?? 0) > 0 || window.scrollY > 0);
    check();
    page?.addEventListener("scroll", check, { passive: true });
    window.addEventListener("scroll", check, { passive: true });
    return () => {
      page?.removeEventListener("scroll", check);
      window.removeEventListener("scroll", check);
    };
  }, [pull.ref, pathname]);

  useEffect(() => {
    if (more) dialog.current?.showModal();
    else if (dialog.current?.open) dialog.current.close();
  }, [more]);

  // On iPhone the keyboard does not resize the page. iOS slides the whole app
  // up instead, and can leave it there after the keyboard closes: the header
  // goes off the top and the tab bar floats above a blank strip. Size the app
  // to the part of the screen that is actually visible and undo the slide.
  useEffect(() => {
    const view = window.visualViewport;
    if (!view) return;
    const root = document.documentElement;
    // The tallest the visible area has been: the screen with no keyboard.
    let full = 0;
    const turned = () => { full = 0; fit(); };
    const fit = () => {
      if (view.scale > 1.01) { root.style.removeProperty("--app-height"); root.removeAttribute("data-keyboard"); return; }
      full = Math.max(full, view.height);
      const keyboard = full - view.height > 120;
      // Only take over the height while the keyboard is up. An installed
      // iPhone app can report a visible height about one status bar short of
      // the real screen, which left a blank strip under the tab bar. With no
      // keyboard the CSS height is the true one.
      if (keyboard) root.style.setProperty("--app-height", `${Math.round(view.height)}px`);
      else root.style.removeProperty("--app-height");
      root.toggleAttribute("data-keyboard", keyboard);
      if (window.matchMedia("(max-width: 760px)").matches && (window.scrollY > 0 || view.offsetTop > 0)) window.scrollTo(0, 0);
    };
    // Sending a message closes the keyboard, and iOS does not always report
    // that as a resize. Check again once the keyboard has finished closing.
    const timers: ReturnType<typeof setTimeout>[] = [];
    const settle = () => { timers.push(setTimeout(fit, 80), setTimeout(fit, 400)); };
    fit();
    view.addEventListener("resize", fit);
    view.addEventListener("scroll", fit);
    window.addEventListener("scroll", fit, { passive: true });
    document.addEventListener("focusout", settle);
    document.addEventListener("focusin", settle);
    window.addEventListener("orientationchange", turned);
    return () => {
      timers.forEach(clearTimeout);
      window.removeEventListener("orientationchange", turned);
      window.removeEventListener("scroll", fit);
      document.removeEventListener("focusout", settle);
      document.removeEventListener("focusin", settle);
      view.removeEventListener("resize", fit);
      view.removeEventListener("scroll", fit);
      root.style.removeProperty("--app-height");
      root.removeAttribute("data-keyboard");
    };
  }, []);

  return (
    <div className="shell" id="app">
      <header className="top" data-scrolled={scrolled ? "" : undefined} data-title={title ? "" : undefined}>
        <Link href="/" className="mark" aria-label="Training Lab, today">
          <span className="mark-glyph" aria-hidden="true"><Logo /></span>
          <span className="mark-name">Training Lab</span>
        </Link>
        {title ? <p className="top-title" aria-hidden="true">{title}</p> : null}
        <nav className="nav" aria-label="Sections">
          {DESK.map(([href, label]) => {
            const target = href === "/" ? "/" : href;
            const on = current === target || (href === "/activities" && (current.startsWith("/activities") || current === "/activity" || current === "/recovery"));
            return (
              <Link key={href} href={href} className={on ? "active" : undefined} aria-current={on ? "page" : undefined}>
                {label}
              </Link>
            );
          })}
        </nav>
        <div className="head-actions">
          {live && !updating
            ? <button type="button" className="status-dot" data-state={synced.stale ? "stale" : "live"} disabled={pull.busy} aria-label={pull.busy ? "Syncing with Garmin" : `${synced.text}. Sync now`} onClick={() => void refreshTrainingData()}>{pull.busy ? "Syncing…" : synced.text}</button>
            : <span className="status-dot" data-state={failed ? "error" : loading ? "loading" : sample ? "sample" : "live"}>{failed ? "Offline" : loading ? "Loading" : sample ? "Sample data" : "Updating"}</span>}
          {title && note ? <span className="top-note" aria-hidden="true">{note}</span> : null}
          <button type="button" aria-label="More" className="refresh-btn header-more" aria-haspopup="dialog" aria-controls="more-sections" aria-expanded={more} onClick={openMore}><NavIcon name="more" /><span className="header-more-label">More</span></button>
        </div>
      </header>
      <main className="page" ref={pull.ref}>
      {/* One quiet line, only when there is something the athlete should know. */}
      <p className="status-line">{sample
        ? source === "api" ? `Sample ${meta ? longDate(meta.asOf) : "6 November 2026"} · not live Garmin data` : "Bundled sample. The API is not running. No live Garmin data."
        : meta?.clientSnapshot?.failed ? `Couldn’t update. Showing what was saved at ${new Date(meta.clientSnapshot.savedAt).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })}.` : ""}</p>
      <p className="sync-status" role="status" aria-live="polite">{syncLine}</p>
      <div className="pull-indicator" aria-hidden="true" style={{ height: pull.distance ? Math.min(pull.distance, 64) : 0 }}>{pull.distance ? pull.ready ? "Release to refresh" : "Pull to refresh" : ""}</div>{failed ? <section className="card data-error" role="alert"><h1>Couldn’t load this view</h1><p>Your training data is unavailable right now. Check your connection, then try again.</p><button className="btn" onClick={() => window.dispatchEvent(new Event("training-lab-data-refresh"))}>Retry loading</button></section> : loading ? <p className="quiet" role="status">Loading training data…</p> : null}{(!loading && !failed || keepContent) ? children : null}</main>
      <nav className="tabbar" aria-label="Phone sections">
        {TABS.map((tab) => {
          const on = tab.href === "/" ? current === "/" : current === tab.href || (tab.href === "/activities" && (current.startsWith("/activities") || current === "/activity" || current === "/recovery"));
          return (
            <Link key={tab.href} href={tab.href} className={[tab.icon === "coach" ? "tab-coach" : "", on ? "active" : ""].filter(Boolean).join(" ") || undefined} aria-label={tab.label} aria-current={on ? "page" : undefined}>
              <NavIcon name={tab.icon} /><span>{tab.label}</span>
            </Link>
          );
        })}
      </nav>
      <dialog ref={dialog} id="more-sections" className="more-dialog" aria-labelledby="more-title" onCancel={closeMore} onClose={closeMore} onClick={event => { if (event.target === event.currentTarget) { const bounds = event.currentTarget.getBoundingClientRect(); if (event.clientX < bounds.left || event.clientX > bounds.right || event.clientY < bounds.top || event.clientY > bounds.bottom) closeMore(); } }}>
        <div className="more-heading"><h2 id="more-title">More</h2><button type="button" autoFocus onClick={closeMore} aria-label="Close More">Close</button></div>
        <nav aria-label="More sections">
          {MORE.map(item => <Link key={item.href} href={item.href} onClick={closeMore} className={current === item.href ? "active" : undefined} aria-current={current === item.href ? "page" : undefined}>{item.label}</Link>)}
        </nav>
        <ThemeSettings />
        <RefreshButton />
        {!sample && meta?.lastSync?.partial && <p className="more-hint">{syncMessage(meta.lastSync)}</p>}
        <p className="more-hint" role="status" aria-live="polite">{pull.note}</p>
        <p className="more-hint">You can also pull down at the top of a page to refresh. Enable faster reloads on this device in Settings.</p>
        <button type="button" className="sheet-signout" onClick={() => { closeMore(); window.dispatchEvent(new Event("training-lab-sign-out")); }}>Sign out</button>
      </dialog>
    </div>
  );
}
