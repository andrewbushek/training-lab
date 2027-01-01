"use client";

import { useMemo, useState } from "react";
import Link from "next/link";
import { daySports, sportBands, sportColor, sportNames, activitySport } from "@/lib/sport-style";
import { sportLabel } from "@/lib/format";
import {
  Bar,
  CartesianGrid,
  ComposedChart,
  Line,
  ResponsiveContainer,
  ReferenceLine,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { ActivitySummary, PlanDay, TodayResponse } from "@/lib/types";
import { shortDate } from "@/lib/format";
import { catalog } from "@/lib/catalog";
import {
  dayShift,
  fillDates,
  mondayStart,
  weightedPace,
  METERS_PER_MILE,
} from "@/lib/chart-data";
import { ChartKey, RangeSwitch, chartAxis, chartColor, chartCursor, chartMargin } from "./Charts";

const MILE = METERS_PER_MILE;
const colors = [chartColor.main, chartColor.second, chartColor.quiet, chartColor.cool];
const plannedFill = "color-mix(in srgb, var(--brand) 32%, transparent)";
const sleepFill = "color-mix(in srgb, var(--chart-blue) 50%, transparent)";
type Row = Record<string, string | number | null>;
type Series = {
  key: string;
  name: string;
  unit: string;
  color: string;
  kind?: "bar" | "line";
  pace?: boolean;
  stack?: string;
  axis?: "score";
};
function pace(value: number) {
  const s = Math.round(value);
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}
export function Chart({
  title,
  description,
  data,
  series,
  summary,
  reversed = false,
  yDomain,
  zeroBaseline = false,
}: {
  zeroBaseline?: boolean;
  title: string;
  description: string;
  data: Row[];
  series: Series[];
  summary: string;
  reversed?: boolean;
  yDomain?: [number | "auto", number | "auto"];
}) {
  const hasData = data.some((row) =>
    series.some((s) => typeof row[s.key] === "number"),
  );
  const sharedUnit = series.every((s) => s.unit === series[0]?.unit) ? series[0]?.unit : undefined;
  const stackTop = new Map(series.filter((s) => s.stack).map((s) => [s.stack, s.key]));
  return (
    <article className="chart-card training-chart fig">
      <h3 className="fig-title">{title}</h3>
      {hasData ? (
        <>
          <p className="chart-summary">{summary}</p>
          <ChartKey
            items={series.length > 1 ? series.map((s) => ({ name: sharedUnit ? s.name : `${s.name}${s.axis ? ", right axis" : ""} (${s.unit})`, color: s.color, kind: s.kind === "bar" ? "bar" as const : "line" as const })) : []}
            unit={sharedUnit && sharedUnit !== "load" && sharedUnit !== "score" ? sharedUnit : undefined}
          />
          <div
            className="chart-box"
            role="img"
            aria-label={`${title}. ${summary}`}
          >
            <ResponsiveContainer width="100%" height="100%" minWidth={0}>
              <ComposedChart data={data} margin={chartMargin} barCategoryGap="24%">
                <CartesianGrid
                  stroke="var(--chart-grid)"
                  vertical={false}
                />
                <XAxis
                  dataKey="label"
                  tick={chartAxis}
                  axisLine={false}
                  tickLine={false}
                  tickMargin={8}
                  minTickGap={40}
                  interval="preserveStartEnd"
                />
                <YAxis
                  tick={chartAxis}
                  axisLine={false}
                  tickLine={false}
                  width={38}
                  tickCount={5}
                  reversed={reversed}
                  tickFormatter={reversed ? (v: number) => pace(v) : undefined}
                  domain={
                    yDomain ?? (reversed
                      ? ["dataMin - 20", "dataMax + 20"]
                      : series.some((s) => s.kind === "bar")
                        ? [0, "auto"]
                        : ["auto", "auto"])
                  }
                />
                {series.some(s => s.axis === "score") && <YAxis yAxisId="score" orientation="right" domain={[0, 100]} width={30} ticks={[0, 50, 100]} tick={chartAxis} axisLine={false} tickLine={false} />}
                {zeroBaseline && <ReferenceLine ifOverflow="extendDomain" y={0} stroke="var(--chart-reference)" label={{value:"Balance",position:"insideTopRight",fill:"var(--muted)",fontSize:12}} />}
                <Tooltip
                  cursor={chartCursor}
                  content={({ active, payload, label }) =>
                    active && payload?.some((item) => typeof item.value === "number") ? (
                      <div className="tip">
                        <p className="tip-label">{label}</p>
                        {payload.map((item) => {
                          const s = series.find((x) => x.name === item.name);
                          return typeof item.value === "number" && s ? (
                            <div className="tip-row" key={s.key}>
                              <i className="swatch" style={{ background: s.color }} aria-hidden="true" />
                              <span>{s.name}</span>
                              <strong>
                                {s.pace
                                  ? pace(item.value)
                                  : item.value.toFixed(1)}{" "}
                                {/^\d/.test(s.unit) ? "" : s.unit}
                              </strong>
                            </div>
                          ) : null;
                        })}
                      </div>
                    ) : null
                  }
                />
                {series.map((s) =>
                  s.kind === "bar" ? (
                    <Bar
                      key={s.key}
                      yAxisId={s.axis || 0}
                      dataKey={s.key}
                      name={s.name}
                      fill={s.color}
                      stackId={s.stack}
                      maxBarSize={22}
                      radius={!s.stack || stackTop.get(s.stack) === s.key ? [3, 3, 0, 0] : 0}
                      isAnimationActive={false}
                    />
                  ) : (
                    <Line
                      key={s.key}
                      yAxisId={s.axis || 0}
                      dataKey={s.key}
                      name={s.name}
                      stroke={s.color}
                      strokeWidth={2}
                      strokeLinecap="round"
                      strokeLinejoin="round"
                      dot={data.filter(row => typeof row[s.key] === "number").length < 20 ? { r: 2.5, strokeWidth: 0, fill: s.color } : false}
                      activeDot={{ r: 4, strokeWidth: 0 }}
                      connectNulls={false}
                      isAnimationActive={false}
                    />
                  ),
                )}
              </ComposedChart>
            </ResponsiveContainer>
          </div>
        </>
      ) : (
        <p className="empty">Nothing recorded for this view yet.</p>
      )}
      <details className="chart-more"><summary>{hasData ? "Data and notes" : "About this chart"}</summary><p>{description}</p>{hasData && <div className="chart-table-scroll"><table><caption>{title} · missing readings are unavailable</caption><thead><tr><th scope="col">Date</th>{series.map(s=><th scope="col" key={s.key}>{s.name} ({s.unit})</th>)}</tr></thead><tbody>{data.map((row,i)=><tr key={i}><th scope="row">{row.date || row.label}</th>{series.map(s=><td key={s.key}>{typeof row[s.key]==='number' ? s.pace ? pace(row[s.key] as number) : (row[s.key] as number).toFixed(1) : 'Unavailable'}</td>)}</tr>)}</tbody></table></div>}</details>
    </article>
  );
}
function Range({
  value,
  setValue,
  choices = [14, 30, 90],
}: {
  value: number;
  setValue: (n: number) => void;
  choices?: number[];
}) {
  return <RangeSwitch value={value} setValue={setValue} choices={choices.map((n) => ({ value: n, label: `${n} days` }))} />;
}
function windowRows<T extends { date: string }>(
  rows: T[],
  days: number,
  end: string,
) {
  const start = dayShift(end, 1 - days);
  return rows
    .filter((r) => r.date.slice(0, 10) >= start && r.date.slice(0, 10) <= end)
    .sort((a, b) => a.date.localeCompare(b.date));
}
function dailyRuns(activities: ActivitySummary[]) {
  const map = new Map<
    string,
    { distance: number; duration: number; pacedDistance: number }
  >();
  for (const a of activities) {
    if (a.sport !== "running" || !a.date || !(a.distanceMeters > 0)) continue;
    const date = a.date.slice(0, 10);
    const v = map.get(date) || { distance: 0, duration: 0, pacedDistance: 0 };
    v.distance += a.distanceMeters;
    if (a.pacePerKmSeconds != null && a.pacePerKmSeconds > 0) {
      v.duration += (a.pacePerKmSeconds * a.distanceMeters) / 1000;
      v.pacedDistance += a.distanceMeters;
    }
    map.set(date, v);
  }
  return [...map]
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([date, v]) => ({
      date,
      label: shortDate(date),
      miles: v.distance / MILE,
      pace: weightedPace(v.duration, v.pacedDistance),
    }));
}

