"use client";

import { useState, type ReactNode } from "react";
import {
  Area,
  Bar,
  CartesianGrid,
  ComposedChart,
  Line,
  ReferenceArea,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { clock, paceMi, shortDate, signed } from "@/lib/format";

/*
 * One look for every chart: thin horizontal gridlines, muted 12px axis text, no
 * axis lines, series in the brand color with quiet companions. Colors are CSS
 * variables so a mounted chart follows the theme without re-rendering.
 */
export const chartAxis = { fill: "var(--muted)", fontSize: 12 };
export const chartMargin = { top: 8, right: 20, left: 0, bottom: 0 };
export const chartCursor = { stroke: "var(--line-strong)", strokeWidth: 1 };
export const chartColor = {
  main: "var(--brand)",
  second: "var(--steel)",
  quiet: "var(--chart-neutral)",
  cool: "var(--chart-blue)",
  ride: "var(--sport-cycling)",
  caution: "var(--amber)",
  effort: "var(--hard)",
};
const refLabel = { fill: "var(--muted)", fontSize: 12 };

type TipItem = { name?: string | number; value?: unknown; color?: string; dataKey?: string | number };
export function ChartTip({
  active,
  payload,
  label,
  format,
}: {
  active?: boolean;
  payload?: TipItem[];
  label?: string | number;
  format?: (value: number, key: string) => string;
}) {
  if (!active || !payload?.length) return null;
  const rows = payload.filter((item) => typeof item.value === "number");
  if (!rows.length) return null;
  return (
    <div className="tip">
      <p className="tip-label">{label}</p>
      {rows.map((item) => (
        <div className="tip-row" key={String(item.dataKey ?? item.name)}>
          <i className="swatch" style={{ background: item.color }} aria-hidden="true" />
          <span>{item.name}</span>
          <strong>{format ? format(item.value as number, String(item.dataKey ?? "")) : (item.value as number).toFixed(1)}</strong>
        </div>
      ))}
    </div>
  );
}

export type KeyItem = { name: string; color: string; kind?: "line" | "bar" | "band" };
export function ChartKey({ items, unit }: { items: KeyItem[]; unit?: string }) {
  if (!items.length && !unit) return null;
  return (
    <ul className="fig-key">
      {items.map((item) => (
        <li key={item.name}>
          <i className={`key-mark is-${item.kind || "line"}`} style={{ background: item.color }} aria-hidden="true" />
          <span>{item.name}</span>
        </li>
      ))}
      {unit ? <li className="fig-unit"><span>{unit}</span></li> : null}
    </ul>
  );
}

/** A chart with its title, a one-line read, an optional key and a note tucked below. */
export function Figure({
  title,
  read,
  keyItems,
  unit,
  label,
  short = false,
  note,
  children,
}: {
  title: string;
  read?: ReactNode;
  keyItems?: KeyItem[];
  unit?: string;
  label: string;
  short?: boolean;
  note?: ReactNode;
  children: ReactNode;
}) {
  return (
    <article className="chart-card fig">
      <h3 className="fig-title">{title}</h3>
      {read ? <p className="chart-summary">{read}</p> : null}
      <ChartKey items={keyItems || []} unit={unit} />
      <div className={short ? "chart-box short" : "chart-box"} role="img" aria-label={label}>
        {children}
      </div>
      {note ? (
        <details className="chart-more">
          <summary>About this chart</summary>
          <p>{note}</p>
        </details>
      ) : null}
    </article>
  );
}

/** Range switch for a chart group. Buttons are at least 44px tall. */
export function RangeSwitch({
  value,
  setValue,
  choices,
  label = "Trend window",
}: {
  value: number;
  setValue: (n: number) => void;
  choices: { value: number; label: string }[];
  label?: string;
}) {
  return (
    <div className="chart-range" role="group" aria-label={label}>
      {choices.map((choice) => (
        <button
          type="button"
          key={choice.value}
          aria-pressed={value === choice.value}
          className={value === choice.value ? "on" : ""}
          onClick={() => setValue(choice.value)}
        >
          {choice.label}
        </button>
      ))}
    </div>
  );
}

function xAxis(minTickGap = 44) {
  return <XAxis dataKey="label" tick={chartAxis} axisLine={false} tickLine={false} tickMargin={8} minTickGap={minTickGap} interval="preserveStartEnd" />;
}
const grid = <CartesianGrid stroke="var(--chart-grid)" vertical={false} />;
const lineProps = { strokeWidth: 2, dot: false, strokeLinecap: "round" as const, strokeLinejoin: "round" as const, isAnimationActive: false, activeDot: { r: 4, strokeWidth: 0 } };

type LoadRow = { date: string; ctl: number; atl: number; tsb: number; acwr: number | null };
export function LoadCharts({
  series,
  weekly,
  bands,
}: {
  series: LoadRow[];
  weekly: { week: string; runMiles: number; rideMiles: number }[];
  bands?: { tsbPeak?: number[]; acwrOptimal?: number[]; acwrDanger?: number };
}) {
  const allWeeks = Math.max(1, Math.round(series.length / 7));
  const choices = [6, 12].filter((n) => n < allWeeks).map((n) => ({ value: n, label: `${n} weeks` }));
  choices.push({ value: allWeeks, label: `${allWeeks} weeks` });
  const [weeksShown, setWeeksShown] = useState<number | null>(null);
  const span = weeksShown && weeksShown < allWeeks ? weeksShown : allWeeks;
  const data = series.slice(-span * 7).map((row) => ({ ...row, label: shortDate(row.date) }));
  const weeks = weekly.slice(-span).map((row) => ({ ...row, label: shortDate(row.week) }));
  const first = data[0], last = data[data.length - 1];
  const period = first && last ? `${shortDate(first.date)} to ${shortDate(last.date)}` : "no dates";
  const tsbBand = bands?.tsbPeak?.length === 2 ? bands.tsbPeak : [-10, 5];
  const ratioBand = bands?.acwrOptimal?.length === 2 ? bands.acwrOptimal : [0.8, 1.3];
  const ratioDanger = bands?.acwrDanger ?? 1.5;
  const loadFormat = (value: number, key: string) => key === "tsb" ? signed(value, 0) : key === "acwr" ? value.toFixed(2) : value.toFixed(0);
  return (
    <section className="chart-section">
      {choices.length > 1 ? <RangeSwitch value={span} setValue={setWeeksShown} choices={choices} label="Weeks shown" /> : null}
      <div className="chart-grid">
        <Figure
          title="Fitness and fatigue"
          read="Fitness builds slowly over weeks. Fatigue jumps after hard days and fades with rest."
          keyItems={[{ name: "Fitness", color: chartColor.main }, { name: "Fatigue", color: chartColor.second }]}
          label={`Fitness and fatigue, ${period}. Latest fitness ${last ? Math.round(last.ctl) : "unknown"}, fatigue ${last ? Math.round(last.atl) : "unknown"}.`}
          note="Fitness is CTL, your longer-term load. Fatigue is ATL, which reacts faster to recent training. Garmin values are used when available. The fallback model uses 42-day CTL and 7-day ATL time constants, not simple averages."
        >
          <ResponsiveContainer width="100%" height="100%" minWidth={0}>
            <ComposedChart data={data} margin={chartMargin}>
              {grid}
              {xAxis()}
              <YAxis tick={chartAxis} axisLine={false} tickLine={false} width={34} tickCount={4} />
              <Tooltip cursor={chartCursor} content={<ChartTip format={loadFormat} />} />
              <Area dataKey="ctl" name="Fitness" stroke={chartColor.main} fill="var(--chart-area)" {...lineProps} strokeWidth={2.4} />
              <Line dataKey="atl" name="Fatigue" stroke={chartColor.second} {...lineProps} strokeWidth={1.6} />
            </ComposedChart>
          </ResponsiveContainer>
        </Figure>
        <Figure
          title="Form"
          read="Above zero you are fresher than usual. Below zero you are carrying fatigue."
          keyItems={[{ name: "Form", color: chartColor.main }, { name: `Balanced range, ${signed(tsbBand[0])} to ${signed(tsbBand[1])}`, color: "var(--chart-band)", kind: "band" }]}
          label={`Form, ${period}. Latest form ${last ? signed(last.tsb) : "unknown"}.`}
          note="Form is TSB: CTL minus ATL. Negative values mean recent load is above the longer-term baseline. Shaded bands are app reference ranges, not proof of race readiness or overtraining."
        >
          <ResponsiveContainer width="100%" height="100%" minWidth={0}>
            <ComposedChart data={data} margin={chartMargin}>
              {grid}
              {xAxis()}
              <YAxis tick={chartAxis} axisLine={false} tickLine={false} width={34} tickCount={5} tickFormatter={(value: number) => signed(value)} />
              <Tooltip cursor={chartCursor} content={<ChartTip format={loadFormat} />} />
              <ReferenceArea y1={tsbBand[0]} y2={tsbBand[1]} fill="var(--chart-band)" stroke="none" ifOverflow="hidden" />
              <ReferenceLine y={0} stroke="var(--chart-reference)" />
              <Area dataKey="tsb" name="Form" baseValue={0} stroke={chartColor.main} fill="var(--chart-area)" {...lineProps} />
            </ComposedChart>
          </ResponsiveContainer>
        </Figure>
        <Figure
          title="Recent load against your usual"
          read="1.0 means this week matches your usual load. Well above it, you are ramping fast."
          keyItems={[{ name: "Load ratio", color: chartColor.main }, { name: `Steady range, ${ratioBand[0].toFixed(1)} to ${ratioBand[1].toFixed(1)}`, color: "var(--chart-band)", kind: "band" }]}
          label={`Load ratio, ${period}. Latest ${last?.acwr != null ? last.acwr.toFixed(2) : "unknown"}.`}
          note={`The load ratio is ACWR: ATL divided by CTL. The shaded ${ratioBand[0].toFixed(2)}–${ratioBand[1].toFixed(2)} band and ${ratioDanger.toFixed(2)} marker are app heuristics, not a validated safe range or injury prediction. Consider recovery and data completeness too.`}
        >
          <ResponsiveContainer width="100%" height="100%" minWidth={0}>
            <ComposedChart data={data} margin={chartMargin}>
              {grid}
              {xAxis()}
              <YAxis tick={chartAxis} axisLine={false} tickLine={false} width={34} domain={[0.4, 1.8]} ticks={[0.5, 1, 1.5]} tickFormatter={(value: number) => value.toFixed(1)} />
              <Tooltip cursor={chartCursor} content={<ChartTip format={loadFormat} />} />
              <ReferenceArea y1={ratioBand[0]} y2={ratioBand[1]} fill="var(--chart-band)" stroke="none" />
              <ReferenceLine y={ratioDanger} stroke={chartColor.caution} strokeDasharray="4 4" label={{ value: "Ramping fast", position: "insideBottomRight", ...refLabel }} />
              <Line dataKey="acwr" name="Load ratio" stroke={chartColor.main} {...lineProps} />
            </ComposedChart>
          </ResponsiveContainer>
        </Figure>
        <Figure
          title="Miles each week"
          keyItems={[{ name: "Run", color: chartColor.main, kind: "bar" }, { name: "Ride", color: chartColor.ride, kind: "bar" }]}
          unit="mi"
          label={`Weekly run and ride miles, ${weeks.length} weeks. Latest week ${weeks.length ? `${weeks[weeks.length - 1].runMiles.toFixed(1)} run miles and ${weeks[weeks.length - 1].rideMiles.toFixed(1)} ride miles` : "unknown"}.`}
        >
          <ResponsiveContainer width="100%" height="100%" minWidth={0}>
            <ComposedChart data={weeks} margin={chartMargin}>
              {grid}
              {xAxis(36)}
              <YAxis tick={chartAxis} axisLine={false} tickLine={false} width={34} tickCount={4} />
              <Tooltip cursor={chartCursor} content={<ChartTip format={(value) => `${value.toFixed(1)} mi`} />} />
              <Bar dataKey="runMiles" name="Run" stackId="d" fill={chartColor.main} maxBarSize={22} isAnimationActive={false} />
              <Bar dataKey="rideMiles" name="Ride" stackId="d" fill={chartColor.ride} maxBarSize={22} radius={[3, 3, 0, 0]} isAnimationActive={false} />
            </ComposedChart>
          </ResponsiveContainer>
        </Figure>
      </div>
    </section>
  );
}

function hoursMinutes(minutes: number): string {
  const total = Math.round(minutes);
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, "0")}`;
}

export function FitnessCharts({
  predictions,
  vo2,
  ctl,
  goal,
  cutoff,
  pr,
}: {
  predictions: { date: string; marathon: number }[];
  vo2: { date: string; value: number }[];
  ctl: { date: string; ctl: number }[];
  goal: number | null;
  cutoff: number | null;
  pr: number | null;
}) {
  const pred = predictions.map((row) => ({ ...row, label: shortDate(row.date), marathonMin: row.marathon / 60 }));
  const joined = ctl.map((row) => {
    const match = vo2.find((item) => item.date === row.date);
    return { label: shortDate(row.date), ctl: row.ctl, vo2: match?.value ?? null };
  });
  const latest = pred[pred.length - 1];
  // Whole-minute bounds and evenly spaced ticks, so the axis reads as clock times.
  const minutes = pred.map((row) => row.marathonMin);
  const predLow = minutes.length ? Math.floor(Math.min(...minutes)) - 1 : 0;
  const predStep = minutes.length ? Math.max(1, Math.ceil((Math.ceil(Math.max(...minutes)) + 1 - predLow) / 3)) : 1;
  const predTicks = [0, 1, 2, 3].map((index) => predLow + index * predStep);
  const vo2Values = vo2.map((row) => row.value).filter((value) => Number.isFinite(value));
  const vo2Low = vo2Values.length ? Math.floor(Math.min(...vo2Values)) - 1 : 0;
  const vo2Step = vo2Values.length ? Math.max(1, Math.ceil((Math.ceil(Math.max(...vo2Values)) + 1 - vo2Low) / 2)) : 1;
  const vo2Ticks = [0, 1, 2].map((index) => vo2Low + index * vo2Step);
  const readings = joined.filter((row) => row.vo2 != null);
  return (
    <div className="chart-grid">
      <Figure
        title="Marathon prediction over time"
        read="Garmin's estimate after each update. Higher on the chart is faster."
        label={`Marathon prediction over ${pred.length} readings. Latest ${latest ? clock(latest.marathon) : "unknown"}.`}
        note="Saved goal, cutoff and PR lines appear when they fall inside the range of your predictions."
      >
        <ResponsiveContainer width="100%" height="100%" minWidth={0}>
          <ComposedChart data={pred} margin={chartMargin}>
            {grid}
            {xAxis()}
            <YAxis tick={chartAxis} axisLine={false} tickLine={false} width={34} reversed domain={[predTicks[0], predTicks[3]]} ticks={predTicks} tickFormatter={hoursMinutes} />
            <Tooltip cursor={chartCursor} content={<ChartTip format={(value) => clock(value * 60)} />} />
            {goal ? <ReferenceLine y={goal / 60} stroke="var(--chart-reference)" strokeDasharray="4 4" label={{ value: "Goal", position: "insideTopRight", ...refLabel }} /> : null}
            {cutoff ? <ReferenceLine y={cutoff / 60} stroke="var(--chart-reference)" strokeDasharray="4 4" label={{ value: "Cutoff", position: "insideTopRight", ...refLabel }} /> : null}
            {pr ? <ReferenceLine y={pr / 60} stroke="var(--chart-reference)" strokeDasharray="1 4" label={{ value: "PR", position: "insideTopRight", ...refLabel }} /> : null}
            <Line dataKey="marathonMin" name="Predicted" stroke={chartColor.main} {...lineProps} strokeWidth={2.4} />
          </ComposedChart>
        </ResponsiveContainer>
      </Figure>
      <article className="chart-card fig">
        <h3 className="fig-title">VO2 max against fitness</h3>
        <p className="chart-summary">When training load rises and VO2 max follows, the work is paying off.</p>
        <p className="fig-strip-label"><i className="key-mark is-line" style={{ background: chartColor.main }} aria-hidden="true" /><span>VO2 max, mL/kg/min</span></p>
        <div className="chart-box strip" role="img" aria-label={`VO2 max, ${readings.length} readings. Latest ${readings.length ? readings[readings.length - 1].vo2?.toFixed(1) : "unknown"}.`}>
          <ResponsiveContainer width="100%" height="100%" minWidth={0}>
            <ComposedChart data={joined} margin={chartMargin} syncId="fitness-vo2">
              {grid}
              <XAxis dataKey="label" hide />
              <YAxis tick={chartAxis} axisLine={false} tickLine={false} width={34} domain={[vo2Ticks[0], vo2Ticks[2]]} ticks={vo2Ticks} />
              <Tooltip cursor={chartCursor} content={<ChartTip />} />
              <Line dataKey="vo2" name="VO2 max" stroke={chartColor.main} {...lineProps} connectNulls dot={{ r: 2.5, strokeWidth: 0, fill: chartColor.main }} />
            </ComposedChart>
          </ResponsiveContainer>
        </div>
        <p className="fig-strip-label"><i className="key-mark is-line" style={{ background: chartColor.second }} aria-hidden="true" /><span>Fitness, training load</span></p>
        <div className="chart-box strip" role="img" aria-label={`Fitness over the same ${joined.length} days. Latest ${joined.length ? Math.round(joined[joined.length - 1].ctl) : "unknown"}.`}>
          <ResponsiveContainer width="100%" height="100%" minWidth={0}>
            <ComposedChart data={joined} margin={chartMargin} syncId="fitness-vo2">
              {grid}
              {xAxis()}
              <YAxis tick={chartAxis} axisLine={false} tickLine={false} width={34} tickCount={3} domain={["auto", "auto"]} />
              <Tooltip cursor={chartCursor} content={<ChartTip format={(value) => value.toFixed(0)} />} />
              <Line dataKey="ctl" name="Fitness" stroke={chartColor.second} {...lineProps} />
            </ComposedChart>
          </ResponsiveContainer>
        </div>
        <details className="chart-more">
          <summary>About this chart</summary>
          <p>VO2 max is Garmin's reading when Garmin shares it, and otherwise the app's own estimate from pace and heart rate; the line joins those readings. Fitness is your longer-term training load.</p>
        </details>
      </article>
    </div>
  );
}

export function EffortChart({ series }: { series: { t: number; hr: number | null; pace: number | null }[] }) {
  if (series.length < 4) return null;
  // Live samples carry Garmin's clock time in milliseconds; sample data carries
  // seconds from the start. Either way the axis shows minutes into the run.
  const seconds = (t: number) => (t > 1e11 ? t / 1000 : t);
  const start = seconds(series[0].t || 0);
  const data = series.map((row) => ({
    label: `${Math.floor((seconds(row.t || 0) - start) / 60)} min`,
    hr: row.hr,
    pace: row.pace,
  }));
  return (
    <Figure
      title="Heart rate and pace"
      keyItems={[{ name: "Heart rate, left", color: chartColor.effort }, { name: "Pace per mile, right", color: chartColor.main }]}
      label={`Heart rate and pace across ${data.length} points of the activity.`}
    >
      <ResponsiveContainer width="100%" height="100%" minWidth={0}>
        <ComposedChart data={data} margin={chartMargin}>
          {grid}
          {xAxis()}
          <YAxis yAxisId="hr" tick={chartAxis} axisLine={false} tickLine={false} width={34} tickCount={4} domain={["auto", "auto"]} />
          <YAxis yAxisId="pace" orientation="right" reversed tick={chartAxis} axisLine={false} tickLine={false} width={38} tickCount={4} domain={["auto", "auto"]} tickFormatter={(value: number) => paceMi(value)} />
          <Tooltip cursor={chartCursor} content={<ChartTip format={(value, key) => key === "pace" ? `${paceMi(value)} /mi` : `${Math.round(value)} bpm`} />} />
          <Line yAxisId="hr" dataKey="hr" name="Heart rate" stroke={chartColor.effort} {...lineProps} />
          <Line yAxisId="pace" dataKey="pace" name="Pace" stroke={chartColor.main} {...lineProps} />
        </ComposedChart>
      </ResponsiveContainer>
    </Figure>
  );
}

export function clockHint(seconds: number): string {
  return clock(seconds);
}
