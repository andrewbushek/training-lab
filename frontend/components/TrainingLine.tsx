"use client";

import { useEffect, useId, useRef, useState } from "react";
import { distance, type Unit } from "@/lib/daily-coach";
import { sessionEffort } from "@/lib/effort";
import { shortDate, weekdayShort } from "@/lib/format";
import type { WeekGlance } from "@/lib/types";

type Day = WeekGlance["days"][number];

function readDay(day: Day, unit: Unit) {
  const run = day.sessions
    .filter((s) => s.sport === "running")
    .reduce((sum, s) => sum + (s.distanceMeters || 0), 0);
  const first =
    day.sessions.find((s) => s.sport === "running") ||
    day.sessions.find((s) => s.sport !== "rest") ||
    day.sessions[0];
  const gap =
    day.sessions.length > 0 &&
    day.sessions.every((s) => s.status === "unrecorded");
  const lift = day.sessions.some((s) => s.sport === "strength");
  const done = day.sessions.some((s) => s.status === "done");
  const effort = first ? sessionEffort(first) : "rest";
  const label = gap
    ? "No activity recorded"
    : day.sessions.map((s) => s.title).join(" + ") || "Rest";
  const miles = run && !gap ? distance(run, unit) : "";
  const value = gap
    ? "–"
    : miles.split(" ")[0] ||
      (effort === "rest"
        ? "Off"
        : first?.durationMinutes
          ? first.durationMinutes + "′"
          : lift
            ? "Lift"
            : effort === "cross"
              ? "XT"
              : "Run");
  return { day, label, value, run, miles, effort, lift, done, gap, first };
}

// Keep both schedules on one distance scale. The detail view also names a
// replacement session when its distance happens to stay the same.
export function TrainingLine({
  days,
  unit = "mi",
  saved,
  move = -1,
}: {
  days: Day[];
  unit?: Unit;
  saved?: Day[];
  move?: number;
}) {
  const id = useId();
  const [focus, setFocus] = useState<string | null>(null);
  const [original, showOriginal] = useState(false);
  const detail = useRef<HTMLDivElement>(null);
  // Keep the selected session above the tabs or the dialog action. Move only
  // the nearest scrolling edge, without taking focus from the active button.
  useEffect(() => {
    if (focus)
      detail.current?.scrollIntoView({ block: "nearest", behavior: "instant" });
  }, [focus, original]);
  const changed = !!saved && saved.some((d, i) => d !== days[i]);
  const shown = changed && original ? saved! : days;
  const readings = shown.map((d) => readDay(d, unit));
  const high = Math.max(
    1,
    ...days.concat(saved || []).map((d) => {
      const r = readDay(d, unit);
      return r.gap ? 0 : r.run;
    }),
  );
  const heights = readings.map(({ gap, run }) => (gap ? 0 : (48 * run) / high));
  const index = shown.findIndex((d) => d.date === focus);
  const row = readings[index];
  const diff = row && saved && saved[index] !== days[index];
  const alt = diff
    ? readDay(original ? days[index] : saved![index], unit)
    : null;
  const swap = changed && !original && move > 0 && move < days.length;
  if (!days.length) return null;
  return (
    <div className="fg-chart" data-compare={changed || undefined}>
      {saved && (
        <div className="fg-switch">
          <strong>
            {changed
              ? original
                ? "Saved runs"
                : "Proposed runs"
              : "No changes"}
          </strong>
          {changed ? (
            <button
              type="button"
              aria-pressed={original}
              onClick={() => showOriginal((v) => !v)}
            >
              {original ? "Show proposal" : "Compare saved"}{" "}
              <span aria-hidden="true">⇄</span>
            </button>
          ) : (
            <span>Next 7 days</span>
          )}
        </div>
      )}
      <div
        className="fg-line"
        role="group"
        aria-label={
          "Inspect each day in " +
          (original ? "saved" : "selected") +
          " schedule, distances in " +
          unit
        }
      >
        {swap && (
          <div className="fg-track" aria-hidden="true">
            <svg
              viewBox={"0 0 " + days.length * 100 + " 64"}
              preserveAspectRatio="none"
            >
              <path
                className="fg-swap"
                d={`M50 ${60 - heights[0]} V5 H${move * 100 + 50} V${60 - heights[move]} m-9 -5 l9 5 9 -5`}
                fill="none"
                stroke="var(--signal)"
                vectorEffect="non-scaling-stroke"
                strokeWidth="1.75"
                pathLength="100"
              />
            </svg>
          </div>
        )}
        {readings.map(
          ({ day, label, value, miles, done, gap, effort, lift }, i) => {
            const selected = i === index;
            return (
              <button
                type="button"
                key={day.date}
                data-effort={effort}
                aria-current={day.relation === "today" ? "date" : undefined}
                data-current={day.relation === "today" || undefined}
                data-change={
                  (changed && saved?.[i] !== days[i] && !original) || undefined
                }
                aria-pressed={selected}
                aria-controls={id}
                aria-label={[
                  weekdayShort(day.date) + " " + (miles || value),
                  shortDate(day.date),
                  label,
                  done ? "completed" : "",
                ]
                  .filter(Boolean)
                  .join(", ")}
                onClick={() => setFocus(selected ? null : day.date)}
              >
                <span>
                  {weekdayShort(day.date)}
                  {done && <em aria-hidden="true">✓</em>}
                </span>
                <i
                  aria-hidden="true"
                  style={{ height: heights[i] }}
                  data-gap={gap || undefined}
                />
                <b> {value}</b>
                <span
                  className={`lane-lift${lift ? " is-on" : ""}`}
                  data-effort="strength"
                  aria-hidden="true"
                />
              </button>
            );
          },
        )}
      </div>
      <div id={id} ref={detail} role="status" aria-live="polite">
        {row && (
          <div className="fg-detail">
            <strong>
              {shortDate(row.day.date)} · {row.label}
              {row.miles ? " · " + row.miles : ""}
            </strong>
            {alt ? (
              <span>
                {original ? "Proposed" : "Saved"} · {alt.label} {alt.miles}
              </span>
            ) : (
              <span>
                {row.gap
                  ? "Unconfirmed"
                  : row.done
                    ? "Completed"
                    : row.first?.paceLabel ||
                      (row.effort === "rest" ? "No run planned" : "Scheduled")}
              </span>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