export function ActivityTrends({
  activities,
  asOf,
}: {
  activities: ActivitySummary[];
  asOf: string;
}) {
  const [days, setDays] = useState(30);
  const end = asOf.slice(0, 10);
  const runs = useMemo(
    () => windowRows(dailyRuns(activities), days, end),
    [activities, days, end],
  );
  const total = runs.reduce((sum, r) => sum + r.miles, 0);
  return (
    <section className="chart-section">
      <Range value={days} setValue={setDays} />
      <ActivityCalendar activities={activities} end={end} days={days} />
      <details className="training-trends"><summary>Running distance and pace</summary>
      <div className="section-head">
        <div>
          <p className="eyebrow">Running trends</p>
          <h2>Distance and pace</h2>
        </div>

      </div>
      <p className="quiet">
        Run days only; unrecorded days are not assumed to be rest. Cycling is
        excluded.
      </p>
      <div className="chart-grid">
        <Chart
          title="Run distance"
          description="Miles recorded on each run day."
          data={fillDates(runs, days, end).map(r=>({...r,label:shortDate(r.date)}))}
          series={[
            {
              key: "miles",
              name: "Run distance",
              unit: "mi",
              color: colors[0],
              kind: "bar",
            },
          ]}
          summary={`${runs.length} run days, ${total.toFixed(1)} miles in this window.`}
        />
        <Chart
          title="Run pace"
          description="Distance-weighted pace when more than one run was recorded on a day. Lower is faster."
          data={fillDates(runs, days, end).map(r=>({...r,label:shortDate(r.date)}))}
          series={[
            {
              key: "pace",
              name: "Pace",
              unit: "min/mi",
              color: colors[0],
              pace: true,
            },
          ]}
          reversed
          summary={`${runs.filter((r) => r.pace != null).length} days have a recorded pace.`}
        />
      </div>
      </details>
    </section>
  );
}
function ActivityCalendar({
  activities,
  end,
  days,
}: {
  activities: ActivitySummary[];
  end: string;
  days: number;
}) {
  const [selected, setSelected] = useState<string | null>(null);
  const byDate = new Map<string, ActivitySummary[]>();
  for (const activity of activities) {
    const date = activity.date.slice(0,10);
    const rows = byDate.get(date) || [];
    if (!rows.some(row=>row.id===activity.id)) rows.push(activity);
    byDate.set(date,rows);
  }
  const dates = Array.from({ length: days }, (_, i) =>
    dayShift(end, i - days + 1),
  );
  const first = dates[0];
  const lead = (new Date(`${first}T00:00:00Z`).getUTCDay() + 6) % 7;
  const active = selected && dates.includes(selected) ? selected : end;
  return (
    <article className="card chart-card">
      <h2>Activity calendar</h2>
      <p className="quiet">Select a day to see its sessions. Stripes mean multiple sports.</p>
      <p className="chart-summary">
        {shortDate(first)} – {shortDate(end)} · Select a day to inspect it.
      </p>
      <div
        className="activity-calendar"
        aria-label={`Activity calendar for ${days} days`}
      >
        {["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"].map((day) => (
          <span className="calendar-weekday" key={day}>
            {day}
          </span>
        ))}
        {Array.from({ length: lead }, (_, i) => (
          <span key={`blank-${i}`} aria-hidden="true" />
        ))}
        {dates.map((date) => (
          <button
            type="button"
            key={date}
            className="activity-cell"
            style={{background:sportBands(daySports(byDate.get(date)||[]))}}
            aria-label={`${date}: ${(byDate.get(date)||[]).length} recorded activities. ${sportNames(daySports(byDate.get(date)||[])) || "No recorded activity"}`}
            aria-pressed={active === date}
            onClick={() => setSelected(date)}
          >
            <span className="calendar-date">{Number(date.slice(8, 10))}</span>
          </button>
        ))}
      </div>
      <div className="sport-legend" aria-label="Sport colors">{daySports(activities.filter(a=>a.date>=first&&a.date<=end)).map(sport=><span key={sport}><i className="sport-dot" style={{background:sportColor(sport)}} aria-hidden="true" />{sportLabel(sport)}</span>)}</div>
      <section className="calendar-selection" aria-live="polite" aria-label="Selected day sessions"><h3>{shortDate(active)} <span>· {(byDate.get(active)||[]).length} sessions</span></h3>
        {(byDate.get(active)||[]).length ? <ul>{(byDate.get(active)||[]).map(a=><li key={a.id}><Link href={`/activity/?id=${encodeURIComponent(a.id)}`}><span className="sport-dot" style={{background:sportColor(activitySport(a))}} aria-hidden="true"/><span><strong>{a.name}</strong><small>{sportLabel(activitySport(a))}{a.durationSeconds != null ? ` · ${Math.round(a.durationSeconds/60)} min` : ''}</small></span><span aria-hidden="true">→</span></Link></li>)}</ul> : <p>No recorded activity. This does not necessarily mean a rest day.</p>}
      </section>
    </article>
  );
}

