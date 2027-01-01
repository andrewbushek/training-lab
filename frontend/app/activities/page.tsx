"use client";

import Link from "next/link";
import { useMemo, useState } from "react";
import { SessionCard } from "@/components/SessionCard";
import { Shell } from "@/components/Shell";
import { MapCredit } from "@/components/StreetMap";
import { ActivityTrends } from "@/components/TrainingCharts";
import { TrainingNavigation } from "@/components/TrainingNavigation";
import { useLab } from "@/lib/api";
import { catalog } from "@/lib/catalog";
import { miles, sportLabel } from "@/lib/format";
import { activitySport } from "@/lib/sport-style";
import type { ActivitySummary } from "@/lib/types";

const PAGE = 20;
const DAY = 86400000;

// The Monday that starts the week holding this date.
function weekStart(iso: string): string {
  const date = new Date(`${iso.slice(0, 10)}T12:00:00Z`);
  if (Number.isNaN(date.getTime())) return iso.slice(0, 10);
  date.setUTCDate(date.getUTCDate() - ((date.getUTCDay() + 6) % 7));
  return date.toISOString().slice(0, 10);
}

function weekName(monday: string, thisMonday: string): string {
  const start = new Date(`${monday}T12:00:00Z`);
  const weeksAgo = Math.round((Date.parse(`${thisMonday}T12:00:00Z`) - start.getTime()) / (7 * DAY));
  if (weeksAgo === 0) return "This week";
  if (weeksAgo === 1) return "Last week";
  const end = new Date(start.getTime() + 6 * DAY);
  const sameYear = monday.slice(0, 4) === thisMonday.slice(0, 4);
  const format = new Intl.DateTimeFormat(undefined, { timeZone: "UTC", day: "numeric", month: "short", ...(sameYear ? {} : { year: "numeric" }) });
  try { return format.formatRange(start, end); } catch { return `${format.format(start)} to ${format.format(end)}`; }
}

type Week = { monday: string; rows: ActivitySummary[] };

function byWeek(rows: ActivitySummary[]): Week[] {
  const weeks: Week[] = [];
  for (const activity of [...rows].sort((a, b) => b.date.localeCompare(a.date))) {
    const monday = weekStart(activity.date);
    const last = weeks[weeks.length - 1];
    if (last && last.monday === monday) last.rows.push(activity);
    else weeks.push({ monday, rows: [activity] });
  }
  return weeks;
}

// Running miles when the week has runs; otherwise whatever distance was covered.
function WeekTotal({ rows }: { rows: ActivitySummary[] }) {
  const runs = rows.filter((activity) => activity.sport === "running");
  const counted = runs.length ? runs : rows;
  const meters = counted.reduce((sum, activity) => sum + (activity.distanceMeters || 0), 0);
  const sessions = `${rows.length} ${rows.length === 1 ? "session" : "sessions"}`;
  if (meters <= 0) return <p className="log-week-total">{sessions}</p>;
  const mixed = runs.length > 0 && runs.length < rows.length;
  return <p className="log-week-total"><strong className="num">{miles(meters)}</strong> {mixed ? "mi run" : "mi"} · {sessions}</p>;
}

function SearchIcon() {
  return <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true"><circle cx="11" cy="11" r="7" /><path d="m20 20-3.5-3.5" /></svg>;
}

export default function LogPage() {
  const { data, source } = useLab("/activities", catalog.activities);
  const [sport, setSport] = useState("all");
  const [query, setQuery] = useState("");
  const [limit, setLimit] = useState(PAGE);
  const [trendsOpen, setTrendsOpen] = useState(false);
  const counts = useMemo(() => {
    const tally = new Map<string, number>();
    for (const activity of data.activities) tally.set(activitySport(activity), (tally.get(activitySport(activity)) || 0) + 1);
    return tally;
  }, [data.activities]);
  // Most-used sport first.
  const availableSports = [...counts.keys()].sort((a, b) => (counts.get(b) || 0) - (counts.get(a) || 0) || a.localeCompare(b));
  const rows = useMemo(() => {
    const needle = query.trim().toLowerCase();
    return data.activities.filter((activity) => {
      if (sport !== "all" && activitySport(activity) !== sport) return false;
      return !needle || activity.name.toLowerCase().includes(needle);
    });
  }, [data.activities, sport, query]);
  const weeks = useMemo(() => byWeek(rows), [rows]);
  // Show whole weeks, so a week's total always matches the rows under it.
  const shown: Week[] = [];
  let count = 0;
  for (const week of weeks) {
    if (count >= limit) break;
    shown.push(week);
    count += week.rows.length;
  }
  const remaining = rows.length - count;
  const thisMonday = weekStart(data.meta.asOf);
  const filtered = sport !== "all" || query.trim() !== "";
  const pick = (key: string) => { setSport(key); setLimit(PAGE); };
  return (
    <Shell meta={data.meta} source={source}>
      <TrainingNavigation />
      {source === "loading" ? <p className="empty">Loading your sessions…</p> : (
        <div className="log-screen">
          <h1>Training log</h1>
          <div className="log-tools">
            <div className="log-chips" role="group" aria-label="Filter by sport">
              {["all", ...availableSports].map((key) => (
                <button key={key} type="button" className="log-chip" aria-pressed={sport === key} onClick={() => pick(key)}>
                  <span>{key === "all" ? "All" : sportLabel(key)}</span>
                  <small>{key === "all" ? data.activities.length : counts.get(key)}</small>
                </button>
              ))}
            </div>
            <div className="log-search">
              <SearchIcon />
              <input type="search" value={query} onChange={(event) => { setQuery(event.target.value); setLimit(PAGE); }} aria-label="Search the log" placeholder="Search sessions" enterKeyHint="search" />
            </div>
          </div>

          {filtered ? <p className="sr-only" role="status">{rows.length} {rows.length === 1 ? "session matches" : "sessions match"}</p> : null}
          {rows.length === 0 ? (
            <div className="log-empty">
              {filtered ? <>
                <p>No sessions match that. Try a different word or sport.</p>
                <button type="button" className="btn-ghost" onClick={() => { setSport("all"); setQuery(""); setLimit(PAGE); }}>Show every session</button>
              </> : <>
                <p>No sessions here yet. Sync your watch and they will show up.</p>
                <Link className="btn-ghost" href="/settings">Go to Settings</Link>
              </>}
            </div>
          ) : (
            <div className="log-weeks">
              {shown.map((week) => (
                <section className="log-week" key={week.monday} aria-labelledby={`week-${week.monday}`}>
                  <header className="log-week-head">
                    <h2 id={`week-${week.monday}`}>{weekName(week.monday, thisMonday)}</h2>
                    <WeekTotal rows={week.rows} />
                  </header>
                  <div className="log-list">
                    {week.rows.map((activity) => <SessionCard key={activity.id} activity={activity} />)}
                  </div>
                </section>
              ))}
            </div>
          )}
          {remaining > 0 ? (
            <button type="button" className="btn-ghost log-more" onClick={() => setLimit(limit + PAGE * 2)}>Show earlier weeks</button>
          ) : null}
          {rows.some((activity) => activity.route && activity.startLat != null) ? <MapCredit /> : null}

          <details className="trends log-trends" onToggle={(event) => setTrendsOpen((event.target as HTMLDetailsElement).open)}>
            <summary>Calendar and trends</summary>
            {trendsOpen ? <ActivityTrends activities={data.activities} asOf={data.meta.asOf} /> : null}
          </details>
        </div>
      )}
    </Shell>
  );
}