function weeklyRuns(activities: ActivitySummary[], end: string) {
  const start = dayShift(end, -55);
  const runs = windowRows(dailyRuns(activities), 56, end);
  const weeks = new Map<string, number>();
  for (const r of runs) {
    const monday = mondayStart(r.date);
    weeks.set(monday, (weeks.get(monday) || 0) + r.miles);
  }
  const firstMonday = mondayStart(start), lastMonday = mondayStart(end);
  const count = Math.round((Date.parse(lastMonday)-Date.parse(firstMonday))/604800000)+1;
  return Array.from({length:count},(_,i)=>{
    const date=dayShift(firstMonday,i*7);
    return {label:`${shortDate(date)}${date < start || dayShift(date,6)>end ? '*' : ''}`,miles:weeks.get(date) ?? null};
  });
}

export function TodayTrends({
  data,
  activities,
}: {
  data: TodayResponse;
  activities: ActivitySummary[] | null;
}) {
  const end = data.date;
  const runs = windowRows(dailyRuns(activities || []), 30, end);
  const weeks = weeklyRuns(activities || [], end);
  const form = fillDates(windowRows(data.formSeries, 30, end), 30, end).map(
    (r) => ({ ...r, label: shortDate(r.date) }),
  );
  const latestForm = windowRows(data.formSeries, 30, end).at(-1);
  const nights = fillDates(windowRows(data.nights, 14, end), 14, end).map(
    (r) => ({ ...r, label: shortDate(r.date) }),
  );
  return (
    <section className="chart-section" aria-label="Training trends">
      <div className="chart-grid">
        {activities ? (
          <>
            <Chart
              title="Miles per run, last 30 days"
              description="Run days in the last 30 days; missing days are not inferred as rest."
              data={fillDates(runs, 30, end).map(r=>({...r,label:shortDate(r.date)}))}
              series={[
                {
                  key: "miles",
                  name: "Run distance",
                  unit: "mi",
                  color: colors[0],
                  kind: "bar",
                },
              ]}
              summary={`${runs.reduce((s, r) => s + r.miles, 0).toFixed(1)} miles across ${runs.length} recorded run days.`}
            />
            <Chart
              title="Run miles per week"
              description="Recorded run miles by Monday-start week over the last 56 days. * marks a partial week; weeks without recorded runs remain gaps."
              data={weeks}
              series={[
                {
                  key: "miles",
                  name: "Run distance",
                  unit: "mi",
                  color: colors[0],
                  kind: "bar",
                },
              ]}
              summary={`${weeks.filter(w=>w.miles!==null).length} weeks with recorded runs.`}
            />
          </>
        ) : (
          <article className="chart-card fig">
            <h3 className="fig-title">Run mileage</h3>
            <p className="chart-summary">
              Run trends show here once your activities load.
            </p>
          </article>
        )}
        <Chart
          title="Fitness and fatigue, last 30 days"
          description="Fitness is CTL, your longer-term load; fatigue is ATL, your recent load. Training Lab estimates both from each activity's training load."
          data={form}
          series={[
            { key: "ctl", name: "Fitness", unit: "load", color: colors[0] },
            { key: "atl", name: "Fatigue", unit: "load", color: colors[1] },
          ]}
          summary={latestForm ? `Fitness ${latestForm.ctl.toFixed(0)} and fatigue ${latestForm.atl.toFixed(0)} on ${shortDate(latestForm.date)}.` : "No fitness or fatigue values in the last 30 days."}
        />
        <Chart
          title="Form, last 30 days"
          description="Form is TSB: CTL minus ATL. It compares recent load with your longer-term baseline, not measured race readiness."
          data={form}
          series={[{ key: "tsb", name: "Form", unit: "load", color: colors[0] }]}
          zeroBaseline
          summary={latestForm ? `Form ${latestForm.tsb > 0 ? "+" : ""}${latestForm.tsb.toFixed(0)} on ${shortDate(latestForm.date)}. Above zero is fresher than usual.` : "No form values in the last 30 days."}
        />
        <Chart
          title="Sleep, last two weeks"
          description="Hours asleep on the left; Garmin sleep score (0–100) on the right. Missing readings stay gaps."
          data={nights}
          series={[
            {
              key: "hours",
              name: "Sleep duration",
              unit: "hours",
              color: sleepFill,
              kind: "bar",
            },
            { key: "score", name: "Sleep score", unit: "0–100", color: colors[0], axis: "score" },
          ]}
          summary={`${data.nights.filter((n) => n.date >= dayShift(end, -13) && n.date <= end && n.hours != null).length} nights with sleep duration.`}
        />
      </div>
    </section>
  );
}

type Night = (typeof catalog.recovery.nights)[number];
export function RecoveryTrends({
  nights,
  asOf,
}: {
  nights: Night[];
  asOf: string;
}) {
  const [days, setDays] = useState(14);
  // The day's recovery read is text, not a chart value.
  const recorded = windowRows(nights, days, asOf.slice(0, 10)).map(({ readiness: _read, ...n }) => ({
    ...n,
    label: shortDate(n.date),
    hours: n.totalSleepSeconds == null ? null : n.totalSleepSeconds / 3600,
    deep:
      n.deepSleepSeconds == null ||
      n.remSleepSeconds == null ||
      n.lightSleepSeconds == null
        ? null
        : n.deepSleepSeconds / 3600,
    rem:
      n.deepSleepSeconds == null ||
      n.remSleepSeconds == null ||
      n.lightSleepSeconds == null
        ? null
        : n.remSleepSeconds / 3600,
    light:
      n.deepSleepSeconds == null ||
      n.remSleepSeconds == null ||
      n.lightSleepSeconds == null
        ? null
        : n.lightSleepSeconds / 3600,
  }));
  const rows = fillDates(recorded, days, asOf.slice(0, 10)).map((r) => ({
    ...r,
    label: shortDate(r.date),
  }));
  return (
    <section className="chart-section">
      <Range value={days} setValue={setDays} />
      <div className="chart-grid">
        <Chart
          title="Hours asleep and sleep score"
          description="Hours asleep on the left; Garmin sleep score (0–100) on the right. Missing readings stay gaps."
          data={rows}
          series={[
            {
              key: "hours",
              name: "Asleep",
              unit: "hours",
              color: sleepFill,
              kind: "bar",
            },
            { key: "overallScore", name: "Sleep score", unit: "0–100", color: colors[0], axis: "score" },
          ]}
          summary={`${recorded.filter((r) => r.hours != null).length} nights with duration in this window.`}
        />
        <Chart
          title="Sleep stages"
          description="Deep, REM and light sleep, in hours. Nights missing any stage are omitted."
          data={rows}
          series={[
            {
              key: "deep",
              name: "Deep",
              unit: "hours",
              color: colors[3],
              kind: "bar",
              stack: "sleep",
            },
            {
              key: "rem",
              name: "REM",
              unit: "hours",
              color: colors[0],
              kind: "bar",
              stack: "sleep",
            },
            {
              key: "light",
              name: "Light",
              unit: "hours",
              color: colors[2],
              kind: "bar",
              stack: "sleep",
            },
          ]}
          summary={`${recorded.filter((r) => r.deep != null || r.rem != null || r.light != null).length} nights with stage data.`}
        />
        <Chart
          title="Body Battery"
          description="The highest Body Battery of each day, 0–100: how far the night recharged you."
          yDomain={[0, 100]}
          data={rows}
          series={[
            {
              key: "bodyBatteryPeak",
              name: "Body Battery peak",
              unit: "0–100",
              color: colors[1],
            },
          ]}
          summary={`${recorded.filter((r) => r.bodyBatteryPeak != null).length} days with Body Battery.`}
        />
        <Chart
          title="Overnight HRV"
          description="Nightly average heart rate variability."
          data={rows}
          series={[{ key: "hrv", name: "HRV", unit: "ms", color: colors[0] }]}
          summary={`${recorded.filter((r) => r.hrv != null).length} nights with HRV.`}
        />
        <Chart
          title="Resting heart rate"
          description="Garmin's resting heart rate for each day, in beats per minute. A jump of several beats often follows hard training, poor sleep or illness."
          data={rows}
          series={[{ key: "restingHeartRate", name: "Resting heart rate", unit: "bpm", color: colors[0] }]}
          summary={`${recorded.filter((r) => r.restingHeartRate != null).length} days with a resting heart rate.`}
        />
      </div>
    </section>
  );
}

export function PlanWeekChart({
  days,
  targetMiles,
  loggedMiles,
  plannedRunMiles,
}: {
  days: PlanDay[];
  targetMiles: number;
  loggedMiles: number;
  plannedRunMiles: number;
}) {
  const rows = days.map((day) => ({
    label: shortDate(day.date),
    logged: day.sessions
      .filter((s) => s.sport === "running" && s.status === "done")
      .reduce((n, s) => n + s.distanceMeters / MILE, 0),
    planned: day.sessions
      .filter((s) => s.sport === "running" && s.status === "planned")
      .reduce((n, s) => n + s.distanceMeters / MILE, 0),
  }));
  return (
    <section className="chart-section">
      <Chart
        title="This week's run mileage"
        description="Logged and remaining planned run sessions by day. Other sports are excluded."
        data={rows}
        series={[
          {
            key: "logged",
            name: "Logged",
            unit: "mi",
            color: colors[0],
            kind: "bar",
            stack: "run",
          },
          {
            key: "planned",
            name: "Planned",
            unit: "mi",
            color: plannedFill,
            kind: "bar",
            stack: "run",
          },
        ]}
        summary={`${loggedMiles.toFixed(1)} miles logged; ${plannedRunMiles.toFixed(1)} miles logged plus planned against a ${targetMiles.toFixed(1)} mile target.`}
      />
      <p className="chart-summary">
        Logged {loggedMiles.toFixed(1)} mi · Logged + planned{" "}
        {plannedRunMiles.toFixed(1)} mi · Target {targetMiles.toFixed(1)} mi
      </p>
      <progress
        className="training-progress"
        max={Math.max(targetMiles, loggedMiles, 0.01)}
        value={Math.max(0, loggedMiles)}
        aria-label={`Logged ${loggedMiles.toFixed(1)} of ${targetMiles.toFixed(1)} target miles`}
      />
    </section>
  );
}
